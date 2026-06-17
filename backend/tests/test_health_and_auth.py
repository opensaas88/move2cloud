"""Tests du healthcheck enrichi et du garde d'authentification par jeton."""

from app.config import settings


def test_health_ok_shape(client):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] in ("ok", "degraded")
    assert "qemu_img" in body["checks"]
    assert "disk_space" in body["checks"]


def test_api_open_when_no_token(client):
    # Auth désactivée par défaut → /api accessible
    res = client.get("/api/settings/status")
    assert res.status_code == 200


def test_api_token_guard(client):
    settings.api_token = "secret"
    try:
        assert client.get("/api/settings/status").status_code == 401
        assert client.get(
            "/api/settings/status", headers={"X-API-Token": "secret"}
        ).status_code == 200
        assert client.get("/api/settings/status?token=secret").status_code == 200
        # /health reste ouvert même avec un jeton requis
        assert client.get("/health").status_code == 200
    finally:
        settings.api_token = ""
