"""
Empreintes de mots de passe scrypt (bibliothèque standard uniquement).

Format auto-décrit, une seule ligne ASCII :

    scrypt$<N>$<r>$<p>$<sel en base64>$<empreinte en base64>

Les paramètres voyagent avec l'empreinte : on peut les durcir plus tard sans
invalider les comptes existants, chaque empreinte se vérifie avec les siens.

Pourquoi scrypt et pas bcrypt/argon2 : `hashlib.scrypt` est dans la stdlib
(OpenSSL), donc aucune dépendance ajoutée à l'image. N=2^15, r=8 coûte
32 Mio et quelques dizaines de millisecondes par vérification : assez pour
freiner une attaque hors ligne, assez peu pour un écran de connexion.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

SCHEME = "scrypt"

#: Paramètres par défaut des nouvelles empreintes.
DEFAULT_N = 2 ** 15
DEFAULT_R = 8
DEFAULT_P = 1
SALT_BYTES = 16
KEY_BYTES = 32

#: Longueur minimale imposée par `python -m app.hash_password`.
MIN_PASSWORD_LENGTH = 12

# Bornes des paramètres acceptés à la lecture : une empreinte forgée dans le
# fichier de comptes ne doit pas pouvoir faire allouer des Go de mémoire à
# chaque tentative de connexion.
_MAX_N = 2 ** 20
_MAX_R = 32
_MAX_P = 16


class InvalidHashError(ValueError):
    """Empreinte illisible : mauvais schéma, paramètres hors bornes, base64 invalide."""


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _derive(password: str, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    # maxmem : scrypt exige ~128·N·r octets ; la valeur par défaut d'OpenSSL
    # (32 Mio) refuse déjà N=2^15, r=8. On laisse une marge.
    maxmem = 128 * n * r * 2 + 1024 * 1024
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=dklen, maxmem=maxmem,
    )


def hash_password(
    password: str, *, n: int = DEFAULT_N, r: int = DEFAULT_R, p: int = DEFAULT_P,
) -> str:
    """
    Calcule l'empreinte scrypt d'un mot de passe, avec un sel aléatoire.

    Args:
        password: mot de passe en clair.
        n, r, p: paramètres scrypt (coût mémoire/CPU, taille de bloc, parallélisme).

    Returns:
        str: empreinte au format `scrypt$N$r$p$sel$empreinte`.

    Example:
        >>> h = hash_password("correct horse battery")
        >>> verify_password("correct horse battery", h)
        True
    """
    salt = secrets.token_bytes(SALT_BYTES)
    key = _derive(password, salt, n, r, p, KEY_BYTES)
    return f"{SCHEME}${n}${r}${p}${_b64(salt)}${_b64(key)}"


def parse_hash(encoded: str) -> tuple[int, int, int, bytes, bytes]:
    """
    Décompose une empreinte et vérifie ses paramètres.

    Returns:
        tuple: (n, r, p, sel, empreinte).

    Raises:
        InvalidHashError: format non reconnu ou paramètres hors bornes.
    """
    if not isinstance(encoded, str):
        raise InvalidHashError("empreinte absente")
    parts = encoded.split("$")
    if len(parts) != 6 or parts[0] != SCHEME:
        raise InvalidHashError("format attendu : scrypt$N$r$p$sel$empreinte")
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt = base64.b64decode(parts[4], validate=True)
        key = base64.b64decode(parts[5], validate=True)
    except ValueError as exc:
        raise InvalidHashError("paramètres ou base64 invalides") from exc
    if n < 2 or n > _MAX_N or n & (n - 1):
        raise InvalidHashError("N doit être une puissance de 2 raisonnable")
    if not (1 <= r <= _MAX_R and 1 <= p <= _MAX_P):
        raise InvalidHashError("r ou p hors bornes")
    if len(salt) < 8 or not (16 <= len(key) <= 64):
        raise InvalidHashError("sel ou empreinte trop courts")
    return n, r, p, salt, key


def verify_password(password: str, encoded: str) -> bool:
    """
    Vérifie un mot de passe contre son empreinte, à temps constant.

    Une empreinte illisible renvoie False (jamais d'exception) : le compte est
    simplement inutilisable, la page de connexion ne casse pas.
    """
    try:
        n, r, p, salt, key = parse_hash(encoded)
    except InvalidHashError:
        return False
    candidate = _derive(password, salt, n, r, p, len(key))
    return hmac.compare_digest(candidate, key)
