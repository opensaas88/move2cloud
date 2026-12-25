"""
Service de conversion — Orchestre le pipeline complet de migration d'une image
disque **VMDK (VMware) ou QCOW2** vers OVHcloud Public Cloud :
  0. Pré-vol : existence S3, espace disque, signature du format (Range S3)
  1. Téléchargement + contrôles de compatibilité de la source
  2. Conversion → QCOW2 normalisé via qemu-img + vérification bit à bit
  2b. Analyse du démarrage (BIOS/UEFI), dimensionnement `min_disk`
  3. Upload du QCOW2 vers Glance (OVHcloud) avec vérification d'intégrité
  4. Nettoyage des fichiers temporaires

Les contrôles de compatibilité sont implémentés dans `disk_inspection` et
exposés sur la tâche (`TaskInfo.compatibility`).

Ce service gère son propre état via un dictionnaire de tâches en mémoire.
En production, utiliser Redis ou une base de données pour persister l'état.
"""

import asyncio
import hashlib
import logging
import math
import os
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from app.config import TEMP_DIR, config_store, settings
from app.models.schemas import (
    ARCHIVE_FORMATS,
    CheckLevel,
    CompatibilityReport,
    DiskBus,
    FirmwareType,
    GuestPreparation,
    OSType,
    SourceFormat,
    TaskInfo,
    TaskStatus,
    source_format_from_filename,
    strip_source_extension,
)
from app.services import (
    archive_extraction,
    disk_inspection,
    glance_service,
    image_catalog,
    notification_service,
    s3_service,
)
from app.services import guest_preparation as guest_prep
from app.services.disk_inspection import GIB
from app.services.s3_service import S3ObjectNotFoundError

logger = logging.getLogger(__name__)

# Sous-répertoire de travail des sorties virt-v2v.
_V2V_DIR = "v2v"

# ──────────────────────────────────────────────
#  Registre des tâches en mémoire
# ──────────────────────────────────────────────
_tasks: dict[str, TaskInfo] = {}

# Limite le nombre de conversions exécutées simultanément (CPU + disque).
# Les tâches au-delà du quota restent en état PENDING jusqu'à libération d'un slot.
_conversion_semaphore = asyncio.Semaphore(settings.max_concurrent_conversions)


#  États terminaux : tâches éligibles à l'éviction après expiration.
_TERMINAL_STATUSES = {TaskStatus.COMPLETED, TaskStatus.FAILED}


def _evict_old_tasks():
    """
    Évince les tâches terminées (succès/échec) dont la dernière mise à jour
    dépasse la rétention configurée (`TASK_RETENTION_SECONDS`).
    Évite que le registre en mémoire ne croisse indéfiniment.
    """
    now = datetime.now(timezone.utc)
    retention = settings.task_retention_seconds
    expired = []
    for task_id, task in _tasks.items():
        if task.status not in _TERMINAL_STATUSES:
            continue
        try:
            updated = datetime.fromisoformat(task.updated_at)
        except (ValueError, TypeError):
            continue
        if (now - updated).total_seconds() > retention:
            expired.append(task_id)
    for task_id in expired:
        _tasks.pop(task_id, None)
        logger.info(f"Tâche {task_id} évincée (terminée depuis > {retention}s)")


def get_task(task_id: str) -> Optional[TaskInfo]:
    """Récupère les informations d'une tâche par son ID."""
    return _tasks.get(task_id)


def get_all_tasks() -> list[TaskInfo]:
    """Retourne toutes les tâches, triées par date de création décroissante."""
    _evict_old_tasks()
    return sorted(_tasks.values(), key=lambda t: t.created_at, reverse=True)


async def task_event_stream(task_id: str):
    """
    Générateur Server-Sent Events (SSE) pour pousser l'état d'une tâche.

    Émet un événement `data: <TaskInfo JSON>` à chaque changement (statut,
    progression ou message), puis se termine lorsque la tâche atteint un état
    terminal. Évite le polling HTTP côté frontend.
    """
    last_signature = None
    # Garde-fou : ne pas streamer indéfiniment si la tâche disparaît.
    missing_ticks = 0

    while True:
        task = _tasks.get(task_id)
        if task is None:
            missing_ticks += 1
            if missing_ticks > 5:
                yield 'event: error\ndata: {"error": "task not found"}\n\n'
                return
            await asyncio.sleep(1)
            continue

        missing_ticks = 0
        signature = (task.status, task.progress, task.message)
        if signature != last_signature:
            last_signature = signature
            yield f"data: {task.model_dump_json()}\n\n"

        if task.status in _TERMINAL_STATUSES:
            return

        await asyncio.sleep(1)


def _update_task(task_id: str, **kwargs):
    """Met à jour les champs d'une tâche existante.

    Les changements de statut sont logués en INFO ; les simples mises à jour
    de progression en DEBUG, pour éviter d'inonder les logs.
    """
    if task_id in _tasks:
        task = _tasks[task_id]
        previous_status = task.status
        for key, value in kwargs.items():
            setattr(task, key, value)
        task.updated_at = datetime.now(timezone.utc).isoformat()
        log = logger.info if task.status != previous_status else logger.debug
        log(
            f"Tâche {task_id} : status={task.status}, "
            f"progress={task.progress}%, message={task.message}"
        )


#: Marge d'espace disque exigée au lancement : source + QCOW2 de sortie, plus
#: une réserve. Lue aussi par `GET /api/system/storage` (routers/system.py) :
#: l'écran prévient avec la même règle que le contrôle du serveur.
DISK_SPACE_FACTOR = 2.5


def _check_disk_space(required_bytes: int, path: str = TEMP_DIR) -> bool:
    """
    Vérifie qu'il y a assez d'espace disque disponible : la taille de
    référence × `DISK_SPACE_FACTOR` (source + QCOW2 + marge).
    """
    stat = shutil.disk_usage(path)
    available = stat.free
    needed = required_bytes * DISK_SPACE_FACTOR
    if available < needed:
        logger.warning(
            f"Espace disque insuffisant : {available} disponible, "
            f"{needed} requis"
        )
        return False
    return True


def _build_qemu_cmd(source_path: str, qcow2_path: str, source_format: str = "vmdk") -> list[str]:
    """
    Construit la commande `qemu-img convert` selon la configuration.

    Le format source est toujours imposé (`-f`) : pas de détection automatique,
    qui permettrait à un fichier forgé de se faire passer pour un autre format.
    Une source QCOW2 est elle aussi re-convertie : l'image produite est
    normalisée (aplatie, sans snapshot interne, compressée).

    Options (cf. settings) :
      - compression zlib (`-c`) : réduit la taille transférée au prix de CPU ;
      - coroutines parallèles (`-m`) : accélère la conversion ;
      - écritures out-of-order (`-W`) : gain de perf, mais incompatible avec la
        compression — on ne l'active donc que si la compression est désactivée.

    Args:
        source_path: image source locale.
        qcow2_path: QCOW2 à produire.
        source_format: "vmdk" ou "qcow2".

    Returns:
        La commande sous forme de liste (pas de shell → pas d'injection).
    """
    cmd = ["qemu-img", "convert", "-f", source_format, "-O", "qcow2"]

    if settings.qemu_compress:
        cmd.append("-c")  # Compression zlib
    if settings.qemu_coroutines and settings.qemu_coroutines > 1:
        cmd += ["-m", str(settings.qemu_coroutines)]
    if settings.qemu_out_of_order and not settings.qemu_compress:
        cmd.append("-W")  # Out-of-order writes (incompatible avec -c)

    cmd += ["-p", source_path, qcow2_path]  # -p : progression
    return cmd


def _run_qemu_convert(source_path: str, qcow2_path: str, source_format: str = "vmdk") -> bool:
    """Convertit l'image source en QCOW2 via qemu-img (voir `_build_qemu_cmd`)."""
    cmd = _build_qemu_cmd(source_path, qcow2_path, source_format)

    logger.info(f"Exécution : {' '.join(cmd)}")

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=7200,
        )
        if result.returncode != 0:
            logger.error(f"qemu-img a échoué (code {result.returncode})")
            logger.error(f"stderr: {result.stderr}")
            return False

        logger.info("Conversion qemu-img terminée avec succès")
        return True

    except subprocess.TimeoutExpired:
        logger.error("qemu-img a dépassé le timeout de 2 heures")
        return False
    except FileNotFoundError:
        logger.error("qemu-img introuvable ! Installer qemu-utils")
        return False


def _resize_qcow2_header(qcow2_path: str, target_gb: int) -> bool:
    """
    Réduit la taille virtuelle du QCOW2 via `qemu-img resize --shrink`.

    Les clusters au-delà de la nouvelle taille sont abandonnés : n'appeler
    qu'après validation par `disk_inspection.plan_min_disk` (toutes les
    partitions tiennent dans `target_gb`).

    Args:
        qcow2_path: Chemin du fichier QCOW2
        target_gb: Nouvelle taille virtuelle en Go

    Returns:
        True si succès
    """
    cmd = ["qemu-img", "resize", "-f", "qcow2", "--shrink", qcow2_path, f"{target_gb}G"]
    logger.info(f"Resize QCOW2 : {' '.join(cmd)}")

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=300,
        )
        if result.returncode != 0:
            logger.error(f"qemu-img resize échoué : {result.stderr}")
            return False

        logger.info(f"QCOW2 redimensionné → taille virtuelle = {target_gb} Go")
        return True

    except Exception as e:
        logger.error(f"Erreur resize : {e}")
        return False


def _compute_sha256(path: str, chunk_size: int = 8 * 1024 * 1024) -> str:
    """
    Calcule l'empreinte SHA-256 d'un fichier, par blocs pour rester économe en
    mémoire sur les très gros disques (VMDK/QCOW2 de plusieurs dizaines de Go).

    Args:
        path: Chemin du fichier à hasher.
        chunk_size: Taille des blocs de lecture (8 Mo par défaut).

    Returns:
        L'empreinte SHA-256 en hexadécimal (64 caractères).
    """
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def _cleanup_files(*paths: str):
    """
    Supprime les fichiers temporaires (source et QCOW2 locaux).
    Appelé après succès ou échec pour libérer l'espace disque.
    """
    for path in paths:
        try:
            if path and os.path.exists(path):
                os.remove(path)
                logger.info(f"Fichier temporaire supprimé : {path}")
        except OSError as e:
            logger.warning(f"Impossible de supprimer {path} : {e}")


# ──────────────────────────────────────────────
#  Pipeline de migration
# ──────────────────────────────────────────────

@dataclass
class _PipelineContext:
    """
    État partagé entre les étapes d'une migration.

    Attributes:
        report: contrôles de compatibilité accumulés (exposé via la tâche).
        expected_size: taille de l'objet S3 (octets).
        virtual_size: taille virtuelle de l'image (octets).
        firmware: firmware retenu pour Glance (après analyse de démarrage).
    """
    task_id: str
    s3_key: str
    image_name: str
    min_disk_gb: int
    min_ram_mb: int
    disk_bus: DiskBus
    os_type: OSType
    requested_firmware: FirmwareType
    s3_creds: object
    ovh_creds: object
    source_format: SourceFormat
    work_dir: str
    filename: str
    source_path: str
    qcow2_filename: str
    qcow2_path: str
    report: CompatibilityReport = field(default_factory=CompatibilityReport)
    expected_size: int = 0
    virtual_size: int = 0
    firmware: FirmwareType = FirmwareType.BIOS
    archive_format: Optional[SourceFormat] = None  # OVA / VZDUMP une fois le disque extrait
    guest_preparation: GuestPreparation = GuestPreparation.AUTO
    prepare_guest: bool = False  # virt-v2v planifié (décidé au pré-vol)
    v2v_caps: Optional[guest_prep.V2vCapabilities] = None


def _build_context(task_id: str, s3_key: str, image_name: str, **options) -> _PipelineContext:
    """Prépare le contexte (chemins de travail, formats) d'une migration."""
    work_dir = os.path.join(TEMP_DIR, task_id)
    os.makedirs(work_dir, exist_ok=True)
    filename = os.path.basename(s3_key)
    base_name = strip_source_extension(filename)
    source_format = source_format_from_filename(filename)
    # Suffixe distinct : la sortie ne doit écraser ni une source .qcow2 ni un
    # .qcow2 extrait d'une archive OVA.
    qcow2_filename = f"{base_name}.converted.qcow2"
    return _PipelineContext(
        task_id=task_id, s3_key=s3_key, image_name=image_name,
        min_disk_gb=options.get("min_disk_gb", 0),
        min_ram_mb=options.get("min_ram_mb", 0),
        disk_bus=DiskBus(options.get("disk_bus", DiskBus.SCSI)),
        os_type=OSType(options.get("os_type", OSType.LINUX)),
        requested_firmware=FirmwareType(options.get("firmware", FirmwareType.AUTO)),
        guest_preparation=GuestPreparation(options.get("guest_preparation", GuestPreparation.AUTO)),
        s3_creds=options.get("s3_creds"), ovh_creds=options.get("ovh_creds"),
        source_format=source_format, work_dir=work_dir, filename=filename,
        source_path=os.path.join(work_dir, filename),
        qcow2_filename=qcow2_filename,
        qcow2_path=os.path.join(work_dir, qcow2_filename),
    )


def _publish_report(ctx: _PipelineContext) -> None:
    """Expose une copie du rapport de compatibilité sur la tâche (UI / rapport)."""
    _update_task(ctx.task_id, compatibility=ctx.report.model_copy(deep=True))


def _fail_if_incompatible(ctx: _PipelineContext) -> None:
    """Publie le rapport puis interrompt la migration en cas de contrôle bloquant."""
    _publish_report(ctx)
    disk_inspection.raise_if_incompatible(ctx.report)


async def _run_blocking(func, *args):
    """Exécute un appel bloquant (I/O, qemu-img) dans le pool de threads."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: func(*args))


def inspect_remote_header(s3_key: str, source_format: SourceFormat, s3_creds=None) -> CompatibilityReport:
    """
    Contrôle l'en-tête d'une image S3 sans la télécharger (requête Range).

    Args:
        s3_key: clé de l'image.
        source_format: format attendu (extension).
        s3_creds: credentials ciblant le bucket source ; profil actif si None.

    Returns:
        Le rapport des contrôles d'en-tête (format, sous-format, taille virtuelle…).

    Raises:
        S3ObjectNotFoundError: l'objet n'existe pas.
    """
    header = s3_service.read_object_head(s3_key, settings.preflight_header_bytes, creds=s3_creds)
    report = CompatibilityReport()
    if source_format in ARCHIVE_FORMATS:
        archive_extraction.inspect_archive_head(header, os.path.basename(s3_key), source_format, report)
    else:
        disk_inspection.inspect_header(header, source_format, report)
    return report


# Espace disque supplémentaire requis par une archive (archive + disque extrait),
# exprimé en multiple de la taille de l'archive. Une sauvegarde vzdump
# compressée se décompresse typiquement 2 à 3 fois.
_ARCHIVE_SPACE_FACTOR = {SourceFormat.OVA: 1.6, SourceFormat.VZDUMP: 2.5}


def _reference_size(filename: str, source_format: SourceFormat, size: int) -> int:
    """Taille de référence (avant `DISK_SPACE_FACTOR`) d'une source de `size` octets."""
    factor = _ARCHIVE_SPACE_FACTOR.get(source_format, 1)
    if source_format == SourceFormat.VZDUMP and not archive_extraction.vma_compression(filename):
        factor = _ARCHIVE_SPACE_FACTOR[SourceFormat.OVA]
    return int(size * factor)


def _space_needed(ctx: "_PipelineContext") -> int:
    """Taille de référence pour la vérification d'espace disque (cf. `_check_disk_space`)."""
    return _reference_size(ctx.filename, ctx.source_format, ctx.expected_size)


def required_disk_bytes(filename: str, size: int) -> int:
    """
    Espace que le pré-vol exigera pour migrer `filename` (objet de `size` octets) :
    archive éventuelle + disque extrait, × `DISK_SPACE_FACTOR`.

    Raises:
        ValueError: extension non supportée.

    Example:
        >>> required_disk_bytes("srv.vmdk", 10)
        25
    """
    name = os.path.basename(filename)
    reference = _reference_size(name, source_format_from_filename(name), size)
    return int(reference * DISK_SPACE_FACTOR)


# ──────────────────────────────────────────────
#  Espace réservé par les conversions en cours
# ──────────────────────────────────────────────
# task_id → (octets réservés au pré-vol, répertoire de travail). Posé quand
# le pré-vol a validé l'espace, retiré dans le `finally` du pipeline. En
# mémoire, comme le registre des tâches.
_disk_reservations: dict[str, tuple[int, str]] = {}


def _reserve_disk(task_id: str, reserved_bytes: int, work_dir: str) -> None:
    _disk_reservations[task_id] = (int(reserved_bytes), work_dir)


def _release_disk(task_id: str) -> None:
    _disk_reservations.pop(task_id, None)


def _dir_allocated_bytes(path: str) -> int:
    """Octets réellement alloués sous `path` (blocs : les QCOW2 sont creux)."""
    total = 0
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        total += _dir_allocated_bytes(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        st = entry.stat(follow_symlinks=False)
                        blocks = getattr(st, "st_blocks", None)  # absent sous Windows
                        total += blocks * 512 if blocks is not None else st.st_size
                except OSError:
                    continue
    except OSError:
        return 0
    return total


#: États d'une tâche qui occupe (ou va occuper) le disque de travail.
_DISK_ACTIVE_STATUSES = {TaskStatus.DOWNLOADING, TaskStatus.CONVERTING, TaskStatus.UPLOADING_GLANCE}


def running_disk_usage() -> dict:
    """
    Estimation de l'espace que les conversions en cours vont encore consommer.

    Pour chaque tâche passée par le pré-vol : réservation (taille de
    référence × facteur) moins ce qui est déjà écrit dans son répertoire de
    travail — ce déjà-écrit figure dans l'espace « occupé » du disque, il ne
    faut pas le compter deux fois.

    Returns:
        dict: `running_bytes` (int), `running_tasks` (tâches estimées),
        `running_unestimated` (tâches actives sans taille connue : objet S3
        sans Content-Length, ou pré-vol pas encore fait).
    """
    remaining = 0
    for reserved, work_dir in list(_disk_reservations.values()):
        remaining += max(0, reserved - _dir_allocated_bytes(work_dir))
    unestimated = sum(
        1 for task_id, task in list(_tasks.items())
        if task.status in _DISK_ACTIVE_STATUSES and task_id not in _disk_reservations
    )
    return {
        "running_bytes": remaining,
        "running_tasks": len(_disk_reservations),
        "running_unestimated": unestimated,
    }


def preflight_image(s3_key: str, s3_creds=None) -> dict:
    """
    Pré-vérification d'une image avant de lancer sa migration.

    Contrôle existence, taille et en-tête (premier Mo seulement), sans
    téléchargement complet ni qemu-img. Les contrôles approfondis
    (qemu-img check, conversion, démarrage) restent faits par le pipeline.

    Returns:
        dict {s3_key, bucket, size, compatible, report}.

    Raises:
        S3ObjectNotFoundError: l'objet n'existe pas.
    """
    head = s3_service.check_object_exists(s3_key, creds=s3_creds)
    report = inspect_remote_header(s3_key, source_format_from_filename(s3_key), s3_creds)
    return {
        "s3_key": s3_key,
        "bucket": getattr(s3_creds, "bucket_name", None),
        "size": head.get("ContentLength", 0),
        "compatible": not report.errors,
        "report": report,
    }


async def _step_preflight(ctx: _PipelineContext) -> None:
    """
    Étape 0 — Existence, taille, espace disque et signature AVANT téléchargement.

    L'en-tête est lu par requête Range : un fichier incompatible (mauvais
    format, VMDK multi-fichiers, QCOW2 avec backing file…) est rejeté sans
    télécharger des centaines de Go.
    """
    _update_task(ctx.task_id, status=TaskStatus.DOWNLOADING, progress=2,
                 message=f"Vérification de {ctx.filename} dans Object Storage…")

    head = await _run_blocking(lambda: s3_service.check_object_exists(ctx.s3_key, creds=ctx.s3_creds))
    ctx.expected_size = head.get("ContentLength", 0)

    needed = _space_needed(ctx)
    if ctx.expected_size and not _check_disk_space(needed):
        raise RuntimeError(
            f"Espace disque insuffisant pour la conversion. "
            f"Fichier : {ctx.expected_size // (1024*1024)} Mo, "
            f"espace nécessaire : ~{int(needed * DISK_SPACE_FACTOR) // (1024*1024)} Mo"
        )
    if ctx.expected_size:
        _reserve_disk(ctx.task_id, int(needed * DISK_SPACE_FACTOR), ctx.work_dir)

    _update_task(ctx.task_id, progress=3,
                 message=f"Contrôle de la signature {ctx.source_format.value.upper()}…")
    preflight = await _run_blocking(inspect_remote_header, ctx.s3_key, ctx.source_format, ctx.s3_creds)
    if preflight.errors:
        ctx.report = preflight
        _fail_if_incompatible(ctx)

    # Préparation de l'invité (virt-v2v) : décidée et vérifiée avant le
    # téléchargement — une dépendance manquante en mode forcé échoue tout de suite.
    ctx.v2v_caps = await _run_blocking(guest_prep.capabilities)
    ctx.prepare_guest = guest_prep.plan_preparation(
        ctx.guest_preparation, ctx.os_type, ctx.v2v_caps, ctx.report
    )
    _update_task(ctx.task_id, guest_preparation="virt-v2v" if ctx.prepare_guest else "none")
    _fail_if_incompatible(ctx)


def _fmt_eta(seconds: float) -> str:
    """Durée courte lisible (« 2 min 05 s », « 1 h 10 min »)."""
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes:02d} min"
    if minutes:
        return f"{minutes} min {secs:02d} s"
    return f"{secs} s"


class _TransferProgress:
    """
    Suivi de progression d'un transfert (appelé depuis les threads boto3).

    Met à jour la tâche au plus une fois par `interval` secondes (et à la fin)
    avec octets reçus, pourcentage, débit et temps restant, pour que l'UI
    bouge en continu même sur un très gros fichier. Trace aussi chaque palier
    de 10 % dans les logs (diagnostic d'un transfert lent ou bloqué).

    Args:
        task_id: tâche à mettre à jour.
        start_pct / end_pct: plage de la barre globale couverte par le transfert.
        label: libellé du message (« Téléchargement »).
        interval: délai minimal entre deux mises à jour (s).
        clock: horloge monotone (injectable pour les tests).
    """

    def __init__(self, task_id: str, start_pct: int, end_pct: int, label: str,
                 interval: float = 1.0, clock=time.monotonic):
        self.task_id, self.start_pct, self.end_pct, self.label = task_id, start_pct, end_pct, label
        self.interval, self.clock = interval, clock
        self.started = clock()
        self.last_update = None
        self.last_logged_decile = -1
        self.lock = threading.Lock()

    def __call__(self, done: int, total: int) -> None:
        now = self.clock()
        with self.lock:
            finished = total and done >= total
            if not finished and self.last_update is not None and now - self.last_update < self.interval:
                return
            self.last_update = now
            ratio = min(done / total, 1.0) if total else 0.0
            elapsed = max(now - self.started, 1e-6)
            speed = done / elapsed
            message = (f"{self.label} : {done // (1024 * 1024)} Mo / {total // (1024 * 1024)} Mo "
                       f"({ratio * 100:.0f} %)")
            if speed > 0 and not finished and elapsed >= 2:
                message += f" — {speed / (1024 * 1024):.1f} Mo/s, reste ~{_fmt_eta((total - done) / speed)}"
            progress = self.start_pct + int(ratio * (self.end_pct - self.start_pct))
            decile = int(ratio * 10)
            log_it = decile > self.last_logged_decile
            if log_it:
                self.last_logged_decile = decile
        _update_task(self.task_id, progress=progress, message=message)
        if log_it:
            logger.info(f"Tâche {self.task_id} — {message}")


async def _step_download(ctx: _PipelineContext) -> None:
    """Étape 1 — Téléchargement S3 et contrôle de complétude (taille)."""
    _update_task(ctx.task_id, status=TaskStatus.DOWNLOADING, progress=5,
                 message=f"Téléchargement de {ctx.filename} depuis Object Storage…")

    # Progression rafraîchie chaque seconde (Mo, %, débit, temps restant) sur
    # la plage 5 % → 35 % de la barre globale.
    download_progress = _TransferProgress(ctx.task_id, 5, 35, "Téléchargement")

    # La taille est déjà connue (pré-vol) → injectée pour éviter un HEAD redondant.
    await _run_blocking(lambda: s3_service.download_from_s3(
        ctx.s3_key, ctx.source_path, download_progress,
        creds=ctx.s3_creds, total_size=ctx.expected_size or None,
    ))

    actual_size = os.path.getsize(ctx.source_path)
    _update_task(ctx.task_id, source_size_bytes=actual_size)
    if ctx.expected_size and actual_size != ctx.expected_size:
        ctx.report.add("source.download", CheckLevel.ERROR,
                       f"Téléchargement incomplet : {actual_size} o reçus, {ctx.expected_size} o attendus.")
        _fail_if_incompatible(ctx)
    ctx.report.add("source.download", CheckLevel.OK, "Fichier source téléchargé intégralement.")

    # Empreinte d'intégrité de la source (audit) — optionnelle (lecture complète).
    if settings.compute_checksums:
        _update_task(ctx.task_id, progress=37,
                     message="Calcul de l'empreinte SHA-256 du fichier source…")
        source_sha256 = await _run_blocking(_compute_sha256, ctx.source_path)
        _update_task(ctx.task_id, source_sha256=source_sha256)
        logger.info(f"SHA-256 source ({ctx.filename}) : {source_sha256}")


async def _step_extract_archive(ctx: _PipelineContext) -> None:
    """
    Étape 1a — Archives OVA / vzdump : extraction du disque de démarrage.

    Le manifeste OVA ou les MD5 des extents VMA sont vérifiés pendant
    l'extraction ; l'archive est supprimée ensuite et le pipeline continue sur
    le disque extrait (VMDK / QCOW2 / RAW). La configuration de la VM d'origine
    (OS, firmware, vCPU/RAM, autres disques) est confrontée aux options choisies.
    """
    if ctx.source_format not in ARCHIVE_FORMATS:
        return
    label = "OVA" if ctx.source_format == SourceFormat.OVA else "vzdump"
    _update_task(ctx.task_id, progress=38, message=f"Extraction du disque de l'archive {label}…")
    ctx.report.source_format = ctx.source_format
    try:
        extracted = await _run_blocking(
            archive_extraction.extract_archive,
            ctx.source_path, ctx.filename, ctx.source_format, ctx.work_dir, ctx.report,
        )
    except archive_extraction.ArchiveError:
        _fail_if_incompatible(ctx)
        raise

    _cleanup_files(ctx.source_path)  # l'archive n'est plus nécessaire
    ctx.archive_format = ctx.source_format
    ctx.source_path, ctx.source_format = extracted.path, extracted.format
    # La taille virtuelle sera relue sur le disque extrait (en-tête / qemu-img).
    ctx.report.virtual_size_bytes = None
    ctx.requested_firmware = archive_extraction.apply_vm_hints(
        extracted.summary, ctx.os_type, ctx.requested_firmware, ctx.report
    )
    _publish_report(ctx)

    allocated = os.stat(ctx.source_path).st_blocks * 512
    if not _check_disk_space(allocated):
        raise RuntimeError("Espace disque insuffisant pour convertir le disque extrait de l'archive.")


async def _step_inspect_source(ctx: _PipelineContext) -> None:
    """Étape 1b — Contrôles complets de la source (en-tête + qemu-img info/check)."""
    _update_task(ctx.task_id, progress=38,
                 message=f"Contrôles de compatibilité de l'image {ctx.source_format.value.upper()}…")

    def _read_header() -> bytes:
        with open(ctx.source_path, "rb") as handle:
            return handle.read(settings.preflight_header_bytes)

    # Un disque brut (extrait d'un vzdump) n'a pas d'en-tête à contrôler.
    if ctx.source_format != SourceFormat.RAW:
        header = await _run_blocking(_read_header)
        disk_inspection.inspect_header(header, ctx.source_format, ctx.report)
        _fail_if_incompatible(ctx)  # jamais de qemu-img sur un en-tête refusé

    await _run_blocking(disk_inspection.inspect_with_qemu, ctx.source_path, ctx.source_format, ctx.report)
    ctx.virtual_size = ctx.report.virtual_size_bytes or 0
    _fail_if_incompatible(ctx)


async def _step_prepare_guest(ctx: _PipelineContext) -> None:
    """
    Étape 1c — Préparation de l'invité par virt-v2v (pilotes VirtIO, KVM).

    Le disque préparé (QCOW2) remplace la source pour la suite du pipeline ;
    le bus disque et le firmware configurés par virt-v2v sont repris pour les
    propriétés Glance (cf. `guest_preparation`).
    """
    if not ctx.prepare_guest:
        return
    _update_task(ctx.task_id, status=TaskStatus.CONVERTING, progress=40,
                 message="Préparation de l'invité pour KVM (virt-v2v)…")

    def on_stage(stage: str) -> None:
        _update_task(ctx.task_id, message=f"virt-v2v : {stage}")

    try:
        result = await _run_blocking(
            guest_prep.run_virt_v2v, ctx.source_path, ctx.source_format,
            os.path.join(ctx.work_dir, _V2V_DIR), "guest", ctx.disk_bus, ctx.v2v_caps, ctx.report, on_stage,
        )
    except guest_prep.GuestPreparationError:
        _fail_if_incompatible(ctx)
        raise

    _cleanup_files(ctx.source_path)
    ctx.source_path, ctx.source_format = result.path, SourceFormat.QCOW2
    if result.disk_bus:
        ctx.disk_bus = result.disk_bus
    if result.firmware and ctx.requested_firmware == FirmwareType.AUTO:
        ctx.requested_firmware = result.firmware
    _update_task(ctx.task_id, disk_bus=ctx.disk_bus.value)
    _publish_report(ctx)


async def _step_convert(ctx: _PipelineContext) -> None:
    """Étape 2 — Conversion en QCOW2, vérification bit à bit, contrôle de la sortie."""
    _update_task(ctx.task_id, status=TaskStatus.CONVERTING, progress=40,
                 message=f"Conversion de {ctx.filename} en QCOW2 (qemu-img)…")

    success = await _run_blocking(
        _run_qemu_convert, ctx.source_path, ctx.qcow2_path, ctx.source_format.value
    )
    if not success:
        raise RuntimeError(
            "La conversion qemu-img a échoué. "
            f"Vérifiez que le fichier {ctx.source_format.value.upper()} n'est pas corrompu."
        )

    if settings.verify_conversion:
        _update_task(ctx.task_id, progress=50,
                     message="Vérification bit à bit source ↔ QCOW2 (qemu-img compare)…")
        identical = await _run_blocking(
            disk_inspection.compare_images, ctx.source_path, ctx.source_format, ctx.qcow2_path
        )
        if not identical:
            ctx.report.add("output.compare", CheckLevel.ERROR,
                           "Le contenu du QCOW2 diffère de la source : conversion non fiable.")
            _fail_if_incompatible(ctx)
        ctx.report.add("output.compare", CheckLevel.OK,
                       "Contenu du QCOW2 identique à la source (qemu-img compare).")

    # Libérer la source dès que la conversion est validée
    _cleanup_files(ctx.source_path)

    qcow2_size = os.path.getsize(ctx.qcow2_path)
    _update_task(ctx.task_id, qcow2_size_bytes=qcow2_size, progress=55,
                 message="Contrôle du QCOW2 produit…")
    logger.info(f"QCOW2 généré : {ctx.qcow2_path} ({qcow2_size // (1024*1024)} Mo)")

    await _run_blocking(
        disk_inspection.check_converted_image, ctx.qcow2_path, ctx.virtual_size, ctx.report
    )
    _fail_if_incompatible(ctx)


async def _step_prepare_boot(ctx: _PipelineContext) -> None:
    """
    Étape 2b — Table de partitions → firmware (BIOS/UEFI), pilotes, `min_disk`.

    La réduction de taille virtuelle n'est appliquée que si toutes les
    partitions tiennent dans le disque cible ; sinon `min_disk` = taille
    virtuelle arrondie au Go supérieur (Nova refuse un flavor plus petit).
    """
    _update_task(ctx.task_id, progress=60,
                 message=f"Analyse du démarrage — taille virtuelle {ctx.virtual_size / GIB:.1f} Go…")

    head = await _run_blocking(disk_inspection.read_disk_head, ctx.qcow2_path)
    layout = disk_inspection.parse_partition_layout(head)
    ctx.firmware = disk_inspection.analyze_boot(
        layout, ctx.requested_firmware, ctx.os_type, ctx.disk_bus, ctx.report
    )
    min_disk_gb, shrink = disk_inspection.plan_min_disk(
        ctx.virtual_size, ctx.min_disk_gb, layout, ctx.report
    )

    if shrink:
        _update_task(ctx.task_id, progress=63,
                     message=f"Réduction de la taille virtuelle → {min_disk_gb} Go…")
        if not await _run_blocking(_resize_qcow2_header, ctx.qcow2_path, min_disk_gb):
            min_disk_gb = max(1, math.ceil(ctx.virtual_size / GIB))
            ctx.report.add("resize.failed", CheckLevel.WARNING,
                           f"Réduction échouée : taille d'origine conservée ({min_disk_gb} Go).")

    ctx.min_disk_gb = min_disk_gb
    _update_task(ctx.task_id, min_disk_gb=min_disk_gb, firmware=ctx.firmware.value)
    _publish_report(ctx)
    logger.info(f"min_disk = {min_disk_gb} Go, firmware = {ctx.firmware.value}")


async def _step_upload(ctx: _PipelineContext) -> str:
    """Étape 3 — Empreinte du QCOW2 puis import Glance (intégrité vérifiée)."""
    # Empreinte calculée juste avant l'upload pour correspondre exactement à
    # l'artefact importé dans Glance. Optionnelle (cf. COMPUTE_CHECKSUMS).
    if settings.compute_checksums:
        _update_task(ctx.task_id, progress=67, message="Calcul de l'empreinte SHA-256 du QCOW2…")
        qcow2_sha256 = await _run_blocking(_compute_sha256, ctx.qcow2_path)
        _update_task(ctx.task_id, qcow2_sha256=qcow2_sha256)
        logger.info(f"SHA-256 QCOW2 ({ctx.qcow2_filename}) : {qcow2_sha256}")

    _update_task(ctx.task_id, status=TaskStatus.UPLOADING_GLANCE, progress=70,
                 message=f"Import de {ctx.qcow2_filename} vers OVHcloud Glance…")

    return await _run_blocking(lambda: glance_service.upload_to_glance(
        qcow2_path=ctx.qcow2_path,
        image_name=ctx.image_name,
        min_disk_gb=ctx.min_disk_gb,
        min_ram_mb=ctx.min_ram_mb,
        disk_bus=ctx.disk_bus.value,
        os_type=ctx.os_type.value,
        creds=ctx.ovh_creds,
        firmware=ctx.firmware.value,
    ))


async def run_conversion_pipeline(
    task_id: str,
    s3_key: str,
    image_name: str,
    min_disk_gb: int = 0,
    min_ram_mb: int = 0,
    disk_bus: str = "scsi",
    os_type: str = "linux",
    s3_creds=None,
    ovh_creds=None,
    firmware: str = "auto",
    guest_preparation: str = "auto",
):
    """
    Point d'entrée de la conversion (à lancer via asyncio.create_task()).

    Acquiert un slot du sémaphore avant d'exécuter le pipeline : si le quota
    `MAX_CONCURRENT_CONVERSIONS` est atteint, la tâche reste en PENDING jusqu'à
    libération d'un slot, ce qui évite de saturer CPU et disque.

    `s3_creds` / `ovh_creds` sont le **snapshot** des credentials du profil actif
    au moment de la création de la tâche : les passer garantit qu'une migration
    reste liée au bon client même si le profil actif change (ou si la tâche
    patiente dans la file du sémaphore). À défaut, le profil actif est utilisé.
    """
    async with _conversion_semaphore:
        await _execute_pipeline(
            task_id=task_id,
            s3_key=s3_key,
            image_name=image_name,
            min_disk_gb=min_disk_gb,
            min_ram_mb=min_ram_mb,
            disk_bus=disk_bus,
            os_type=os_type,
            s3_creds=s3_creds,
            ovh_creds=ovh_creds,
            firmware=firmware,
            guest_preparation=guest_preparation,
        )


async def _execute_pipeline(task_id: str, s3_key: str, image_name: str, **options):
    """
    Pipeline complet de migration exécuté en tâche de fond.

    Étapes :
      0. Pré-vol : existence, espace disque, signature (Range S3)
      1. Téléchargement + contrôles de la source (en-tête, qemu-img info/check)
      2. Conversion QCOW2 + vérification bit à bit + contrôle de la sortie
      2b. Démarrage : firmware BIOS/UEFI, pilotes, min_disk / réduction sûre
      3. Import Glance (propriétés OVHcloud, attente `active`, intégrité)
      4. Nettoyage des fichiers temporaires + notification

    Args:
        task_id: identifiant de la tâche (créée par `create_conversion_task`).
        s3_key: clé de l'image source (.vmdk / .qcow2) dans le bucket.
        image_name: nom de l'image Glance.
        **options: min_disk_gb, min_ram_mb, disk_bus, os_type, firmware,
            s3_creds / ovh_creds (snapshot, cf. run_conversion_pipeline).

    Les erreurs ne sont pas propagées : la tâche passe en FAILED avec un
    message explicite (et le rapport de compatibilité si applicable).
    """
    ctx = _build_context(task_id, s3_key, image_name, **options)
    _update_task(task_id, source_format=ctx.source_format.value)

    try:
        await _step_preflight(ctx)
        await _step_download(ctx)
        await _step_extract_archive(ctx)
        await _step_inspect_source(ctx)
        await _step_prepare_guest(ctx)
        await _step_convert(ctx)
        await _step_prepare_boot(ctx)
        glance_image_id = await _step_upload(ctx)

        _update_task(
            task_id,
            status=TaskStatus.COMPLETED,
            progress=100,
            message=f"Image importée avec succès ! ID Glance : {glance_image_id}",
            glance_image_id=glance_image_id,
            min_disk_gb=ctx.min_disk_gb,
        )
        logger.info(f"Pipeline terminé pour la tâche {task_id} — Image Glance : {glance_image_id}")

    except S3ObjectNotFoundError as e:
        logger.error(f"Fichier S3 introuvable (tâche {task_id}) : {e}")
        _update_task(task_id, status=TaskStatus.FAILED,
                     message="Fichier introuvable dans Object Storage.", error=str(e))

    except disk_inspection.IncompatibleImageError as e:
        logger.warning(f"Image incompatible (tâche {task_id}) : {e}")
        _update_task(task_id, status=TaskStatus.FAILED,
                     message="Image source incompatible avec OVHcloud — voir les contrôles.",
                     error=str(e), compatibility=e.report.model_copy(deep=True))

    except Exception as e:
        logger.exception(f"Erreur dans le pipeline de conversion (tâche {task_id})")
        _update_task(task_id, status=TaskStatus.FAILED,
                     message="Échec de la conversion.", error=str(e))

    finally:
        _release_disk(task_id)
        # Nettoyage systématique des fichiers temporaires
        _cleanup_files(ctx.source_path, ctx.qcow2_path)
        # Sorties virt-v2v (disque préparé, description, journal)
        shutil.rmtree(os.path.join(ctx.work_dir, _V2V_DIR), ignore_errors=True)
        # Supprimer le répertoire de travail s'il est vide
        try:
            if os.path.exists(ctx.work_dir):
                os.rmdir(ctx.work_dir)
        except OSError:
            pass  # Le répertoire n'est pas vide, on laisse

        # Notification de fin (best-effort, ne fait jamais échouer la tâche).
        # Exécutée dans un thread car webhook/SMTP sont des appels bloquants.
        await _notify_finished(task_id)


async def _notify_finished(task_id: str):
    """Envoie la notification de fin si la tâche est dans un état terminal."""
    task = _tasks.get(task_id)
    if task is None or task.status not in _TERMINAL_STATUSES:
        return
    try:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None, lambda: notification_service.notify_task_finished(task)
        )
    except Exception:  # noqa: BLE001 — best-effort, ne jamais propager
        logger.exception(f"Notification de fin échouée pour la tâche {task_id}")


def create_conversion_task(
    s3_key: str,
    image_name: str,
    min_disk_gb: int = 0,
    min_ram_mb: int = 0,
    disk_bus: str = "scsi",
    os_type: str = "linux",
    firmware: str = "auto",
    bucket: Optional[str] = None,
    guest_preparation: str = "auto",
) -> TaskInfo:
    """
    Crée une nouvelle tâche de conversion et retourne ses informations.
    La tâche doit ensuite être lancée via run_conversion_pipeline().

    Args:
        s3_key: clé de l'image source (.vmdk / .qcow2).
        image_name: nom de l'image Glance.
        min_disk_gb / min_ram_mb: dimensionnement minimal déclaré dans Glance.
        disk_bus / os_type / firmware: valeurs (str ou Enum) des propriétés matérielles.
        bucket: bucket source (défaut : bucket configuré du profil).

    Returns:
        La `TaskInfo` créée (état PENDING).
    """
    _evict_old_tasks()
    task_id = str(uuid.uuid4())[:8]

    # Région de destination (où résident les données) pour le rapport/souveraineté
    region = config_store.s3.region if config_store.s3 else None

    try:
        source_format = source_format_from_filename(s3_key).value
    except ValueError:
        source_format = None
    catalog_entry = image_catalog.classify_disk_image(s3_key)

    task = TaskInfo(
        task_id=task_id,
        status=TaskStatus.PENDING,
        progress=0,
        message="Tâche créée, en attente de lancement…",
        s3_key=s3_key,
        image_name=image_name,
        region=region,
        # Profil client actif (multi-tenant MSP) — tracé dans le rapport
        profile=config_store.active_profile,
        min_disk_gb=min_disk_gb,
        min_ram_mb=min_ram_mb,
        disk_bus=getattr(disk_bus, "value", disk_bus),
        os_type=getattr(os_type, "value", os_type),
        firmware=getattr(firmware, "value", firmware),
        guest_preparation=getattr(guest_preparation, "value", guest_preparation),
        source_format=source_format,
        bucket=bucket or (config_store.s3.bucket_name if config_store.s3 else None),
        source_platform=catalog_entry.platform.value if catalog_entry else None,
    )
    _tasks[task_id] = task
    logger.info(f"Tâche de conversion créée : {task_id} pour {s3_key}")
    return task
