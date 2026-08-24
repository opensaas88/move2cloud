"""
Service de conversion — Orchestre le pipeline complet :
  1. Téléchargement du VMDK depuis S3
  2. Conversion VMDK → QCOW2 via qemu-img
  3. Upload du QCOW2 vers Glance (OVHcloud)
  4. Nettoyage des fichiers temporaires

Ce service gère son propre état via un dictionnaire de tâches en mémoire.
En production, utiliser Redis ou une base de données pour persister l'état.
"""

import asyncio
import hashlib
import json
import logging
import os
import shutil
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.config import TEMP_DIR, config_store, settings
from app.models.schemas import TaskInfo, TaskStatus
from app.services import glance_service, notification_service, s3_service
from app.services.s3_service import S3ObjectNotFoundError

logger = logging.getLogger(__name__)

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


def _check_disk_space(required_bytes: int, path: str = TEMP_DIR) -> bool:
    """
    Vérifie qu'il y a assez d'espace disque disponible.
    On a besoin d'environ 2x la taille du fichier (VMDK + QCOW2).
    """
    stat = shutil.disk_usage(path)
    available = stat.free
    # Marge de sécurité : 2.5x la taille requise (VMDK + QCOW2)
    needed = required_bytes * 2.5
    if available < needed:
        logger.warning(
            f"Espace disque insuffisant : {available} disponible, "
            f"{needed} requis"
        )
        return False
    return True


def _build_qemu_cmd(vmdk_path: str, qcow2_path: str) -> list[str]:
    """
    Construit la commande `qemu-img convert` selon la configuration.

    Options (cf. settings) :
      - compression zlib (`-c`) : réduit la taille transférée au prix de CPU ;
      - coroutines parallèles (`-m`) : accélère la conversion ;
      - écritures out-of-order (`-W`) : gain de perf, mais incompatible avec la
        compression — on ne l'active donc que si la compression est désactivée.
    """
    cmd = ["qemu-img", "convert", "-f", "vmdk", "-O", "qcow2"]

    if settings.qemu_compress:
        cmd.append("-c")  # Compression zlib
    if settings.qemu_coroutines and settings.qemu_coroutines > 1:
        cmd += ["-m", str(settings.qemu_coroutines)]
    if settings.qemu_out_of_order and not settings.qemu_compress:
        cmd.append("-W")  # Out-of-order writes (incompatible avec -c)

    cmd += ["-p", vmdk_path, qcow2_path]  # -p : progression
    return cmd


def _run_qemu_convert(vmdk_path: str, qcow2_path: str) -> bool:
    """Convertit un VMDK en QCOW2 via qemu-img (voir `_build_qemu_cmd`)."""
    cmd = _build_qemu_cmd(vmdk_path, qcow2_path)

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


def _get_image_info(image_path: str) -> dict:
    """
    Récupère les infos d'une image disque via qemu-img info.
    Returns: dict avec virtual-size, actual-size, format
    """
    cmd = ["qemu-img", "info", "--output=json", image_path]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if result.returncode == 0:
            info = json.loads(result.stdout)
            virtual_gb = info.get("virtual-size", 0) // (1024**3)
            actual_mb = info.get("actual-size", 0) // (1024**2)
            logger.info(
                f"Image {os.path.basename(image_path)} — "
                f"virtuelle : {virtual_gb} Go, réelle : {actual_mb} Mo"
            )
            return info
    except Exception as e:
        logger.warning(f"Impossible de lire les infos image : {e}")
    return {}


def _resize_qcow2_header(qcow2_path: str, target_gb: int) -> bool:
    """
    Modifie la taille virtuelle dans le header QCOW2 via qemu-img resize.

    Sur un fichier QCOW2 (sparse), --shrink ne tronque PAS les clusters
    de données — il change uniquement le champ virtual_size du header.
    Quand Nova déploie l'image, il crée un disque de target_gb.

    PRÉREQUIS : les données réelles (partitions + filesystem) doivent
    tenir dans target_gb. Sinon la VM ne bootera pas.

    Args:
        qcow2_path: Chemin du fichier QCOW2
        target_gb: Nouvelle taille virtuelle en Go

    Returns:
        True si succès
    """
    cmd = ["qemu-img", "resize", "--shrink", qcow2_path, f"{target_gb}G"]
    logger.info(f"Resize header QCOW2 : {' '.join(cmd)}")

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=300,
        )
        if result.returncode != 0:
            logger.error(f"qemu-img resize échoué : {result.stderr}")
            return False

        logger.info(f"Header QCOW2 mis à jour → taille virtuelle = {target_gb} Go")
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
    Supprime les fichiers temporaires (VMDK et QCOW2 locaux).
    Appelé après succès ou échec pour libérer l'espace disque.
    """
    for path in paths:
        try:
            if path and os.path.exists(path):
                os.remove(path)
                logger.info(f"Fichier temporaire supprimé : {path}")
        except OSError as e:
            logger.warning(f"Impossible de supprimer {path} : {e}")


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
        )


async def _execute_pipeline(
    task_id: str,
    s3_key: str,
    image_name: str,
    min_disk_gb: int = 0,
    min_ram_mb: int = 0,
    disk_bus: str = "scsi",
    os_type: str = "linux",
    s3_creds=None,
    ovh_creds=None,
):
    """
    Pipeline complet de conversion exécuté en tâche de fond.

    Étapes :
      1. Télécharger le VMDK depuis S3
      2. Convertir en QCOW2 avec qemu-img
      3. Uploader vers Glance (OVH)
      4. Nettoyer les fichiers temporaires

    `s3_creds` / `ovh_creds` : snapshot des credentials (cf. run_conversion_pipeline).
    """
    # Préparer les chemins temporaires
    work_dir = os.path.join(TEMP_DIR, task_id)
    os.makedirs(work_dir, exist_ok=True)

    filename = os.path.basename(s3_key)
    vmdk_path = os.path.join(work_dir, filename)
    qcow2_filename = Path(filename).stem + ".qcow2"
    qcow2_path = os.path.join(work_dir, qcow2_filename)

    try:
        # ── Étape 0 : Existence + taille + espace disque AVANT téléchargement ──
        # On vérifie l'espace disque à partir de la taille annoncée par S3, pour
        # échouer immédiatement plutôt qu'après avoir rempli le disque avec un
        # VMDK de plusieurs centaines de Go.
        _update_task(
            task_id,
            status=TaskStatus.DOWNLOADING,
            progress=2,
            message=f"Vérification de {filename} dans Object Storage…",
        )

        loop = asyncio.get_event_loop()
        head = await loop.run_in_executor(
            None,
            lambda: s3_service.check_object_exists(s3_key, creds=s3_creds),
        )
        expected_size = head.get("ContentLength", 0)

        if expected_size and not _check_disk_space(expected_size):
            raise RuntimeError(
                f"Espace disque insuffisant pour la conversion. "
                f"Fichier : {expected_size // (1024*1024)} Mo, "
                f"espace nécessaire : ~{int(expected_size * 2.5) // (1024*1024)} Mo"
            )

        # ── Étape 1 : Téléchargement depuis S3 ──────────────────
        _update_task(
            task_id,
            status=TaskStatus.DOWNLOADING,
            progress=5,
            message=f"Téléchargement de {filename} depuis Object Storage…",
        )

        # Throttle : ne met à jour la tâche que tous les ≥2 % (ou à la fin)
        # pour éviter des centaines de mises à jour/logs par téléchargement.
        last_reported = {"pct": -2}

        def download_progress(bytes_transferred, total):
            """Callback de progression du téléchargement."""
            pct = min(int((bytes_transferred / total) * 30) + 5, 35)  # 5% à 35%
            if pct - last_reported["pct"] < 2 and bytes_transferred < total:
                return
            last_reported["pct"] = pct
            _update_task(
                task_id,
                progress=pct,
                message=f"Téléchargement : {bytes_transferred // (1024*1024)} Mo "
                        f"/ {total // (1024*1024)} Mo",
            )

        # Exécuter le téléchargement dans un thread pour ne pas bloquer.
        # La taille est déjà connue (Étape 0) → on l'injecte pour éviter un
        # head_object redondant.
        file_size = await loop.run_in_executor(
            None,
            lambda: s3_service.download_from_s3(
                s3_key, vmdk_path, download_progress,
                creds=s3_creds, total_size=expected_size or None,
            ),
        )

        # Mémoriser la taille source (rapport de migration)
        _update_task(task_id, source_size_bytes=file_size)

        # ── Empreinte d'intégrité du VMDK source (audit / non-altération) ──
        # Optionnelle : chaque empreinte impose une lecture complète du disque.
        if settings.compute_checksums:
            _update_task(
                task_id,
                progress=37,
                message="Calcul de l'empreinte SHA-256 du fichier source…",
            )
            source_sha256 = await loop.run_in_executor(
                None, lambda: _compute_sha256(vmdk_path)
            )
            _update_task(task_id, source_sha256=source_sha256)
            logger.info(f"SHA-256 source ({filename}) : {source_sha256}")

        # ── Étape 2 : Conversion VMDK → QCOW2 ──────────────────
        _update_task(
            task_id,
            status=TaskStatus.CONVERTING,
            progress=40,
            message=f"Conversion de {filename} en QCOW2 (qemu-img)…",
        )

        success = await loop.run_in_executor(
            None,
            lambda: _run_qemu_convert(vmdk_path, qcow2_path),
        )

        if not success:
            raise RuntimeError(
                "La conversion qemu-img a échoué. "
                "Vérifiez que le fichier VMDK n'est pas corrompu."
            )

        # Supprimer le VMDK local dès que la conversion est terminée
        _cleanup_files(vmdk_path)

        qcow2_size = os.path.getsize(qcow2_path)
        _update_task(task_id, qcow2_size_bytes=qcow2_size)
        logger.info(
            f"QCOW2 généré : {qcow2_path} ({qcow2_size // (1024*1024)} Mo)"
        )

        # ── Étape 2b : Vérifier la taille virtuelle et resize si nécessaire ──
        info = await loop.run_in_executor(
            None, lambda: _get_image_info(qcow2_path)
        )
        virtual_size = info.get("virtual-size", 0)
        virtual_size_gb = virtual_size // (1024**3) if virtual_size else 0

        _update_task(
            task_id,
            progress=60,
            message=f"Taille virtuelle détectée : {virtual_size_gb} Go",
        )

        # Si min_disk_gb est spécifié et < taille virtuelle, on resize
        # qemu-img resize --shrink sur QCOW2 ne modifie QUE le header
        # (pas de troncature de données car QCOW2 est sparse).
        # Les données réelles doivent tenir dans la taille cible !
        if min_disk_gb > 0 and virtual_size_gb > min_disk_gb:
            logger.info(
                f"Taille virtuelle ({virtual_size_gb} Go) > "
                f"disque cible ({min_disk_gb} Go) → resize du header QCOW2"
            )
            _update_task(
                task_id,
                progress=63,
                message=f"Resize taille virtuelle : {virtual_size_gb} Go → {min_disk_gb} Go…",
            )

            resize_ok = await loop.run_in_executor(
                None,
                lambda: _resize_qcow2_header(qcow2_path, min_disk_gb)
            )

            if resize_ok:
                # Vérifier
                new_info = await loop.run_in_executor(
                    None, lambda: _get_image_info(qcow2_path)
                )
                new_virt = new_info.get("virtual-size", 0) // (1024**3)
                _update_task(
                    task_id,
                    progress=66,
                    message=f"Taille virtuelle réduite à {new_virt} Go",
                )
            else:
                logger.warning("Resize échoué, on continue avec la taille d'origine")
        elif min_disk_gb == 0 and virtual_size_gb > 0:
            # Pas de resize demandé — on met min_disk = taille virtuelle
            # pour que l'UI affiche le flavor requis
            min_disk_gb = virtual_size_gb
            logger.info(f"Pas de resize — min_disk = {min_disk_gb} Go")

        # ── Empreinte d'intégrité du QCOW2 (après resize éventuel) ──
        # Calculée juste avant l'upload pour correspondre exactement à l'artefact
        # importé dans Glance. Optionnelle (cf. COMPUTE_CHECKSUMS).
        if settings.compute_checksums:
            qcow2_sha256 = await loop.run_in_executor(
                None, lambda: _compute_sha256(qcow2_path)
            )
            _update_task(task_id, qcow2_sha256=qcow2_sha256)
            logger.info(f"SHA-256 QCOW2 ({qcow2_filename}) : {qcow2_sha256}")

        # ── Étape 3 : Upload vers Glance (OVH) ─────────────────
        _update_task(
            task_id,
            status=TaskStatus.UPLOADING_GLANCE,
            progress=70,
            message=f"Import de {qcow2_filename} vers OVHcloud Glance…",
        )

        glance_image_id = await loop.run_in_executor(
            None,
            lambda: glance_service.upload_to_glance(
                qcow2_path=qcow2_path,
                image_name=image_name,
                min_disk_gb=min_disk_gb,
                min_ram_mb=min_ram_mb,
                disk_bus=disk_bus,
                os_type=os_type,
                creds=ovh_creds,
            ),
        )

        # ── Étape 4 : Succès ! ──────────────────────────────────
        _update_task(
            task_id,
            status=TaskStatus.COMPLETED,
            progress=100,
            message=f"Image importée avec succès ! ID Glance : {glance_image_id}",
            glance_image_id=glance_image_id,
            min_disk_gb=min_disk_gb,
        )
        logger.info(
            f"Pipeline terminé pour la tâche {task_id} — "
            f"Image Glance : {glance_image_id}"
        )

    except S3ObjectNotFoundError as e:
        logger.error(f"Fichier S3 introuvable (tâche {task_id}) : {e}")
        _update_task(
            task_id,
            status=TaskStatus.FAILED,
            message="Fichier introuvable dans Object Storage.",
            error=str(e),
        )

    except Exception as e:
        logger.exception(f"Erreur dans le pipeline de conversion (tâche {task_id})")
        _update_task(
            task_id,
            status=TaskStatus.FAILED,
            message="Échec de la conversion.",
            error=str(e),
        )

    finally:
        # Nettoyage systématique des fichiers temporaires
        _cleanup_files(vmdk_path, qcow2_path)
        # Supprimer le répertoire de travail s'il est vide
        try:
            if os.path.exists(work_dir):
                os.rmdir(work_dir)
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
) -> TaskInfo:
    """
    Crée une nouvelle tâche de conversion et retourne ses informations.
    La tâche doit ensuite être lancée via run_conversion_pipeline().
    """
    _evict_old_tasks()
    task_id = str(uuid.uuid4())[:8]

    # Région de destination (où résident les données) pour le rapport/souveraineté
    region = config_store.s3.region if config_store.s3 else None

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
        disk_bus=disk_bus,
        os_type=os_type,
    )
    _tasks[task_id] = task
    logger.info(f"Tâche de conversion créée : {task_id} pour {s3_key}")
    return task
