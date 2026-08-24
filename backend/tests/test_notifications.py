"""Tests du service de notification de fin de migration."""

import pytest

from app.models.schemas import TaskInfo, TaskStatus
from app.services import notification_service as ns


@pytest.fixture(autouse=True)
def _reset_runtime():
    ns.reset_runtime_config()
    yield
    ns.reset_runtime_config()


def _task(status=TaskStatus.COMPLETED, **kw):
    return TaskInfo(
        task_id="abc123", status=status, image_name="srv01",
        s3_key="vmdk-uploads/srv01.vmdk", glance_image_id="img-1",
        profile="acme", region="gra", **kw,
    )


# ── Détection du type de webhook ──
@pytest.mark.parametrize("url,kind", [
    ("https://hooks.slack.com/services/T/B/X", "slack"),
    ("https://acme.webhook.office.com/webhookb2/abc", "teams"),
    ("https://example.com/hook", "generic"),
    ("", None),
])
def test_detect_webhook_kind(url, kind):
    assert ns.detect_webhook_kind(url) == kind


# ── Filtre notify_on ──
@pytest.mark.parametrize("status,notify_on,expected", [
    (TaskStatus.COMPLETED, "all", True),
    (TaskStatus.COMPLETED, "success", True),
    (TaskStatus.COMPLETED, "failure", False),
    (TaskStatus.FAILED, "failure", True),
    (TaskStatus.FAILED, "success", False),
    (TaskStatus.PENDING, "all", False),
])
def test_should_notify(status, notify_on, expected):
    assert ns._should_notify(status, notify_on) is expected


# ── Construction des charges utiles ──
def test_slack_payload_has_color_and_title():
    payload = ns.build_webhook_payload(_task(), "slack")
    assert "Migration réussie" in payload["text"]
    assert payload["attachments"][0]["color"] == "#16a34a"


def test_teams_payload_is_message_card():
    payload = ns.build_webhook_payload(_task(status=TaskStatus.FAILED, error="boom"), "teams")
    assert payload["@type"] == "MessageCard"
    assert payload["themeColor"] == "dc2626"


def test_generic_payload_exposes_fields():
    payload = ns.build_webhook_payload(_task(), "generic")
    assert payload["event"] == "migration_finished"
    assert payload["success"] is True
    assert payload["profile"] == "acme"


# ── Envoi webhook (mocké) ──
def test_notify_sends_webhook(monkeypatch):
    captured = {}

    class _Resp:
        status_code = 200

    def fake_post(url, json, timeout):
        captured["url"] = url
        captured["json"] = json
        return _Resp()

    monkeypatch.setattr(ns.requests, "post", fake_post)
    ns.set_runtime_config(webhook_url="https://hooks.slack.com/services/X", notify_on="all")

    result = ns.notify_task_finished(_task())
    assert result["webhook"] is True
    assert captured["url"].startswith("https://hooks.slack.com")


def test_notify_skipped_by_filter(monkeypatch):
    monkeypatch.setattr(ns.requests, "post", lambda **k: pytest.fail("ne doit pas appeler"))
    ns.set_runtime_config(webhook_url="https://example.com/h", notify_on="failure")
    result = ns.notify_task_finished(_task(status=TaskStatus.COMPLETED))
    assert result["skipped"] is True
    assert result["webhook"] is False


def test_notify_never_raises_on_network_error(monkeypatch):
    import requests as real_requests

    def boom(*a, **k):
        raise real_requests.RequestException("réseau coupé")

    monkeypatch.setattr(ns.requests, "post", boom)
    ns.set_runtime_config(webhook_url="https://example.com/h", notify_on="all")
    # Ne doit pas lever
    result = ns.notify_task_finished(_task())
    assert result["webhook"] is False


def test_status_reports_configured_webhook():
    ns.set_runtime_config(webhook_url="https://hooks.slack.com/services/X")
    status = ns.get_status()
    assert status["webhook_configured"] is True
    assert status["webhook_kind"] == "slack"


# ── Endpoints HTTP ──
def test_notifications_endpoints(client, monkeypatch):
    class _Resp:
        status_code = 200

    monkeypatch.setattr(ns.requests, "post", lambda url, json, timeout: _Resp())

    res = client.post("/api/settings/notifications", json={
        "webhook_url": "https://hooks.slack.com/services/X",
        "notify_on": "all",
        "email_to": [],
    })
    assert res.status_code == 200
    assert res.json()["webhook_configured"] is True

    res = client.get("/api/settings/notifications")
    assert res.json()["webhook_kind"] == "slack"

    res = client.post("/api/settings/notifications/test")
    assert res.status_code == 200
    assert res.json()["webhook"] is True


def test_notifications_test_without_config_returns_400(client):
    res = client.post("/api/settings/notifications/test")
    assert res.status_code == 400


def test_invalid_notify_on_rejected(client):
    res = client.post("/api/settings/notifications", json={
        "webhook_url": "", "notify_on": "bogus", "email_to": [],
    })
    assert res.status_code == 422


def test_non_http_webhook_rejected_by_schema(client):
    res = client.post("/api/settings/notifications", json={
        "webhook_url": "file:///etc/passwd", "notify_on": "all", "email_to": [],
    })
    assert res.status_code == 422


def test_send_webhook_refuses_non_http_scheme(monkeypatch):
    # Défense en profondeur : une URL non http(s) (ex. via env) n'est pas appelée
    monkeypatch.setattr(ns.requests, "post", lambda **k: pytest.fail("ne doit pas appeler"))
    ns.set_runtime_config(webhook_url="ftp://example.com/x", notify_on="all")
    result = ns.notify_task_finished(_task())
    assert result["webhook"] is False
