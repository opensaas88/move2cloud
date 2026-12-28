"""Connexion locale (identifiant / mot de passe) : empreintes, route, garde, limite."""

import base64
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest
from itsdangerous import TimestampSigner

import app.local_accounts as local_accounts
from app.auth_policy import auth_configured, check_auth_configuration
from app.config import Settings, settings
from app.passwords import hash_password, parse_hash, verify_password

# Paramètres scrypt allégés pour la vitesse des tests ; le format les porte.
FAST = {"n": 2 ** 10, "r": 8, "p": 1}
PASSWORD = "correct-horse-battery"
BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def users_file(tmp_path, monkeypatch):
    """Fichier de comptes avec `operateur1`, branché sur LOCAL_USERS_FILE."""
    path = tmp_path / "users.json"
    path.write_text(json.dumps([
        {"username": "operateur1", "passwordHash": hash_password(PASSWORD, **FAST)},
    ]))
    monkeypatch.setattr(settings, "local_users_file", str(path))
    # Le garde exige une méthode d'auth : on retire le mode ouvert de conftest.
    monkeypatch.setattr(settings, "allow_unauthenticated_dev", False)
    local_accounts.reset_cache()
    local_accounts.limiter.reset()
    yield path
    local_accounts.reset_cache()
    local_accounts.limiter.reset()


def _login(client, username="operateur1", password=PASSWORD):
    return client.post("/api/auth/login", json={"username": username, "password": password})


# ── Empreintes ───────────────────────────────

def test_hash_format_is_self_describing():
    encoded = hash_password(PASSWORD, **FAST)
    scheme, n, r, p, salt, key = encoded.split("$")
    assert (scheme, n, r, p) == ("scrypt", "1024", "8", "1")
    assert parse_hash(encoded)[0] == 1024


def test_verify_accepts_right_password_and_rejects_wrong_one():
    encoded = hash_password(PASSWORD, **FAST)
    assert verify_password(PASSWORD, encoded) is True
    assert verify_password(PASSWORD + "x", encoded) is False


def test_salt_is_random():
    assert hash_password(PASSWORD, **FAST) != hash_password(PASSWORD, **FAST)


def test_default_parameters_hash_and_verify():
    """Les paramètres par défaut (N=2^15) passent la limite mémoire d'OpenSSL."""
    encoded = hash_password(PASSWORD)
    assert encoded.startswith("scrypt$32768$8$1$")
    assert verify_password(PASSWORD, encoded)


@pytest.mark.parametrize("bad", [
    "", "bcrypt$x", "scrypt$1024$8$1$c2Vs", "scrypt$1000$8$1$c2Vsc2Vs$" + "A" * 44,
    "scrypt$1048577$8$1$c2Vsc2Vs$" + "A" * 44, "scrypt$1024$8$1$!!$" + "A" * 44,
])
def test_invalid_hash_never_verifies(bad):
    assert verify_password(PASSWORD, bad) is False


def test_hash_password_script(tmp_path):
    ok = subprocess.run(
        [sys.executable, "-m", "app.hash_password"], input=PASSWORD + "\n",
        capture_output=True, text=True, cwd=BACKEND_DIR,
    )
    assert ok.returncode == 0, ok.stderr
    encoded = ok.stdout.strip()
    assert verify_password(PASSWORD, encoded)
    assert PASSWORD not in ok.stdout + ok.stderr

    short = subprocess.run(
        [sys.executable, "-m", "app.hash_password"], input="court\n",
        capture_output=True, text=True, cwd=BACKEND_DIR,
    )
    assert short.returncode == 1
    assert short.stdout == ""
    assert "12 caractères" in short.stderr


# ── Fichier de comptes ───────────────────────

@pytest.mark.parametrize("content", [
    "{pas du json",
    json.dumps({"username": "a", "passwordHash": "x"}),
    json.dumps([{"username": "operateur1", "passwordHash": "scrypt$secret-qui-fuit"}]),
    json.dumps([{"passwordHash": "scrypt$1024$8$1$c2Vsc2Vs$" + "A" * 44}]),
])
def test_invalid_file_disables_local_login_without_leaking(tmp_path, monkeypatch, caplog, content):
    path = tmp_path / "users.json"
    path.write_text(content)
    monkeypatch.setattr(settings, "local_users_file", str(path))
    local_accounts.reset_cache()
    with caplog.at_level(logging.INFO):
        assert local_accounts.local_login_enabled(str(path)) is False
    logs = "\n".join(r.getMessage() for r in caplog.records)
    assert "Connexion locale désactivée" in logs
    for fragment in ("pas du json", "secret-qui-fuit", "operateur1", "c2Vsc2Vs"):
        assert fragment not in logs


def test_missing_file_disables_local_login(tmp_path, caplog):
    local_accounts.reset_cache()
    with caplog.at_level(logging.ERROR):
        assert local_accounts.local_login_enabled(str(tmp_path / "absent.json")) is False
    assert "introuvable" in caplog.text


def test_invalid_entry_is_skipped_valid_ones_kept(tmp_path):
    path = tmp_path / "users.json"
    path.write_text(json.dumps([
        {"username": "casse", "passwordHash": "md5$abc"},
        {"username": "bon", "passwordHash": hash_password(PASSWORD, **FAST)},
    ]))
    local_accounts.reset_cache()
    assert set(local_accounts.accounts(str(path))) == {"bon"}


def test_file_change_is_picked_up_and_removed_account_loses_access(client, users_file):
    assert _login(client).status_code == 200
    assert client.get("/api/settings/status").status_code == 200
    users_file.write_text(json.dumps([
        {"username": "autre", "passwordHash": hash_password(PASSWORD, **FAST)},
    ]))
    os.utime(users_file, ns=(1, 1))  # mtime différent même sur un FS grossier
    assert client.get("/api/settings/status").status_code == 401


# ── Route /api/auth/login ────────────────────

def test_login_success_sets_local_session(client, users_file):
    res = _login(client)
    assert res.status_code == 200
    me = client.get("/api/auth/me").json()
    assert me == {
        "login": "operateur1", "name": "operateur1", "avatar_url": None, "provider": "local",
    }


def test_login_wrong_password_and_unknown_user_same_401(client, users_file):
    wrong = _login(client, password="mauvais-mot-de-passe")
    unknown = _login(client, username="inconnu")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert client.get("/api/auth/me").status_code == 401


def test_unknown_user_still_computes_a_scrypt(client, users_file, monkeypatch):
    calls = []
    real = local_accounts.verify_password
    monkeypatch.setattr(local_accounts, "verify_password",
                        lambda pw, h: calls.append(h) or real(pw, h))
    assert _login(client, username="inconnu").status_code == 401
    assert len(calls) == 1 and calls[0].startswith("scrypt$")


def test_login_404_when_local_disabled(client, monkeypatch):
    monkeypatch.setattr(settings, "local_users_file", "")
    local_accounts.reset_cache()
    assert _login(client).status_code == 404


def test_login_clears_previous_session_keys(client, users_file):
    """Fixation : rien de la session d'avant la connexion ne survit."""
    settings.api_token = "jeton"
    try:
        # Une session anonyme qui porte déjà une clé (profil choisi avant login).
        client.post("/api/settings/profiles", json={"name": "client-a"},
                    headers={"X-API-Token": "jeton"})
        before = client.cookies.get("cmt_session")
        assert before
        assert _login(client).status_code == 200
        after = client.cookies.get("cmt_session")
        assert after and after != before
        # Le profil de la session précédente a été oublié.
        payload = TimestampSigner(settings.session_secret).unsign(after)
        data = json.loads(base64.b64decode(payload))
        assert set(data) == {"user"}
    finally:
        settings.api_token = ""


def test_rate_limit_per_username(client, users_file):
    for _ in range(5):
        assert _login(client, password="mauvais").status_code == 401
    blocked = _login(client)  # même le bon mot de passe est refusé
    assert blocked.status_code == 429
    assert blocked.json()["detail"].startswith("Trop de tentatives")
    assert "15 minutes" in blocked.json()["detail"]
    assert int(blocked.headers["Retry-After"]) > 0
    assert client.get("/api/auth/me").status_code == 401


def test_rate_limit_per_ip_across_usernames(client, users_file):
    for i in range(5):
        assert _login(client, username=f"inconnu{i}").status_code == 401
    assert _login(client).status_code == 429


def test_rate_limit_window_expires():
    now = [1000.0]
    lim = local_accounts.LoginRateLimiter(clock=lambda: now[0])
    for _ in range(5):
        lim.record_failure(["user:a"])
    assert lim.retry_after(["user:a"]) > 0
    now[0] += 15 * 60
    assert lim.retry_after(["user:a"]) == 0


def test_success_resets_username_counter(client, users_file):
    for _ in range(4):
        _login(client, password="mauvais")
    assert _login(client).status_code == 200
    client.post("/api/auth/logout")
    # Compteur d'identifiant remis à zéro ; celui de l'IP en est à 4.
    assert _login(client, password="mauvais").status_code == 401
    assert _login(client).status_code == 429


# ── Configuration et garde ───────────────────

def test_auth_config_reports_local(client, users_file):
    body = client.get("/api/auth/config").json()
    assert body["local_enabled"] is True
    assert body["github_enabled"] is False


def test_auth_config_local_disabled_by_default(client):
    assert client.get("/api/auth/config").json()["local_enabled"] is False


def test_protected_route_refused_without_session(client, users_file):
    assert client.get("/api/settings/status").status_code == 401


def test_protected_route_allowed_with_local_session(client, users_file):
    assert _login(client).status_code == 200
    assert client.get("/api/settings/status").status_code == 200
    client.post("/api/auth/logout")
    assert client.get("/api/settings/status").status_code == 401


def test_local_session_refused_when_local_login_disabled(client, users_file, monkeypatch):
    assert _login(client).status_code == 200
    monkeypatch.setattr(settings, "local_users_file", "")
    monkeypatch.setattr(settings, "api_token", "t")  # une auth reste configurée
    assert client.get("/api/settings/status").status_code == 401


def test_policy_counts_local_accounts(users_file):
    # SESSION_SECRET solide : la connexion locale passe par un cookie de session.
    cfg = Settings(_env_file=None, local_users_file=str(users_file), session_secret="s" * 48)
    assert auth_configured(cfg) is True
    assert check_auth_configuration(cfg) == []


def test_policy_without_any_method_still_refuses(tmp_path):
    from app.auth_policy import AuthConfigurationError

    local_accounts.reset_cache()
    cfg = Settings(_env_file=None, local_users_file=str(tmp_path / "absent.json"))
    with pytest.raises(AuthConfigurationError) as exc:
        check_auth_configuration(cfg)
    assert "LOCAL_USERS_FILE" in str(exc.value)


# ── Garde et en-tête Host ─────────────────────

@pytest.mark.parametrize("host", ["testserver", "x/api/auth/?", "x/y?", "x/y#"])
def test_guard_ignores_host_header(client, users_file, host):
    """Le garde protège la route servie, quel que soit l'en-tête Host envoyé (CVE-2026-48710)."""
    assert client.get("/api/settings/profiles", headers={"Host": host}).status_code == 401


# ── Cookie derrière un proxy HTTPS ───────────

@pytest.mark.parametrize("secure", ["true", "false"])
def test_session_cookie_secure_follows_setting(tmp_path, secure):
    """SESSION_COOKIE_SECURE ajoute l'attribut Secure ; lu au démarrage, donc dans un autre processus."""
    path = tmp_path / "users.json"
    path.write_text(json.dumps([
        {"username": "operateur1", "passwordHash": hash_password(PASSWORD, **FAST)},
    ]))
    code = (
        "from fastapi.testclient import TestClient; from app.main import app; "
        "r = TestClient(app).post('/api/auth/login', "
        f"json={{'username': 'operateur1', 'password': '{PASSWORD}'}}); "
        "print(r.status_code, 'secure' in r.headers['set-cookie'].lower())"
    )
    env = {
        **os.environ, "LOCAL_USERS_FILE": str(path), "SESSION_SECRET": "s" * 48,
        "SESSION_COOKIE_SECURE": secure, "TEMP_DIR": str(tmp_path),
    }
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=BACKEND_DIR, env=env, capture_output=True, text=True, check=True,
    )
    assert out.stdout.split()[-2:] == ["200", str(secure == "true")]
