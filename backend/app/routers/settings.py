"""
Router Settings — Endpoints pour la configuration des credentials.
Permet de sauvegarder et tester les connexions S3 et OVH.
"""

import logging

from fastapi import APIRouter, HTTPException

from app.config import config_store
from app.models.schemas import AppConfig, OVHCredentials, S3Credentials
from app.services import glance_service, s3_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/settings", tags=["Configuration"])


@router.post("/s3", summary="Configurer les credentials OVH Object Storage")
async def set_s3_credentials(creds: S3Credentials):
    """Sauvegarde les credentials OVH Object Storage en mémoire et teste la connexion."""
    config_store.s3 = creds
    logger.info(f"Credentials Object Storage configurées (bucket: {creds.bucket_name}, endpoint: {creds.endpoint_url})")
    return {"message": "Credentials Object Storage sauvegardées", "bucket": creds.bucket_name}


@router.post("/ovh", summary="Configurer les credentials OVHcloud")
async def set_ovh_credentials(creds: OVHCredentials):
    """Sauvegarde les credentials OVH en mémoire."""
    config_store.ovh = creds
    logger.info(f"Credentials OVH configurées (région: {creds.region})")
    return {"message": "Credentials OVH sauvegardées", "region": creds.region}


@router.post("/all", summary="Configurer S3 + OVH en une seule requête")
async def set_all_credentials(config: AppConfig):
    """Sauvegarde les deux jeux de credentials d'un coup."""
    config_store.s3 = config.s3
    config_store.ovh = config.ovh
    return {"message": "Configuration complète sauvegardée"}


@router.get("/status", summary="Vérifier l'état de la configuration")
async def get_config_status():
    """Retourne l'état actuel de la configuration (sans les secrets)."""
    return {
        "s3_configured": config_store.s3 is not None,
        "ovh_configured": config_store.ovh is not None,
        "s3_bucket": config_store.s3.bucket_name if config_store.s3 else None,
        "s3_region": config_store.s3.region if config_store.s3 else None,
        "s3_endpoint": config_store.s3.endpoint_url if config_store.s3 else None,
        "ovh_region": config_store.ovh.region if config_store.ovh else None,
        "ovh_project_id": config_store.ovh.project_id if config_store.ovh else None,
    }


@router.post("/test/s3", summary="Tester la connexion OVH Object Storage")
async def test_s3():
    """Teste la connexion Object Storage avec les credentials actuelles."""
    if config_store.s3 is None:
        raise HTTPException(status_code=400, detail="Credentials Object Storage non configurées")

    try:
        success = s3_service.test_s3_connection()
        if success:
            return {
                "status": "ok",
                "message": "Connexion OVH Object Storage réussie. CORS configuré sur le bucket."
            }
        else:
            raise HTTPException(
                status_code=502,
                detail="Impossible de se connecter à OVH Object Storage. Vérifiez vos credentials."
            )
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.post("/test/ovh", summary="Tester la connexion OVHcloud")
async def test_ovh():
    """Teste la connexion OpenStack avec les credentials OVH."""
    if config_store.ovh is None:
        raise HTTPException(status_code=400, detail="Credentials OVH non configurées")

    try:
        success = glance_service.test_ovh_connection()
        if success:
            return {"status": "ok", "message": "Connexion OVH réussie"}
        else:
            raise HTTPException(
                status_code=502,
                detail="Impossible de se connecter à OVH. Vérifiez vos credentials."
            )
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
