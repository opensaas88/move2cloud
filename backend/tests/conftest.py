"""Fixtures partagées pour la suite de tests."""

import pytest
from fastapi.testclient import TestClient

from app.config import config_store
from app.main import app
from app.models.schemas import OVHCredentials, S3Credentials


@pytest.fixture
def client():
    """Client de test FastAPI."""
    return TestClient(app)


@pytest.fixture
def dummy_s3():
    """Configure des credentials S3 factices puis nettoie."""
    config_store.s3 = S3Credentials(
        access_key="AK",
        secret_key="SK",
        region="gra",
        bucket_name="test-bucket",
        endpoint_url="https://s3.gra.io.cloud.ovh.net",
    )
    yield config_store.s3
    config_store.reset()


@pytest.fixture
def dummy_full_config():
    """Configure S3 + OVH factices puis nettoie."""
    config_store.s3 = S3Credentials(
        access_key="AK", secret_key="SK", region="gra",
        bucket_name="test-bucket",
        endpoint_url="https://s3.gra.io.cloud.ovh.net",
    )
    config_store.ovh = OVHCredentials(
        project_id="proj", username="user", password="pass",
    )
    yield
    config_store.reset()


@pytest.fixture(autouse=True)
def allow_unauthenticated_dev(monkeypatch):
    """
    La suite exerce les routes sans authentification, comme un poste de dev :
    depuis SEC-07 ce mode n'existe que sur drapeau explicite. Les tests du
    refus (`test_health_and_auth.py`, `test_auth_startup.py`) le retirent.
    """
    from app.config import settings

    monkeypatch.setattr(settings, "allow_unauthenticated_dev", True)


@pytest.fixture(autouse=True)
def reset_config_store():
    """Garantit un store propre avant chaque test."""
    config_store.reset()
    yield
    config_store.reset()
