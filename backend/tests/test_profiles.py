"""Tests des profils clients (multi-tenant MSP) et du cloisonnement des credentials."""

import pytest

from app.config import DEFAULT_PROFILE, config_store
from app.models.schemas import OVHCredentials, S3Credentials


def _s3(bucket="b"):
    return S3Credentials(access_key="AK", secret_key="SK", region="gra", bucket_name=bucket)


def _ovh():
    return OVHCredentials(project_id="p", username="u", password="x")


def test_default_profile_present_and_active():
    assert config_store.active_profile == DEFAULT_PROFILE
    names = {p["name"] for p in config_store.list_profiles()}
    assert DEFAULT_PROFILE in names


def test_credentials_are_isolated_per_profile():
    config_store.s3 = _s3("bucket-client-a")
    config_store.create_profile("client-b")
    # Le nouveau profil est vide et actif
    assert config_store.active_profile == "client-b"
    assert config_store.s3 is None
    config_store.s3 = _s3("bucket-client-b")

    # Revenir au profil par défaut : ses credentials sont intacts
    config_store.select_profile(DEFAULT_PROFILE)
    assert config_store.s3.bucket_name == "bucket-client-a"
    config_store.select_profile("client-b")
    assert config_store.s3.bucket_name == "bucket-client-b"


def test_is_configured_reflects_active_profile():
    config_store.s3 = _s3()
    config_store.ovh = _ovh()
    assert config_store.is_configured is True
    config_store.create_profile("vierge")
    assert config_store.is_configured is False


def test_delete_profile_falls_back_to_default():
    config_store.create_profile("temp")
    assert config_store.active_profile == "temp"
    config_store.delete_profile("temp")
    assert config_store.active_profile == DEFAULT_PROFILE


def test_cannot_delete_default_profile():
    with pytest.raises(ValueError):
        config_store.delete_profile(DEFAULT_PROFILE)


def test_select_unknown_profile_raises():
    with pytest.raises(KeyError):
        config_store.select_profile("inconnu")


def test_invalid_profile_name_rejected():
    with pytest.raises(ValueError):
        config_store.create_profile("nom/invalide")
    with pytest.raises(ValueError):
        config_store.create_profile("   ")


def test_list_profiles_active_first():
    config_store.create_profile("zeta")
    config_store.create_profile("alpha")
    names = [p["name"] for p in config_store.list_profiles()]
    assert names[0] == "alpha"  # actif en tête


# ── Endpoints HTTP ──
def test_profiles_endpoints(client):
    res = client.get("/api/settings/profiles")
    assert res.status_code == 200
    assert any(p["name"] == DEFAULT_PROFILE for p in res.json())

    res = client.post("/api/settings/profiles", json={"name": "acme"})
    assert res.status_code == 200
    assert res.json()["active_profile"] == "acme"

    res = client.get("/api/settings/status")
    assert res.json()["active_profile"] == "acme"

    res = client.post("/api/settings/profiles/select", json={"name": DEFAULT_PROFILE})
    assert res.status_code == 200

    res = client.delete("/api/settings/profiles/acme")
    assert res.status_code == 200

    res = client.post("/api/settings/profiles/select", json={"name": "acme"})
    assert res.status_code == 404


def test_create_profile_invalid_name_returns_400(client):
    res = client.post("/api/settings/profiles", json={"name": "bad/name"})
    assert res.status_code == 400


# ── Déconnexion (effacement des identifiants du profil actif) ──
def test_clear_active_only_affects_active_profile():
    # Profil "default" configuré
    config_store.s3 = _s3("bucket-default")
    config_store.ovh = _ovh()
    # Profil "client-a" configuré
    config_store.create_profile("client-a")
    config_store.s3 = _s3("bucket-a")
    config_store.ovh = _ovh()

    # Déconnexion sur client-a (actif)
    config_store.clear_active()
    assert config_store.s3 is None
    assert config_store.ovh is None
    assert config_store.is_configured is False

    # Le profil default garde ses identifiants
    config_store.select_profile(DEFAULT_PROFILE)
    assert config_store.s3.bucket_name == "bucket-default"
    assert config_store.is_configured is True


def test_clear_active_is_idempotent():
    config_store.clear_active()  # déjà vide
    config_store.clear_active()
    assert config_store.is_configured is False


def test_disconnect_endpoint(client):
    config_store.s3 = _s3("b")
    config_store.ovh = _ovh()
    assert client.get("/api/settings/status").json()["s3_configured"] is True

    res = client.post("/api/settings/disconnect")
    assert res.status_code == 200
    assert res.json()["active_profile"] == DEFAULT_PROFILE

    status = client.get("/api/settings/status").json()
    assert status["s3_configured"] is False
    assert status["ovh_configured"] is False

