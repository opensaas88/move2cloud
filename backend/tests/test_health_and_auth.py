"""Tests du healthcheck enrichi et du garde d'authentification par jeton."""

import pytest

from app.config import settings


def test_health_ok_shape(client):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] in ("ok", "degraded")
    assert "qemu_img" in body["checks"]
    assert "disk_space" in body["checks"]


def test_api_refused_when_no_auth_configured(client, monkeypatch):
    """SEC-07 : sans API_TOKEN ni OAuth, /api/* n'est plus ouvert par défaut."""
    monkeypatch.setattr(settings, "allow_unauthenticated_dev", False)
    res = client.get("/api/settings/status")
    assert res.status_code == 503
    detail = res.json()["detail"]
    # Le message dit quoi configurer.
    assert "API_TOKEN" in detail and "GITHUB_CLIENT_ID" in detail
    assert "ALLOW_UNAUTHENTICATED_DEV" in detail
    # /health reste ouvert (sonde de disponibilité).
    assert client.get("/health").status_code == 200


def test_api_open_only_with_explicit_dev_flag(client, monkeypatch):
    """Le mode ouvert n'existe que par ALLOW_UNAUTHENTICATED_DEV=1."""
    monkeypatch.setattr(settings, "allow_unauthenticated_dev", True)
    assert client.get("/api/settings/status").status_code == 200


@pytest.mark.parametrize("value", ["1", "true"])
def test_dev_flag_read_from_environment(monkeypatch, value):
    from app.config import Settings

    monkeypatch.setenv("ALLOW_UNAUTHENTICATED_DEV", value)
    assert Settings(_env_file=None).allow_unauthenticated_dev is True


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
