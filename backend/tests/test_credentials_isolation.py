"""Tests du cloisonnement des credentials (snapshot par tâche, cache par signature)."""

import pytest

import app.services.glance_service as glance_service
import app.services.s3_service as s3_service
from app.config import config_store
from app.models.schemas import OVHCredentials, S3Credentials


def _s3(bucket="b", key="AK"):
    return S3Credentials(access_key=key, secret_key="SK", region="gra", bucket_name=bucket)


def test_resolve_prefers_explicit_creds_over_active_profile():
    config_store.s3 = _s3("active-bucket")
    explicit = _s3("client-bucket", key="OTHER")
    assert s3_service._resolve_s3_creds(explicit).bucket_name == "client-bucket"
    # Sans creds explicites → profil actif
    assert s3_service._resolve_s3_creds(None).bucket_name == "active-bucket"


def test_resolve_raises_without_any_creds():
    # Aucun profil configuré et pas de creds explicites
    with pytest.raises(ValueError):
        s3_service._resolve_s3_creds(None)


def test_s3_client_works_with_snapshot_even_without_active_profile():
    # config_store vide (aucun profil configuré) mais snapshot fourni
    assert config_store.s3 is None
    client = s3_service._get_s3_client(_s3("snap-bucket"))
    assert client is not None


def test_s3_client_cache_keyed_by_signature():
    creds_a = _s3("bucket-a", key="AAA")
    creds_b = _s3("bucket-b", key="BBB")
    client_a1 = s3_service._get_s3_client(creds_a)
    client_a2 = s3_service._get_s3_client(creds_a)
    client_b = s3_service._get_s3_client(creds_b)
    # Même signature → même client mémoïsé ; signature différente → autre client
    assert client_a1 is client_a2
    assert client_a1 is not client_b


def test_check_object_exists_uses_snapshot_bucket(monkeypatch):
    captured = {}

    class _Fake:
        def head_object(self, Bucket, Key):
            captured["bucket"] = Bucket
            return {"ContentLength": 1}

    monkeypatch.setattr(s3_service, "_get_s3_client", lambda creds=None: _Fake())
    s3_service.check_object_exists("k.vmdk", creds=_s3("explicit-bucket"))
    assert captured["bucket"] == "explicit-bucket"


def test_openstack_connection_uses_snapshot(monkeypatch):
    captured = {}

    def fake_connect(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(glance_service.openstack, "connect", fake_connect)
    creds = OVHCredentials(project_id="proj-x", username="u", password="p", region="SBG5")
    conn = glance_service._get_openstack_connection(creds)
    assert conn is not None
    assert captured["project_id"] == "proj-x"
    assert captured["region_name"] == "SBG5"
