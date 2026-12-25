"""
Comptes locaux (identifiant / mot de passe) pour les opérateurs sans GitHub.

Les comptes sont **déclarés côté serveur**, il n'y a pas d'inscription : un
fichier JSON désigné par `LOCAL_USERS_FILE` (monté en secret Docker) contient

    [{"username": "operateur1", "passwordHash": "scrypt$32768$8$1$…$…"}]

et les empreintes se fabriquent avec `python -m app.hash_password`.

Le fichier est relu quand sa date de modification change : ajouter ou retirer
un compte ne demande pas de redémarrage, et un compte retiré perd l'accès à
sa prochaine requête (le garde vérifie qu'il existe toujours).

Un fichier absent, illisible ou mal formé **désactive** la connexion locale,
avec un message dans les journaux qui ne cite jamais son contenu : il contient
des empreintes, qui n'ont rien à faire dans un agrégateur de logs.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from app.passwords import InvalidHashError, hash_password, parse_hash, verify_password

logger = logging.getLogger(__name__)

#: Identifiants acceptés dans le fichier (et donc à la connexion).
_MAX_USERNAME = 64


class _AccountsCache:
    """Comptes chargés, rechargés quand le fichier (chemin, mtime, taille) change."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._signature: Optional[tuple] = None
        self._accounts: dict[str, str] = {}

    def reset(self) -> None:
        with self._lock:
            self._signature = None
            self._accounts = {}

    def get(self, path: str) -> dict[str, str]:
        if not path:
            return {}
        try:
            st = os.stat(path)
            signature = (path, st.st_mtime_ns, st.st_size)
        except OSError:
            signature = (path, None, None)
        with self._lock:
            if signature != self._signature:
                self._signature = signature
                self._accounts = _load(path)
            return self._accounts


def _load(path: str) -> dict[str, str]:
    """
    Lit le fichier de comptes. Toute erreur désactive la connexion locale.

    Les messages nomment le fichier et la nature du problème, jamais une
    valeur lue : ni identifiant, ni empreinte, ni extrait de JSON.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        logger.error("Connexion locale désactivée : LOCAL_USERS_FILE introuvable (%s).", path)
        return {}
    except (OSError, UnicodeDecodeError):
        logger.error("Connexion locale désactivée : LOCAL_USERS_FILE illisible (%s).", path)
        return {}
    except json.JSONDecodeError as exc:
        # exc.msg / lineno seulement : str(exc) peut contenir un extrait.
        logger.error(
            "Connexion locale désactivée : LOCAL_USERS_FILE n'est pas un JSON valide "
            "(%s, ligne %s).", path, exc.lineno,
        )
        return {}

    if not isinstance(data, list):
        logger.error(
            "Connexion locale désactivée : LOCAL_USERS_FILE doit contenir une liste "
            "[{\"username\": …, \"passwordHash\": …}] (%s).", path,
        )
        return {}

    accounts: dict[str, str] = {}
    for index, entry in enumerate(data, start=1):
        username = entry.get("username") if isinstance(entry, dict) else None
        pw_hash = entry.get("passwordHash") if isinstance(entry, dict) else None
        if not isinstance(username, str) or not username.strip() or len(username) > _MAX_USERNAME:
            logger.error("LOCAL_USERS_FILE : entrée n°%d ignorée (identifiant absent ou invalide).", index)
            continue
        try:
            parse_hash(pw_hash)
        except InvalidHashError:
            logger.error("LOCAL_USERS_FILE : entrée n°%d ignorée (empreinte invalide).", index)
            continue
        if username in accounts:
            logger.error("LOCAL_USERS_FILE : entrée n°%d ignorée (identifiant en double).", index)
            continue
        accounts[username] = pw_hash

    if not accounts:
        logger.error("Connexion locale désactivée : aucun compte valide dans LOCAL_USERS_FILE (%s).", path)
    else:
        logger.info("Connexion locale : %d compte(s) chargé(s) depuis LOCAL_USERS_FILE.", len(accounts))
    return accounts


_cache = _AccountsCache()


def accounts(path: str) -> dict[str, str]:
    """Comptes valides du fichier `path` (dictionnaire vide si désactivé)."""
    return _cache.get(path)


def local_login_enabled(path: str) -> bool:
    """Vrai si le fichier de comptes existe et contient au moins un compte valide."""
    return bool(accounts(path))


def account_exists(path: str, username: str) -> bool:
    """Vrai si `username` figure (encore) dans le fichier de comptes."""
    return username in accounts(path)


def reset_cache() -> None:
    """Oublie les comptes chargés (tests)."""
    _cache.reset()


# ──────────────────────────────────────────────
#  Vérification à temps constant
# ──────────────────────────────────────────────
_dummy_hash: Optional[str] = None
_dummy_lock = threading.Lock()


def _dummy() -> str:
    """Empreinte factice, calculée une fois, aux paramètres par défaut."""
    global _dummy_hash
    with _dummy_lock:
        if _dummy_hash is None:
            _dummy_hash = hash_password(os.urandom(24).hex())
        return _dummy_hash


def authenticate(path: str, username: str, password: str) -> bool:
    """
    Vérifie un couple identifiant / mot de passe.

    Si l'identifiant est inconnu, un scrypt est **quand même** calculé contre
    une empreinte factice : le temps de réponse ne dit pas si le compte existe.
    """
    stored = accounts(path).get(username)
    if stored is None:
        verify_password(password, _dummy())
        return False
    return verify_password(password, stored)


# ──────────────────────────────────────────────
#  Limitation des échecs
# ──────────────────────────────────────────────
MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60


@dataclass
class LoginRateLimiter:
    """
    Compte les échecs par identifiant **et** par adresse IP sur une fenêtre
    glissante ; au-delà de `max_failures`, la connexion est refusée (429)
    jusqu'à ce que le plus ancien échec sorte de la fenêtre.

    **En mémoire, par processus** : les compteurs disparaissent au
    redémarrage et ne sont pas partagés entre plusieurs workers uvicorn
    (chaque worker en compte 5). Suffisant pour une console d'opérateurs à
    un seul processus ; à remplacer par Redis si l'on passe à plusieurs.

    Derrière un reverse proxy, l'IP vue est celle du proxy, sauf si uvicorn
    est lancé avec `--proxy-headers --forwarded-allow-ips=<proxy>` : sans
    cela, cinq échecs de n'importe qui bloquent tout le monde 15 minutes.
    """

    max_failures: int = MAX_FAILURES
    window: float = WINDOW_SECONDS
    clock: callable = time.monotonic
    _failures: dict[str, deque] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _prune(self, key: str, now: float) -> deque:
        q = self._failures.get(key)
        if q is None:
            return deque()
        while q and now - q[0] >= self.window:
            q.popleft()
        if not q:
            self._failures.pop(key, None)
        return q

    def retry_after(self, keys: list[str]) -> int:
        """
        Secondes avant un nouvel essai si l'une des clés est bloquée, sinon 0.
        """
        now = self.clock()
        wait = 0.0
        with self._lock:
            for key in keys:
                q = self._prune(key, now)
                if len(q) >= self.max_failures:
                    wait = max(wait, self.window - (now - q[0]))
        return int(wait) + (1 if wait else 0)

    def record_failure(self, keys: list[str]) -> None:
        now = self.clock()
        with self._lock:
            # Ménage global de temps en temps : un balayage d'identifiants
            # aléatoires ne doit pas faire grossir le dictionnaire sans fin.
            if len(self._failures) > 10_000:
                for key in list(self._failures):
                    self._prune(key, now)
            for key in keys:
                self._failures.setdefault(key, deque()).append(now)

    def reset(self, keys: Optional[list[str]] = None) -> None:
        with self._lock:
            if keys is None:
                self._failures.clear()
            else:
                for key in keys:
                    self._failures.pop(key, None)


limiter = LoginRateLimiter()
