"""
Préparation de l'invité avec **virt-v2v** — adaptation du système d'exploitation
de la VM (Windows ou Linux) à l'hyperviseur KVM d'OVHcloud avant l'import Glance.

Sans préparation, une VM Windows issue de VMware (ou d'un KVM sans pilotes
VirtIO) ne trouve pas son disque au démarrage sur un bus VirtIO
(`INACCESSIBLE_BOOT_DEVICE`, `0xc0000225`…). virt-v2v :

  - inspecte le disque (OS, version, chargeur de démarrage, firmware) ;
  - **Windows** : installe les pilotes VirtIO (viostor/vioscsi, NetKVM,
    balloon…) depuis `virtio-win`, les déclare comme pilotes de démarrage
    (registre / CriticalDeviceDatabase), installe qemu-guest-agent au premier
    démarrage (via `rhsrvany.exe`) et désinstalle VMware Tools ;
  - **Linux** : régénère l'initramfs avec les modules virtio, adapte fstab /
    grub, retire VMware Tools ;
  - produit un QCOW2 et une description libvirt indiquant le bus disque et le
    firmware effectivement configurés, repris pour les propriétés Glance.

Le disque est **volontairement modifié** : la comparaison bit à bit du
pipeline porte alors sur l'image préparée → QCOW2 final.

Prérequis (cf. `capabilities()`) : `virt-v2v` (+ libguestfs, noyau lisible
pour l'appliance), et pour Windows `virtio-win` (ISO ou répertoire,
`VIRTIO_WIN`) et `rhsrvany.exe` dans `VIRT_TOOLS_DIR`.

Example:
    >>> caps = capabilities()
    >>> report = CompatibilityReport()
    >>> if plan_preparation(GuestPreparation.AUTO, OSType.WINDOWS, caps, report):
    ...     result = run_virt_v2v("/w/src.vmdk", SourceFormat.VMDK, "/w/v2v", "web01",
    ...                           DiskBus.SCSI, caps, report)
"""

import dataclasses
import functools
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from typing import Callable, Optional
from xml.etree import ElementTree

from app.config import settings
from app.models.schemas import (
    CheckLevel,
    CompatibilityReport,
    DiskBus,
    FirmwareType,
    GuestPreparation,
    OSType,
    SourceFormat,
)

logger = logging.getLogger(__name__)

# Emplacements par défaut de virtio-win (paquets Fedora/RHEL, montage Docker).
_DEFAULT_VIRTIO_WIN = ("/usr/share/virtio-win/virtio-win.iso", "/usr/share/virtio-win")
_FIRSTBOOT_TOOLS = ("rhsrvany.exe", "pvvxsvc.exe")
_STAGE_RE = re.compile(r"^\[\s*[\d.]+\]\s+(.+)$")
_CONVERTING_RE = re.compile(r"Converting (.+?) to run on KVM")
# Nombre de lignes de journal conservées pour le diagnostic d'un échec.
_LOG_TAIL = 40
# virt-v2v (bus libvirt) → bus disque Glance.
_LIBVIRT_BUS = {"virtio": DiskBus.VIRTIO, "scsi": DiskBus.SCSI, "ide": DiskBus.IDE, "sata": DiskBus.IDE}


class GuestPreparationError(RuntimeError):
    """virt-v2v a échoué (inspection, conversion ou délai dépassé)."""


@dataclass(frozen=True)
class V2vCapabilities:
    """
    Disponibilité de virt-v2v et de ses dépendances sur ce serveur.

    Attributes:
        available: binaire virt-v2v exécutable.
        version: version déclarée (`virt-v2v --version`).
        block_driver_option: option `--block-driver` prise en charge (≥ 2.3),
            nécessaire pour préparer Windows au bus virtio-scsi.
        virtio_win: chemin de l'ISO / du répertoire virtio-win, ou None.
        firstboot_tool: `rhsrvany.exe` (ou `pvvxsvc.exe`) présent.
        kvm: accélération matérielle disponible (sinon émulation, plus lente).
    """
    available: bool = False
    version: Optional[str] = None
    block_driver_option: bool = False
    virtio_win: Optional[str] = None
    firstboot_tool: bool = False
    kvm: bool = False

    @property
    def windows_ready(self) -> bool:
        """Toutes les dépendances nécessaires à une préparation Windows sont présentes."""
        return self.available and bool(self.virtio_win) and self.firstboot_tool

    def missing_for(self, os_type: OSType) -> list[str]:
        """Dépendances manquantes pour préparer un invité de ce type."""
        missing = [] if self.available else ["virt-v2v (paquet virt-v2v + libguestfs)"]
        if os_type == OSType.WINDOWS:
            if not self.virtio_win:
                missing.append("pilotes virtio-win (ISO ou répertoire, variable VIRTIO_WIN)")
            if not self.firstboot_tool:
                missing.append(f"rhsrvany.exe dans {settings.virt_tools_dir}")
        return missing

    def as_dict(self) -> dict:
        """Représentation JSON (endpoint de capacités)."""
        return {
            "available": self.available, "version": self.version,
            "block_driver_option": self.block_driver_option,
            "virtio_win": self.virtio_win, "firstboot_tool": self.firstboot_tool,
            "kvm": self.kvm, "windows_ready": self.windows_ready, "linux_ready": self.available,
        }


def _has_drivers(path: str) -> bool:
    """
    Vrai si `path` est une ISO non vide ou un répertoire contenant des pilotes.

    L'image Docker crée toujours `/usr/share/virtio-win` : l'existence du
    répertoire ne prouve rien, on y cherche au moins un fichier `.inf`.
    """
    if os.path.isfile(path):
        return os.path.getsize(path) > 0
    return any(name.lower().endswith(".inf") for _, _, files in os.walk(path) for name in files)


def _resolve_virtio_win() -> Optional[str]:
    """Chemin virtio-win configuré (`VIRTIO_WIN`) ou emplacement standard contenant des pilotes."""
    candidates = [settings.virtio_win] if settings.virtio_win else list(_DEFAULT_VIRTIO_WIN)
    return next((path for path in candidates if path and _has_drivers(path)), None)


@functools.lru_cache(maxsize=1)
def _probe_binary() -> V2vCapabilities:
    """
    Interroge le binaire virt-v2v (version, options). Mis en cache par processus :
    il fait partie de l'image et ne change pas en cours de route.
    """
    binary = shutil.which(settings.virt_v2v_binary)
    if not binary:
        return V2vCapabilities()
    try:
        version = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=30).stdout
        help_text = subprocess.run([binary, "--help"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning(f"virt-v2v présent mais inutilisable : {exc}")
        return V2vCapabilities()
    return V2vCapabilities(
        available=True,
        version=version.strip().removeprefix("virt-v2v").strip() or None,
        block_driver_option="--block-driver" in help_text,
    )


def capabilities() -> V2vCapabilities:
    """
    Détecte virt-v2v et ses dépendances.

    Les pilotes et l'outil de premier démarrage sont cherchés à chaque appel :
    montés par volume, ils peuvent être ajoutés sans redémarrer le serveur.
    """
    return dataclasses.replace(
        _probe_binary(),
        virtio_win=_resolve_virtio_win(),
        firstboot_tool=any(os.path.exists(os.path.join(settings.virt_tools_dir, t)) for t in _FIRSTBOOT_TOOLS),
        kvm=os.path.exists("/dev/kvm"),
    )


def plan_preparation(
    requested: GuestPreparation, os_type: OSType, caps: V2vCapabilities, report: CompatibilityReport,
) -> bool:
    """
    Décide si l'invité doit être préparé par virt-v2v.

    - `none` : jamais ;
    - `virt-v2v` : toujours ; dépendance manquante → contrôle **bloquant** ;
    - `auto` : pour Windows si toutes les dépendances sont présentes, sinon
      avertissement (l'image est importée sans pilotes injectés).

    Returns:
        True si virt-v2v doit être exécuté.
    """
    if requested == GuestPreparation.NONE:
        return False
    missing = caps.missing_for(os_type)
    if requested == GuestPreparation.VIRT_V2V:
        if missing:
            report.add("v2v.unavailable", CheckLevel.ERROR,
                       f"Préparation virt-v2v demandée mais impossible : manquant — {', '.join(missing)}.")
            return False
        return True
    if os_type != OSType.WINDOWS:
        return False
    if missing:
        report.add("v2v.unavailable", CheckLevel.WARNING,
                   "Windows : préparation automatique virt-v2v indisponible (manquant — "
                   f"{', '.join(missing)}). Les pilotes VirtIO ne seront pas injectés.")
        return False
    return True


@dataclass
class V2vResult:
    """
    Résultat d'une préparation virt-v2v.

    Attributes:
        path: QCOW2 préparé.
        guest: description de l'OS détecté (« Windows Server 2016 Standard »…).
        disk_bus: bus disque configuré par virt-v2v (pilotes installés).
        firmware: firmware détecté (BIOS / UEFI).
        nic_model: modèle de carte réseau configuré (virtio, e1000, rtl8139…).
        warnings: avertissements émis par virt-v2v.
        notes: messages informatifs de virt-v2v (pilotes installés, agent…).
    """
    path: str
    guest: Optional[str] = None
    disk_bus: Optional[DiskBus] = None
    firmware: Optional[FirmwareType] = None
    nic_model: Optional[str] = None
    warnings: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


def build_v2v_command(
    source_path: str, source_format: SourceFormat, out_dir: str, name: str,
    block_driver: Optional[str], caps: V2vCapabilities,
) -> list[str]:
    """
    Construit la ligne de commande virt-v2v (sans shell → pas d'injection).

    `-if` impose le format d'entrée (pas de détection automatique) et
    `--root single` refuse les disques multi-systèmes au lieu d'en choisir un.
    """
    cmd = [settings.virt_v2v_binary, "-i", "disk", "-if", source_format.value, source_path,
           "-o", "local", "-os", out_dir, "-of", "qcow2", "-on", name, "--root", "single"]
    if block_driver and caps.block_driver_option:
        cmd += ["--block-driver", block_driver]
    return cmd


@dataclass
class V2vLog:
    """Informations extraites du journal virt-v2v."""
    guest: Optional[str] = None
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # messages informatifs « virt-v2v: … »
    error: Optional[str] = None


def parse_v2v_output(lines: list[str]) -> V2vLog:
    """
    Extrait du journal virt-v2v l'OS converti, les avertissements, les messages
    informatifs et l'erreur.

    Un message `virt-v2v: …` peut s'étendre sur plusieurs lignes ; il se
    termine à la ligne vide, à une étape `[ t ]` ou au message `virt-v2v:` suivant.
    """
    log = V2vLog()
    blocks: list[tuple[str, list[str]]] = []
    current: Optional[list[str]] = None
    for raw in lines:
        line = raw.rstrip()
        match = _CONVERTING_RE.search(line)
        if match:
            log.guest = match.group(1)
        if line.startswith("virt-v2v:"):
            body = line.removeprefix("virt-v2v:").strip()
            kind = next((k for k in ("warning", "error") if body.startswith(f"{k}:")), "note")
            current = [body.removeprefix(f"{kind}:").strip()]
            blocks.append((kind, current))
        elif current is not None and line and not _STAGE_RE.match(line):
            current.append(line.strip())
        else:
            current = None
    for kind, parts in blocks:
        text = " ".join(parts)
        if kind == "warning":
            log.warnings.append(text)
        elif kind == "error":
            log.error = text
        else:
            log.notes.append(text)
    return log


def parse_v2v_domain(xml_text: str) -> tuple[Optional[DiskBus], Optional[FirmwareType], Optional[str]]:
    """
    Lit dans la description libvirt produite par virt-v2v le bus du premier
    disque, le firmware et le modèle de carte réseau.
    """
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError:
        return None, None, None
    os_el = root.find("os")
    firmware = None
    if os_el is not None:
        is_efi = os_el.get("firmware") == "efi" or os_el.find("loader") is not None
        firmware = FirmwareType.UEFI if is_efi else FirmwareType.BIOS
    target = root.find("./devices/disk[@device='disk']/target")
    bus = _LIBVIRT_BUS.get(target.get("bus")) if target is not None else None
    model = root.find("./devices/interface/model")
    return bus, firmware, model.get("type") if model is not None else None


def run_virt_v2v(
    source_path: str,
    source_format: SourceFormat,
    out_dir: str,
    name: str,
    disk_bus: DiskBus,
    caps: V2vCapabilities,
    report: CompatibilityReport,
    on_stage: Optional[Callable[[str], None]] = None,
) -> V2vResult:
    """
    Prépare l'invité avec virt-v2v (entrée disque local → sortie QCOW2 locale).

    Args:
        source_path: disque source (VMDK / QCOW2 / RAW).
        source_format: format imposé à virt-v2v.
        out_dir: répertoire de sortie (créé si besoin).
        name: nom de la VM (préfixe des fichiers produits).
        disk_bus: bus demandé (scsi → `--block-driver virtio-scsi`).
        caps: capacités détectées.
        report: rapport enrichi (résultat, avertissements, bus/firmware retenus).
        on_stage: rappel appelé à chaque étape annoncée par virt-v2v.

    Returns:
        Le `V2vResult` (QCOW2 préparé et configuration détectée).

    Raises:
        GuestPreparationError: échec, délai dépassé ou sortie absente
            (un contrôle ERROR `v2v.failed` est ajouté au rapport).
    """
    os.makedirs(out_dir, exist_ok=True)
    block_driver = {DiskBus.SCSI: "virtio-scsi", DiskBus.VIRTIO: "virtio-blk"}.get(disk_bus)
    cmd = build_v2v_command(source_path, source_format, out_dir, name, block_driver, caps)
    lines = _execute(cmd, out_dir, on_stage)
    log = parse_v2v_output(lines)

    output = os.path.join(out_dir, f"{name}-sda")
    if log.error or not os.path.exists(output):
        reason = log.error or "aucun disque produit"
        logger.error("virt-v2v a échoué — fin du journal :\n" + "".join(lines[-_LOG_TAIL:]))
        report.add("v2v.failed", CheckLevel.ERROR,
                   f"Préparation virt-v2v échouée : {reason[:400]}. Si le disque n'est pas un disque "
                   "système, relancez avec la préparation « aucune ».")
        raise GuestPreparationError(reason)

    xml_path = os.path.join(out_dir, f"{name}.xml")
    bus = firmware = nic = None
    if os.path.exists(xml_path):
        with open(xml_path, encoding="utf-8") as handle:
            bus, firmware, nic = parse_v2v_domain(handle.read())
    result = V2vResult(path=output, guest=log.guest, disk_bus=bus, firmware=firmware,
                       nic_model=nic, warnings=tuple(log.warnings), notes=tuple(log.notes))
    _report_result(result, disk_bus, block_driver, caps, report)
    return result


def _execute(cmd: list[str], out_dir: str, on_stage: Optional[Callable[[str], None]]) -> list[str]:
    """Lance virt-v2v, diffuse ses étapes, journalise et applique le délai maximal."""
    # Répertoire temporaire court et dédié : virt-v2v y crée des sockets UNIX
    # (qemu-nbd), dont le chemin complet est limité à 108 octets.
    tmp_dir = tempfile.mkdtemp(prefix="v2v-")
    try:
        return _execute_in(cmd, out_dir, on_stage, tmp_dir)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _execute_in(cmd: list[str], out_dir: str, on_stage: Optional[Callable[[str], None]], tmp_dir: str) -> list[str]:
    """Corps de `_execute` (répertoire temporaire fourni)."""
    env = {**os.environ, "LIBGUESTFS_BACKEND": settings.libguestfs_backend, "TMPDIR": tmp_dir}
    virtio_win = _resolve_virtio_win()
    if virtio_win:
        env["VIRTIO_WIN"] = virtio_win
    logger.info(f"Exécution : {' '.join(cmd)}")
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, text=True, env=env)
    except OSError as exc:
        raise GuestPreparationError(f"virt-v2v n'a pas pu être lancé : {exc}") from exc

    timer = threading.Timer(settings.v2v_timeout_seconds, proc.kill)
    timer.start()
    lines: list[str] = []
    try:
        with open(os.path.join(out_dir, "virt-v2v.log"), "w", encoding="utf-8") as log:
            for line in proc.stdout:
                log.write(line)
                lines.append(line)
                stage = _STAGE_RE.match(line.strip())
                if stage and on_stage:
                    on_stage(stage.group(1))
        returncode = proc.wait()
    finally:
        timer.cancel()
    if returncode != 0 and not any(line.startswith("virt-v2v: error:") for line in lines):
        tail = " ".join(line.strip() for line in lines[-_LOG_TAIL:] if line.strip())
        lines.append(f"virt-v2v: error: code retour {returncode} (délai dépassé ou arrêt) — {tail[-300:]}")
    return lines


def _report_result(result: V2vResult, requested_bus: DiskBus, block_driver: Optional[str],
                   caps: V2vCapabilities, report: CompatibilityReport) -> None:
    """Ajoute au rapport le résultat de la préparation et ses conséquences Glance."""
    report.add("v2v.done", CheckLevel.OK,
               f"Invité préparé par virt-v2v {caps.version or ''}".rstrip()
               + (f" : {result.guest}" if result.guest else "")
               + " — pilotes VirtIO et configuration KVM appliqués.")
    for warning in result.warnings:
        report.add("v2v.warning", CheckLevel.WARNING, f"virt-v2v : {warning}")
    for note in result.notes:
        report.add("v2v.note", CheckLevel.INFO, f"virt-v2v : {note}")
    if block_driver == "virtio-scsi" and not caps.block_driver_option:
        report.add("v2v.block_driver", CheckLevel.INFO,
                   "Cette version de virt-v2v ne sait préparer que virtio-blk : bus « virtio » retenu.")
    if result.disk_bus and result.disk_bus != requested_bus:
        # Passage entre deux bus VirtIO : simple choix de virt-v2v (pilotes présents).
        # Repli vers IDE : pilotes VirtIO absents → à signaler.
        fallback = result.disk_bus == DiskBus.IDE
        report.add("v2v.disk_bus", CheckLevel.WARNING if fallback else CheckLevel.INFO,
                   f"virt-v2v a configuré le bus disque « {result.disk_bus.value} »"
                   + (" (pilotes VirtIO indisponibles)" if fallback else "")
                   + f" au lieu de « {requested_bus.value} » : hw_disk_bus={result.disk_bus.value}.")
    if result.nic_model and result.nic_model != "virtio":
        report.add("v2v.nic", CheckLevel.WARNING,
                   f"Carte réseau configurée en « {result.nic_model} » (pilote NetKVM absent) : "
                   "le réseau risque de ne pas fonctionner avec hw_vif_model=virtio.")
    report.add("v2v.compare", CheckLevel.INFO,
               "Le disque a été volontairement adapté par virt-v2v : la vérification bit à bit "
               "porte sur l'image préparée → QCOW2 final.")
    if not caps.kvm:
        report.add("v2v.kvm", CheckLevel.INFO,
                   "virt-v2v exécuté sans /dev/kvm (émulation) : préparation plus lente.")
