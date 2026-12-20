"""
Profil client porté par la session de l'opérateur (SEC-25).

La session (cookie signé `cmt_session`) retient :
- `profile` : le profil actif de ce navigateur ;
- `profiles` : les profils que l'opérateur a créés ou sélectionnés, qui
  bornent les tâches, rapports et flux SSE qu'il peut consulter.

Limite assumée : ce n'est pas un contrôle d'accès. Tout utilisateur authentifié
peut encore sélectionner n'importe quel profil de la liste ; les droits par
opérateur et la persistance relèvent de ST-09.
"""

from fastapi import Request

from app.config import DEFAULT_PROFILE, config_store

_SESSION_PROFILE = "profile"
_SESSION_PROFILES = "profiles"


def session_profile(request: Request) -> str | None:
    """Profil actif mémorisé dans la session (None : profil par défaut)."""
    return request.session.get(_SESSION_PROFILE)


def remember_profile(request: Request, name: str) -> None:
    """
    Mémorise `name` comme profil actif de la session et l'ajoute aux profils
    dont l'opérateur peut consulter les tâches.
    """
    request.session[_SESSION_PROFILE] = name
    seen = list(request.session.get(_SESSION_PROFILES, []))
    if name not in seen:
        seen.append(name)
    request.session[_SESSION_PROFILES] = seen


def visible_profiles(request: Request) -> set[str]:
    """
    Profils dont la session peut voir les tâches : ceux qu'elle a sélectionnés
    ou créés, le profil actif, et le profil par défaut (actif à l'ouverture de
    toute session, donc sélectionné de fait).
    """
    seen = set(request.session.get(_SESSION_PROFILES, []))
    return seen | {DEFAULT_PROFILE, config_store.active_profile}
