"""
Service de rapport de migration — génère un document HTML autonome et
imprimable (→ PDF via le navigateur) à remettre au client.

Pensé pour un usage MSP / souveraineté : rappelle la résidence des données
(région OVHcloud en France/UE) et trace les éléments clés de la migration.
"""

from datetime import datetime
from html import escape

from app.models.schemas import TaskInfo

# Localisation des régions OVHcloud, par code complet ou par ses 3 premières lettres (GRA11)
_REGION_LOCATIONS = {
    "gra": ("Gravelines", "France"),
    "sbg": ("Strasbourg", "France"),
    "rbx": ("Roubaix", "France"),
    "eu-west-par": ("Paris", "France"),
    "eu-south-mil": ("Milan", "Italie"),
    "lim": ("Limburg", "Allemagne"),
    "waw": ("Varsovie", "Pologne"),
    "uk":  ("Londres", "Royaume-Uni"),
    "de":  ("Francfort", "Allemagne"),
}


def _region_location(region: str | None) -> tuple[str, str]:
    """Retourne (ville, pays) pour une région OVH, défaut France."""
    if not region:
        return ("—", "France")
    key = region.strip().lower()
    return _REGION_LOCATIONS.get(key) or _REGION_LOCATIONS.get(key[:3], ("—", "Union européenne"))


def _fmt_size(num_bytes: int | None) -> str:
    if not num_bytes:
        return "—"
    value = float(num_bytes)
    for unit in ("o", "Ko", "Mo", "Go", "To"):
        if value < 1024 or unit == "To":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} To"


def _fmt_duration(start_iso: str, end_iso: str) -> str:
    try:
        delta = datetime.fromisoformat(end_iso) - datetime.fromisoformat(start_iso)
        seconds = int(delta.total_seconds())
    except (ValueError, TypeError):
        return "—"
    if seconds < 0:
        return "—"
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h} h {m} min"
    if m:
        return f"{m} min {s} s"
    return f"{s} s"


def _row(label: str, value: str) -> str:
    return (
        f'<tr><th>{escape(label)}</th>'
        f'<td>{escape(str(value))}</td></tr>'
    )


# Libellés des plateformes d'origine (cf. image_catalog).
_PLATFORM_LABELS = {"vmware": "VMware vSphere / ESXi", "proxmox": "Proxmox VE", "kvm": "KVM / QEMU"}

# Libellés FR des niveaux de contrôle de compatibilité (ordre d'affichage).
_CHECK_LEVEL_LABELS = {"error": "⛔ Bloquant", "warning": "⚠️ Attention", "info": "ℹ️ Info", "ok": "✅ OK"}


def _archive_section(task: TaskInfo) -> str:
    """Section HTML décrivant l'archive OVA / vzdump source (vide sinon)."""
    archive = task.compatibility.archive if task.compatibility else None
    if archive is None:
        return ""
    label = "OVA (VMware)" if archive.format.value == "ova" else "Sauvegarde vzdump (Proxmox VE)"
    rows = [
        _row("Type d'archive", label),
        _row("VM d'origine", archive.vm_name or "—"),
        _row("OS déclaré", archive.guest_os or "—"),
        _row("Firmware déclaré", archive.firmware.value.upper() if archive.firmware else "—"),
        _row("vCPU / RAM", f"{archive.cpus or '—'} vCPU / {archive.memory_mb or '—'} Mo"),
        _row("Disque migré", f"{archive.boot_disk or '—'} ({_fmt_size(archive.boot_disk_size_bytes)})"),
        _row("Contrôleur d'origine", archive.controller or "—"),
    ]
    if archive.other_disks:
        rows.append(_row("Disques non migrés", ", ".join(archive.other_disks)))
    return f"""<h2 class="sec">📦 Archive source</h2>
  <table>{"".join(rows)}</table>"""


def _compatibility_section(task: TaskInfo) -> str:
    """
    Section HTML des contrôles de compatibilité (vide si non disponibles).

    Toutes les valeurs dynamiques sont échappées (`escape`) : les messages
    peuvent contenir des noms issus du fichier source.
    """
    report = task.compatibility
    if report is None or not report.checks:
        return ""
    order = list(_CHECK_LEVEL_LABELS)
    checks = sorted(report.checks, key=lambda c: order.index(c.level.value))
    rows = "".join(
        f'<tr><th>{escape(_CHECK_LEVEL_LABELS[c.level.value])}</th>'
        f'<td class="txt">{escape(c.message)}</td></tr>'
        for c in checks
    )
    facts = " · ".join(escape(str(v)) for v in (
        report.source_format.value.upper() if report.source_format else None,
        report.vmdk_create_type, report.partition_table and report.partition_table.upper(),
        task.firmware and task.firmware.upper(),
    ) if v)
    return f"""<h2 class="sec">🧪 Contrôles de compatibilité</h2>
  <p class="sub2">Vérifications du format source, de la conversion et du démarrage sur OVHcloud ({facts}).</p>
  <table>{rows}</table>"""


def render_html(task: TaskInfo) -> str:
    """
    Construit le rapport de migration au format HTML autonome.

    Args:
        task: tâche de migration (terminée ou non).

    Returns:
        Document HTML complet (styles inline), imprimable en PDF.
    """
    city, country = _region_location(task.region)
    region_label = f"OVHcloud {task.region.upper()} — {city} ({country})" if task.region else f"OVHcloud ({country})"
    duration = _fmt_duration(task.created_at, task.updated_at)
    status_fr = {
        "completed": "Terminée ✓", "failed": "Échec", "pending": "En attente",
        "downloading": "Téléchargement", "converting": "Conversion",
        "uploading_glance": "Import Glance",
    }.get(task.status.value, task.status.value)

    flavor_bits = []
    if task.min_disk_gb:
        flavor_bits.append(f"{task.min_disk_gb} Go disque")
    if task.min_ram_mb:
        flavor_bits.append(f"{task.min_ram_mb} Mo RAM")
    flavor_str = " · ".join(flavor_bits) if flavor_bits else "—"

    rows_list = [
        _row("Identifiant de tâche", task.task_id),
        _row("Statut", status_fr),
    ]
    # Profil client (multi-tenant MSP) — masqué pour le profil par défaut
    if task.profile and task.profile != "default":
        rows_list.append(_row("Client / profil", task.profile))
    rows_list += [
        _row("Fichier source (Object Storage)",
             f"{task.bucket}/{task.s3_key}" if task.bucket and task.s3_key else task.s3_key or "—"),
        _row("Plateforme d'origine", _PLATFORM_LABELS.get(task.source_platform or "", "—")),
        _row(f"Taille source ({(task.source_format or 'vmdk').upper()})", _fmt_size(task.source_size_bytes)),
        _row("Image cible (Glance)", task.image_name or "—"),
        _row("ID image Glance", task.glance_image_id or "—"),
        _row("Taille convertie (QCOW2)", _fmt_size(task.qcow2_size_bytes)),
        _row("Dimensionnement", flavor_str),
        _row("Bus disque / OS", f"{task.disk_bus or '—'} / {task.os_type or '—'}"),
        _row("Firmware de démarrage", (task.firmware or "—").upper()),
        _row("Préparation de l'invité", "virt-v2v (pilotes VirtIO injectés)"
             if task.guest_preparation == "virt-v2v" else "aucune"),
        _row("Région d'hébergement", region_label),
        _row("Créée le", task.created_at),
        _row("Terminée le", task.updated_at),
        _row("Durée totale", duration),
    ]
    rows = "".join(rows_list)
    if task.error:
        rows += _row("Erreur", task.error)

    # Empreintes d'intégrité (preuve de non-altération) — section dédiée si dispo.
    integrity_rows = ""
    if task.source_sha256:
        integrity_rows += _row(
            f"SHA-256 source ({(task.source_format or 'vmdk').upper()})", task.source_sha256
        )
    if task.qcow2_sha256:
        integrity_rows += _row("SHA-256 image (QCOW2)", task.qcow2_sha256)

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<title>Rapport de migration — {escape(task.image_name or task.task_id)}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
         color: #1f2937; max-width: 820px; margin: 40px auto; padding: 0 24px; }}
  h1 {{ font-size: 22px; margin: 0 0 4px; }}
  h2.sec {{ font-size: 15px; margin: 28px 0 4px; color: #111827; }}
  .sub {{ color: #6b7280; font-size: 13px; margin-bottom: 24px; }}
  .sub2 {{ color: #6b7280; font-size: 12px; margin: 0 0 10px; }}
  .sov {{ background: #ecfdf5; border: 1px solid #a7f3d0; color: #065f46;
          border-radius: 10px; padding: 12px 16px; font-size: 13px; margin-bottom: 24px; }}
  .sov strong {{ display: block; margin-bottom: 2px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
  th, td {{ text-align: left; padding: 9px 12px; border-bottom: 1px solid #f0f0f0; vertical-align: top; }}
  th {{ width: 38%; color: #374151; font-weight: 600; }}
  td {{ color: #111827; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; word-break: break-all; }}
  td.txt {{ font-family: inherit; word-break: normal; }}
  footer {{ margin-top: 28px; color: #9ca3af; font-size: 11px; }}
  @media print {{ body {{ margin: 0; }} .noprint {{ display: none; }} }}
</style>
</head>
<body>
  <h1>Rapport de migration</h1>
  <p class="sub">{escape((task.source_format or 'vmdk').upper())} → OVHcloud Public Cloud (Glance) · généré le {escape(task.updated_at)}</p>

  <div class="sov">
    <strong>🔒 Souveraineté des données</strong>
    Données hébergées sur l'infrastructure <b>{escape(region_label)}</b>.
    Transfert direct navigateur → Object Storage OVHcloud, sans transit par un cloud tiers. Conforme RGPD (données dans l'UE).
  </div>

  <table>{rows}</table>

  {f'''<h2 class="sec">🔐 Intégrité des données</h2>
  <p class="sub2">Empreintes cryptographiques SHA-256 calculées lors de la migration —
  permettent de prouver que les fichiers n'ont pas été altérés pendant le transfert et la conversion.</p>
  <table>{integrity_rows}</table>''' if integrity_rows else ''}

  {_archive_section(task)}

  {_compatibility_section(task)}

  <footer>
    Document généré automatiquement par Cloud Migration Tool. Les éléments ci-dessus
    constituent une trace de la migration à des fins d'audit et de suivi.
  </footer>
</body>
</html>"""
