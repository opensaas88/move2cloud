"""Tests de la configuration (pydantic-settings)."""

from app.config import Settings, settings


def test_defaults():
    s = Settings()
    assert s.multipart_chunk_size == 100 * 1024 * 1024
    assert s.presigned_url_expiry == 24 * 3600
    assert s.max_concurrent_conversions >= 1
    assert s.api_token == ""  # auth désactivée par défaut
    assert s.qemu_compress is True


def test_cors_origins_csv_override(monkeypatch):
    """Une liste CSV depuis l'environnement doit être parsée (NoDecode)."""
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example.com, https://b.example.com")
    s = Settings()
    assert s.cors_origins == ["https://a.example.com", "https://b.example.com"]


def test_cors_origins_default_is_list():
    assert isinstance(settings.cors_origins, list)
    assert all(o.startswith("http") for o in settings.cors_origins)


def test_qemu_flags_override(monkeypatch):
    monkeypatch.setenv("QEMU_COMPRESS", "false")
    monkeypatch.setenv("QEMU_COROUTINES", "4")
    s = Settings()
    assert s.qemu_compress is False
    assert s.qemu_coroutines == 4
