"""
Fabrique l'empreinte scrypt d'un mot de passe pour `LOCAL_USERS_FILE`.

Usage (depuis backend/, ou dans le conteneur) :

    python -m app.hash_password
    # saisie masquée, deux fois, si l'entrée est un terminal

    printf '%s' "$MOT_DE_PASSE" | python -m app.hash_password
    # lecture de la première ligne de l'entrée standard sinon

L'empreinte est écrite sur la sortie standard ; les messages d'erreur sur la
sortie d'erreur. Le mot de passe n'est jamais réaffiché. Code de retour 1 si le
mot de passe fait moins de 12 caractères ou si les deux saisies diffèrent.

Ce module n'importe que `app.passwords` (bibliothèque standard) : pas de
lecture de `.env`, pas de création de TEMP_DIR.
"""

from __future__ import annotations

import getpass
import sys

from app.passwords import MIN_PASSWORD_LENGTH, hash_password


def _read_password() -> str:
    if sys.stdin.isatty():
        first = getpass.getpass("Mot de passe : ")
        second = getpass.getpass("Confirmation : ")
        if first != second:
            raise ValueError("Les deux saisies diffèrent.")
        return first
    # Une ligne, sans le saut de ligne final ; les espaces sont conservés.
    return sys.stdin.readline().rstrip("\r\n")


def main() -> int:
    """Point d'entrée : lit, contrôle la longueur, affiche l'empreinte."""
    try:
        password = _read_password()
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if len(password) < MIN_PASSWORD_LENGTH:
        print(
            f"Mot de passe trop court : {MIN_PASSWORD_LENGTH} caractères minimum.",
            file=sys.stderr,
        )
        return 1
    print(hash_password(password))
    return 0


if __name__ == "__main__":
    sys.exit(main())
