"""
Router Settings — Endpoints pour la configuration des credentials.
Permet de sauvegarder et tester les connexions S3 et OVH.
"""

import logging

from fastapi import APIRouter, HTTPException, Request

from app.config import config_store
from app.models.schemas import (
    AppConfig,
    NotificationConfig,
    NotificationStatus,
    OVHCredentials,
    ProfileRequest,
    ProfileSummary,
    S3Credentials,
    TaskInfo,
    TaskStatus,
)
from app.profile_session import remember_profile
from app.services import glance_service, notification_service, s3_service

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
    """Retourne l'état actuel de la configuration du profil actif (sans secrets)."""
    return {
        "active_profile": config_store.active_profile,
        "s3_configured": config_store.s3 is not None,
        "ovh_configured": config_store.ovh is not None,
        "s3_bucket": config_store.s3.bucket_name if config_store.s3 else None,
        "s3_region": config_store.s3.region if config_store.s3 else None,
        "s3_endpoint": config_store.s3.endpoint_url if config_store.s3 else None,
        "ovh_region": config_store.ovh.region if config_store.ovh else None,
        "ovh_project_id": config_store.ovh.project_id if config_store.ovh else None,
    }


# ──────────────────────────────────────────────
#  Profils clients (multi-tenant MSP)
# ──────────────────────────────────────────────

@router.get(
    "/profiles",
    response_model=list[ProfileSummary],
    summary="Lister les profils clients",
)
async def list_profiles():
    """
    Retourne tous les profils clients (sans secrets), le profil actif en tête.
    Chaque profil cloisonne son propre jeu de credentials S3 + OVH.
    """
    return config_store.list_profiles()


@router.post("/profiles", summary="Créer (et activer) un profil client")
async def create_profile(req: ProfileRequest, request: Request):
    """Crée un profil client vide et l'active pour cette session. Idempotent."""
    try:
        name = config_store.create_profile(req.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    remember_profile(request, name)
    logger.info(f"Profil client créé/activé : {name}")
    return {"message": "Profil créé", "active_profile": name}


@router.post("/profiles/select", summary="Activer un profil client existant")
async def select_profile(req: ProfileRequest, request: Request):
    """
    Bascule le profil actif **de cette session** (SEC-25) : les autres
    opérateurs gardent le leur. Les services S3/Glance utilisent ses credentials.
    """
    try:
        name = config_store.select_profile(req.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Profil '{req.name}' introuvable.")
    remember_profile(request, name)
    logger.info(f"Profil client actif : {name}")
    return {"message": "Profil activé", "active_profile": name}


@router.delete("/profiles/{name}", summary="Supprimer un profil client")
async def delete_profile(name: str):
    """Supprime un profil client. Le profil par défaut n'est pas supprimable."""
    try:
        config_store.delete_profile(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Profil '{name}' introuvable.")
    logger.info(f"Profil client supprimé : {name}")
    return {"message": "Profil supprimé", "active_profile": config_store.active_profile}


# ──────────────────────────────────────────────
#  Notifications de fin de migration
# ──────────────────────────────────────────────

@router.get(
    "/notifications",
    response_model=NotificationStatus,
    summary="État des notifications de fin de migration",
)
async def get_notifications():
    """Retourne l'état effectif des notifications (sans secrets SMTP)."""
    return notification_service.get_status()


@router.post("/notifications", summary="Configurer les notifications (runtime)")
async def set_notifications(config: NotificationConfig):
    """
    Surcharge à chaud la configuration des notifications (webhook + filtre +
    destinataires e-mail). Les paramètres SMTP serveur restent en variables
    d'environnement pour ne pas exposer de secret via l'API.
    """
    notification_service.set_runtime_config(
        webhook_url=config.webhook_url,
        notify_on=config.notify_on,
        email_to=config.email_to,
    )
    return {"message": "Notifications configurées", **notification_service.get_status()}


@router.post("/notifications/test", summary="Envoyer une notification de test")
async def test_notifications():
    """
    Envoie une notification de test sur les canaux configurés.
    Utile pour valider un webhook Slack/Teams sans lancer de migration réelle.
    """
    sample = TaskInfo(
        task_id="test1234",
        status=TaskStatus.COMPLETED,
        image_name="notification-test",
        s3_key="vmdk-uploads/test.vmdk",
        glance_image_id="img-test-0000",
        profile=config_store.active_profile,
    )
    result = notification_service.notify_task_finished(sample)
    if not (result["webhook"] or result["email"]):
        raise HTTPException(
            status_code=400,
            detail="Aucun canal de notification configuré ou envoi échoué. "
                   "Vérifiez l'URL du webhook ou la configuration SMTP.",
        )
    return {"message": "Notification de test envoyée", **result}


@router.post("/disconnect", summary="Déconnexion : effacer les identifiants du profil actif")
async def disconnect():
    """
    Efface les credentials S3 + OpenStack du **profil actif** afin de permettre
    à l'opérateur de les resaisir (déconnexion). Les autres profils ne sont pas
    affectés. Opération idempotente (sans effet si déjà vide).

    Returns:
        dict: message de confirmation et nom du profil concerné.
    """
    config_store.clear_active()
    logger.info(f"Identifiants effacés pour le profil actif : {config_store.active_profile}")
    return {"message": "Identifiants effacés", "active_profile": config_store.active_profile}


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
