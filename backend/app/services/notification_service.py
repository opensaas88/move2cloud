"""
Service de notification de fin de migration.

Lorsqu'une tâche atteint un état terminal (COMPLETED / FAILED), une notification
best-effort est envoyée sur les canaux configurés, cumulables :

  - **Webhook HTTP** : Slack, Microsoft Teams ou JSON générique. Le format de la
    charge utile est détecté automatiquement depuis l'URL.
  - **E-mail** via SMTP (TLS optionnel).

La configuration provient des variables d'environnement (cf. `Settings`) mais
peut être surchargée à chaud via l'API (`/api/settings/notifications`).

Garantie : `notify_task_finished()` ne lève jamais d'exception vers l'appelant —
un échec de notification ne doit pas faire échouer une migration réussie. Les
appels réseau étant bloquants (requests / smtplib), exécutez cette fonction dans
un thread (`run_in_executor`) pour ne pas bloquer la boucle asyncio.

Exemple
-------
>>> from app.services import notification_service
>>> notification_service.set_runtime_config(
...     webhook_url="https://hooks.slack.com/services/XXX",
...     notify_on="all",
... )
>>> notification_service.notify_task_finished(task)  # best-effort, ne lève pas
"""

import logging
import smtplib
from email.message import EmailMessage
from typing import Optional

import requests

from app.config import settings
from app.models.schemas import TaskInfo, TaskStatus
from app.services import ssrf_guard

logger = logging.getLogger(__name__)

# Surcharge runtime (API) prioritaire sur les variables d'environnement.
# Clés : "webhook_url", "notify_on", "email_to". Valeur None = non surchargé.
_runtime_config: dict = {}


# ──────────────────────────────────────────────
#  Configuration effective
# ──────────────────────────────────────────────
def set_runtime_config(
    webhook_url: Optional[str] = None,
    notify_on: Optional[str] = None,
    email_to: Optional[list[str]] = None,
) -> None:
    """Surcharge à chaud la configuration des notifications (via l'API)."""
    if webhook_url is not None:
        _runtime_config["webhook_url"] = webhook_url.strip()
    if notify_on is not None:
        _runtime_config["notify_on"] = notify_on
    if email_to is not None:
        _runtime_config["email_to"] = [e.strip() for e in email_to if e.strip()]


def reset_runtime_config() -> None:
    """Réinitialise la surcharge runtime (revient à l'environnement)."""
    _runtime_config.clear()


def _webhook_url() -> str:
    return _runtime_config.get("webhook_url", settings.notify_webhook_url) or ""


def _notify_on() -> str:
    return _runtime_config.get("notify_on", settings.notify_on) or "all"


def _email_recipients() -> list[str]:
    return _runtime_config.get("email_to", settings.notify_email_to) or []


def detect_webhook_kind(url: str) -> Optional[str]:
    """Devine le format du webhook à partir de l'URL (slack / teams / generic)."""
    if not url:
        return None
    lowered = url.lower()
    if "hooks.slack.com" in lowered or "slack.com/services" in lowered:
        return "slack"
    if "webhook.office.com" in lowered or "office365.com" in lowered or ".logic.azure.com" in lowered:
        return "teams"
    return "generic"


def get_status() -> dict:
    """Retourne l'état effectif des notifications (sans secrets SMTP)."""
    url = _webhook_url()
    return {
        "webhook_configured": bool(url),
        "webhook_kind": detect_webhook_kind(url),
        "email_configured": bool(settings.smtp_host and _email_recipients()),
        "email_recipients": len(_email_recipients()),
        "notify_on": _notify_on(),
    }


# ──────────────────────────────────────────────
#  Construction du message
# ──────────────────────────────────────────────
def _should_notify(status: TaskStatus, notify_on: str) -> bool:
    """Détermine si l'état terminal doit déclencher une notification."""
    if status == TaskStatus.COMPLETED:
        return notify_on in ("all", "success")
    if status == TaskStatus.FAILED:
        return notify_on in ("all", "failure")
    return False


def _summary(task: TaskInfo) -> dict:
    """Construit un résumé (titre, lignes, succès) à partir d'une tâche."""
    success = task.status == TaskStatus.COMPLETED
    icon = "✅" if success else "❌"
    title = (
        f"{icon} Migration {'réussie' if success else 'échouée'} — "
        f"{task.image_name or task.task_id}"
    )
    lines = [
        ("Tâche", task.task_id),
        ("Image", task.image_name or "—"),
        ("Source", task.s3_key or "—"),
    ]
    if task.profile:
        lines.append(("Client / profil", task.profile))
    if task.region:
        lines.append(("Région", task.region))
    if success and task.glance_image_id:
        lines.append(("Image Glance", task.glance_image_id))
    if not success and task.error:
        lines.append(("Erreur", task.error))
    return {"success": success, "title": title, "lines": lines}


def _format_slack(summary: dict) -> dict:
    """Charge utile Slack (Incoming Webhook)."""
    fields = "\n".join(f"*{label}*: {value}" for label, value in summary["lines"])
    return {
        "text": summary["title"],
        "attachments": [{
            "color": "#16a34a" if summary["success"] else "#dc2626",
            "text": fields,
        }],
    }


def _format_teams(summary: dict) -> dict:
    """Charge utile Microsoft Teams (MessageCard)."""
    facts = [{"name": label, "value": str(value)} for label, value in summary["lines"]]
    return {
        "@type": "MessageCard",
        "@context": "http://schema.org/extensions",
        "themeColor": "16a34a" if summary["success"] else "dc2626",
        "summary": summary["title"],
        "sections": [{"activityTitle": summary["title"], "facts": facts}],
    }


def _format_generic(task: TaskInfo, summary: dict) -> dict:
    """Charge utile JSON générique (webhook maison / automation)."""
    return {
        "event": "migration_finished",
        "success": summary["success"],
        "title": summary["title"],
        "task_id": task.task_id,
        "status": task.status.value,
        "image_name": task.image_name,
        "s3_key": task.s3_key,
        "profile": task.profile,
        "region": task.region,
        "glance_image_id": task.glance_image_id,
        "error": task.error,
    }


def build_webhook_payload(task: TaskInfo, kind: str) -> dict:
    """Construit la charge utile du webhook selon son format détecté."""
    summary = _summary(task)
    if kind == "slack":
        return _format_slack(summary)
    if kind == "teams":
        return _format_teams(summary)
    return _format_generic(task, summary)


# ──────────────────────────────────────────────
#  Envoi (best-effort)
# ──────────────────────────────────────────────
def _send_webhook(task: TaskInfo) -> bool:
    """Envoie la notification webhook. Retourne True si HTTP 2xx."""
    url = _webhook_url()
    if not url:
        return False
    # Garde-fou anti-SSRF : n'émettre que vers des URLs http(s).
    if not url.startswith(("http://", "https://")):
        logger.warning("URL de webhook ignorée (schéma non http/https)")
        return False
    kind = detect_webhook_kind(url)
    payload = build_webhook_payload(task, kind)
    try:
        resp = _post_webhook(url=url, json=payload, timeout=settings.notify_timeout_seconds)
        if 200 <= resp.status_code < 300:
            logger.info(f"Notification webhook ({kind}) envoyée pour la tâche {task.task_id}")
            return True
        logger.warning(
            f"Notification webhook ({kind}) refusée (HTTP {resp.status_code}) "
            f"pour la tâche {task.task_id}"
        )
        return False
    except ssrf_guard.DestinationInterdite as exc:
        logger.warning(f"Notification webhook non envoyée : {exc}")
        return False
    except requests.RequestException as exc:
        logger.warning(f"Échec d'envoi de la notification webhook : {exc}")
        return False


def _post_webhook(url: str, json: dict, timeout: float):
    """POST JSON par la session gardée (SEC-20).

    La session résout le nom, refuse toute adresse interne et se connecte à
    l'adresse vérifiée. Aucune redirection n'est suivie : un 3xx compte comme
    un échec, et l'opérateur doit donner l'URL finale.

    Raises:
        ssrf_guard.DestinationInterdite: destination interne non autorisée.
        requests.RequestException: erreur réseau.
    """
    with ssrf_guard.session_gardee() as session:
        return session.post(url, json=json, timeout=timeout, allow_redirects=False)


def _build_email(task: TaskInfo, recipients: list[str]) -> EmailMessage:
    """Construit l'e-mail de notification (texte brut)."""
    summary = _summary(task)
    body = "\n".join(f"{label} : {value}" for label, value in summary["lines"])
    msg = EmailMessage()
    msg["Subject"] = summary["title"]
    msg["From"] = settings.smtp_from or settings.smtp_user
    msg["To"] = ", ".join(recipients)
    msg.set_content(
        f"{summary['title']}\n\n{body}\n\n"
        "— Cloud Migration Tool (VMware → OVHcloud)"
    )
    return msg


def _send_email(task: TaskInfo) -> bool:
    """Envoie la notification par e-mail (SMTP). Retourne True si envoyé."""
    recipients = _email_recipients()
    if not (settings.smtp_host and recipients):
        return False
    msg = _build_email(task, recipients)
    try:
        with smtplib.SMTP(
            settings.smtp_host, settings.smtp_port,
            timeout=settings.notify_timeout_seconds,
        ) as server:
            if settings.smtp_use_tls:
                server.starttls()
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
        logger.info(f"Notification e-mail envoyée pour la tâche {task.task_id}")
        return True
    except (smtplib.SMTPException, OSError) as exc:
        logger.warning(f"Échec d'envoi de la notification e-mail : {exc}")
        return False


def notify_task_finished(task: TaskInfo) -> dict:
    """
    Notifie la fin d'une migration sur tous les canaux configurés (best-effort).

    Ne lève jamais : retourne un dict `{"webhook": bool, "email": bool,
    "skipped": bool}` indiquant ce qui a été tenté/envoyé.

    Args:
        task: La tâche terminée (COMPLETED ou FAILED).
    """
    result = {"webhook": False, "email": False, "skipped": False}
    try:
        if not _should_notify(task.status, _notify_on()):
            result["skipped"] = True
            return result
        result["webhook"] = _send_webhook(task)
        result["email"] = _send_email(task)
    except Exception:  # noqa: BLE001 — la notification ne doit jamais propager
        logger.exception("Erreur inattendue dans la notification de fin de migration")
    return result
