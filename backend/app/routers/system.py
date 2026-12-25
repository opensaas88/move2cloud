"""
Router Système — volumétrie du répertoire de travail des conversions.

`GET /api/system/storage` dit à l'écran Conversion combien d'espace reste dans
TEMP_DIR, combien les conversions en cours vont encore en prendre, et — si on
lui passe les sources envisagées — combien la migration choisie exigera, avec
**la même règle** que le pré-vol du serveur (`conversion_service.
required_disk_bytes`, facteur `DISK_SPACE_FACTOR`). L'écran prévient avant le
lancement au lieu d'échouer après le téléchargement ; le contrôle du serveur
reste la vraie garde.

Protégé comme les autres routes `/api/*` (garde `auth_guard` de main.py).

Le chemin complet de TEMP_DIR est renvoyé : il est fixé par l'administrateur,
n'est servi qu'aux opérateurs authentifiés (et figure déjà dans `/health`), et
c'est lui qu'il faut agrandir quand l'espace manque — le message doit pouvoir
le nommer.
"""

import logging
import shutil

from fastapi import APIRouter, HTTPException, Query
from pydantic import NonNegativeInt

from app.config import settings
from app.services import conversion_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/system", tags=["Système"])

GIB = 1024 ** 3
#: Seuils de la pastille orange : moins de 10 % libres ou moins de 50 Go.
LOW_FREE_RATIO = 0.10
LOW_FREE_BYTES = 50 * GIB
#: Garde-fou sur le nombre de sources estimées en une requête.
_MAX_SOURCES = 500


def _needed_bytes(names: list[str], sizes: list[int]) -> tuple[int | None, int]:
    """Somme des besoins des sources supportées ; (None, 0) si aucune."""
    total, estimated = 0, 0
    for name, size in zip(names, sizes):
        try:
            total += conversion_service.required_disk_bytes(name, size)
        except ValueError:
            continue  # extension non supportée : la conversion la refuserait
        estimated += 1
    return (total if estimated else None), estimated


@router.get("/storage", summary="Volumétrie du répertoire de travail (TEMP_DIR)")
def storage(
    name: list[str] = Query(default=[], description="Clé ou nom de chaque source envisagée."),
    size: list[NonNegativeInt] = Query(default=[], description="Taille de chaque source, en octets."),
):
    """
    Espace total / occupé / libre de TEMP_DIR (`shutil.disk_usage`), espace
    encore réservé par les conversions en cours, espace disponible
    (libre − réservé), et besoin estimé des sources passées en paramètres
    (`?name=a.vmdk&size=…&name=b.ova&size=…`).

    `low` : disponible sous 10 % du total ou sous 50 Go.
    """
    if len(name) != len(size):
        raise HTTPException(status_code=422, detail="Autant de paramètres `size` que de `name` sont attendus.")
    if len(name) > _MAX_SOURCES:
        raise HTTPException(status_code=422, detail=f"{_MAX_SOURCES} sources au plus.")

    path = settings.temp_dir
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        # Le détail (chemin, errno) reste dans le journal du serveur.
        logger.exception("Volumétrie : lecture de l'espace disque de TEMP_DIR impossible.")
        raise HTTPException(
            status_code=503,
            detail="Espace disque du répertoire de travail illisible. Voir les journaux du serveur.",
        ) from None

    running = conversion_service.running_disk_usage()
    available = max(0, usage.free - running["running_bytes"])
    needed, estimated = _needed_bytes(name, size)
    return {
        "path": path,
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
        **running,
        "available_bytes": available,
        "factor": conversion_service.DISK_SPACE_FACTOR,
        "low": available < LOW_FREE_BYTES or available < usage.total * LOW_FREE_RATIO,
        "needed_bytes": needed,
        "sources_estimated": estimated,
    }
