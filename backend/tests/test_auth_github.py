"""Tests de l'authentification GitHub (config, garde, redirection login)."""

from urllib.parse import parse_qs, urlparse

import app.routers.auth as auth_router
from app.config import settings


class _FakeResp:
    def __init__(self, data, status=200):
        self._data = data
        self.status_code = status

    def json(self):
        return self._data


class _FakeHttpClient:
    """Simule httpx.AsyncClient pour l'échange OAuth GitHub."""

    user = {
        "login": "octocat", "name": "The Octocat",
        "avatar_url": "https://avatar", "html_url": "https://github.com/octocat",
    }

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, **k):
        return _FakeResp({"access_token": "gho_faketoken"})

    async def get(self, url, **k):
        return _FakeResp(_FakeHttpClient.user)


def test_auth_config_disabled_by_default(client):
    res = client.get("/api/auth/config")
    assert res.status_code == 200
    body = res.json()
    assert body["github_enabled"] is False
    assert body["login_url"] is None


def test_me_unauthenticated_returns_401(client):
    assert client.get("/api/auth/me").status_code == 401


def test_login_404_when_oauth_disabled(client):
    assert client.get("/api/auth/github/login").status_code == 404


def _enable_oauth():
    settings.github_client_id = "cid"
    settings.github_client_secret = "csecret"


def _disable_oauth():
    settings.github_client_id = ""
    settings.github_client_secret = ""


def test_config_reports_enabled(client):
    _enable_oauth()
    try:
        body = client.get("/api/auth/config").json()
        assert body["github_enabled"] is True
        assert body["login_url"] == "/api/auth/github/login"
    finally:
        _disable_oauth()


def test_login_redirects_to_github(client):
    _enable_oauth()
    try:
        res = client.get("/api/auth/github/login", follow_redirects=False)
        assert res.status_code in (302, 307)
        loc = res.headers["location"]
        assert loc.startswith("https://github.com/login/oauth/authorize")
        assert "client_id=cid" in loc
        assert "state=" in loc
    finally:
        _disable_oauth()


def test_protected_route_requires_auth_when_oauth_enabled(client):
    """Avec OAuth activé et sans session, /api/* (hors auth) renvoie 401."""
    _enable_oauth()
    try:
        # /api/settings/status n'est pas sous /api/auth/ → protégé
        assert client.get("/api/settings/status").status_code == 401
        # les routes d'auth restent accessibles
        assert client.get("/api/auth/config").status_code == 200
    finally:
        _disable_oauth()


def test_callback_rejects_bad_state(client):
    _enable_oauth()
    try:
        res = client.get(
            "/api/auth/github/callback?code=abc&state=wrong",
            follow_redirects=False,
        )
        assert res.status_code == 400
    finally:
        _disable_oauth()


def _login_and_get_state(client):
    """Démarre le login (pose le cookie de session) et renvoie le `state`."""
    res = client.get("/api/auth/github/login", follow_redirects=False)
    loc = res.headers["location"]
    return parse_qs(urlparse(loc).query)["state"][0]


def test_callback_success_opens_session(client, monkeypatch):
    _enable_oauth()
    monkeypatch.setattr(auth_router.httpx, "AsyncClient", _FakeHttpClient)
    # Liste blanche obligatoire depuis SEC-07.
    monkeypatch.setattr(settings, "github_allowed_logins", ["octocat"])
    try:
        state = _login_and_get_state(client)
        res = client.get(
            f"/api/auth/github/callback?code=ok&state={state}",
            follow_redirects=False,
        )
        assert res.status_code in (302, 307)
        # La session est ouverte → /me renvoie l'utilisateur
        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["login"] == "octocat"
        # …et une route protégée devient accessible
        assert client.get("/api/settings/status").status_code == 200
        # logout referme la session
        client.post("/api/auth/logout")
        assert client.get("/api/auth/me").status_code == 401
    finally:
        _disable_oauth()


def test_callback_respects_allowlist(client, monkeypatch):
    _enable_oauth()
    monkeypatch.setattr(auth_router.httpx, "AsyncClient", _FakeHttpClient)
    monkeypatch.setattr(settings, "github_allowed_logins", ["someone-else"])
    try:
        state = _login_and_get_state(client)
        res = client.get(
            f"/api/auth/github/callback?code=ok&state={state}",
            follow_redirects=False,
        )
        assert res.status_code == 403
    finally:
        settings.github_allowed_logins = []
        _disable_oauth()


def test_callback_refuses_when_allowlist_empty(client, monkeypatch):
    """SEC-07 : OAuth sans liste blanche ne doit plus accepter tout compte GitHub."""
    _enable_oauth()
    monkeypatch.setattr(auth_router.httpx, "AsyncClient", _FakeHttpClient)
    monkeypatch.setattr(settings, "github_allowed_logins", [])
    try:
        state = _login_and_get_state(client)
        res = client.get(
            f"/api/auth/github/callback?code=ok&state={state}",
            follow_redirects=False,
        )
        assert res.status_code == 403
        assert client.get("/api/auth/me").status_code == 401
    finally:
        _disable_oauth()


def test_callback_starts_a_fresh_session(monkeypatch):
    """
    Fixation de session : ce que la session contenait avant la connexion ne
    doit pas survivre au callback (avant, seul `oauth_state` était retiré).
    """
    import asyncio

    from starlette.requests import Request

    _enable_oauth()
    monkeypatch.setattr(auth_router.httpx, "AsyncClient", _FakeHttpClient)
    monkeypatch.setattr(settings, "github_allowed_logins", ["octocat"])
    monkeypatch.setattr(auth_router, "_redirect_uri", lambda request: "http://test/api/auth/github/callback")
    try:
        session = {"oauth_state": "st", "intrus": "posé avant la connexion", "active_profile": "autre-client"}
        request = Request({"type": "http", "method": "GET", "path": "/", "headers": [],
                           "query_string": b"", "session": session,
                           "server": ("test", 80), "scheme": "http", "root_path": ""})
        asyncio.run(auth_router.github_callback(request, code="ok", state="st"))
        assert set(session) == {"user"}
        assert session["user"]["login"] == "octocat"
    finally:
        _disable_oauth()
