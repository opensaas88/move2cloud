"""SEC-07 : contrôle de la configuration d'authentification au démarrage."""

import logging

import pytest
from fastapi.testclient import TestClient

from app.auth_policy import AuthConfigurationError, check_auth_configuration
from app.config import Settings
from app.main import app


def _settings(**overrides):
    base = {
        "api_token": "",
        "github_client_id": "",
        "github_client_secret": "",
        "github_allowed_logins": [],
        "allow_unauthenticated_dev": False,
        "session_secret": "s" * 48,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


def test_refuses_without_any_auth():
    with pytest.raises(AuthConfigurationError) as exc:
        check_auth_configuration(_settings())
    message = str(exc.value)
    assert "API_TOKEN" in message
    assert "GITHUB_CLIENT_ID" in message
    assert "ALLOW_UNAUTHENTICATED_DEV=1" in message


def test_api_token_alone_is_enough():
    assert check_auth_configuration(_settings(api_token="t")) == []


def test_oauth_requires_allowlist():
    with pytest.raises(AuthConfigurationError) as exc:
        check_auth_configuration(
            _settings(github_client_id="cid", github_client_secret="cs")
        )
    assert "GITHUB_ALLOWED_LOGINS" in str(exc.value)


def test_oauth_with_allowlist_is_accepted():
    assert check_auth_configuration(
        _settings(
            github_client_id="cid", github_client_secret="cs",
            github_allowed_logins=["alice"],
        )
    ) == []


def test_oauth_without_allowlist_refused_even_with_token():
    """Le jeton ne doit pas masquer une OAuth ouverte à tout compte GitHub."""
    with pytest.raises(AuthConfigurationError):
        check_auth_configuration(
            _settings(api_token="t", github_client_id="cid", github_client_secret="cs")
        )


def test_dev_flag_allows_start_with_warning():
    warnings = check_auth_configuration(_settings(allow_unauthenticated_dev=True))
    assert warnings and "ALLOW_UNAUTHENTICATED_DEV" in warnings[0]


def test_lifespan_refuses_to_start(monkeypatch):
    """Le démarrage réel (lifespan) échoue si aucune auth n'est configurée."""
    from app.config import settings

    monkeypatch.setattr(settings, "allow_unauthenticated_dev", False)
    monkeypatch.setattr(settings, "api_token", "")
    with pytest.raises(AuthConfigurationError):
        with TestClient(app):
            pass


def test_lifespan_warns_in_dev_mode(monkeypatch, caplog):
    from app.config import settings

    monkeypatch.setattr(settings, "allow_unauthenticated_dev", True)
    with caplog.at_level(logging.WARNING):
        with TestClient(app):
            pass
    assert any("ALLOW_UNAUTHENTICATED_DEV" in r.getMessage() for r in caplog.records)


DEFAULT_SECRET = Settings.model_fields["session_secret"].default


@pytest.mark.parametrize("secret", [DEFAULT_SECRET, "trop-court", ""])
def test_oauth_refuses_weak_session_secret(secret):
    """Valeur d'exemple publique ou trop courte : cookies de session forgeables."""
    with pytest.raises(AuthConfigurationError) as exc:
        check_auth_configuration(
            _settings(
                github_client_id="cid", github_client_secret="cs",
                github_allowed_logins=["alice"], session_secret=secret,
            )
        )
    assert "SESSION_SECRET" in str(exc.value)


def test_api_token_only_does_not_need_session_secret():
    """Sans GitHub ni comptes locaux, aucune session : la valeur par défaut est tolérée."""
    assert check_auth_configuration(_settings(api_token="t", session_secret=DEFAULT_SECRET)) == []
