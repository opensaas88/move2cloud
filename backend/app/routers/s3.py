"""
Router S3 — Endpoints pour l'upload d'images disque (.vmdk / .qcow2) vers
OVHcloud Object Storage.
L'upload se fait directement depuis le navigateur via des URLs pré-signées,
ce qui évite de faire transiter les fichiers volumineux par le backend.

Deux modes d'upload :
  - Simple (PUT) : Pour les fichiers < 5 Go
  - Multipart : Pour les fichiers > 5 Go (découpage en parties de 100 Mo)

Endpoints OVHcloud S3-compatible :
  - s3.gra.io.cloud.ovh.net (Gravelines)
  - s3.sbg.io.cloud.ovh.net (Strasbourg)
  - s3.rbx.io.cloud.ovh.net (Roubaix)
  - s3.eu-west-par.io.cloud.ovh.net (Paris)
"""

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from app.config import MULTIPART_CHUNK_SIZE, config_store, settings
from app.models.schemas import (
    SUPPORTED_DISK_EXTENSIONS,
    MultipartCompleteRequest,
    MultipartInitResponse,
    MultipartRefreshRequest,
    PresignedURLRequest,
    PresignedURLResponse,
    validate_upload_filename,
)
from app.services import image_catalog, s3_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/s3", tags=["S3 Upload"])

# Seuil pour basculer en multipart (5 Go)
MULTIPART_THRESHOLD = 5 * 1024 * 1024 * 1024

# Taille maximale acceptée (validation serveur), dérivée de la config.
MAX_UPLOAD_SIZE = settings.max_upload_size_gb * 1024 * 1024 * 1024


def _validate_filename(filename: str):
    """
    Rejette les noms de fichier hors formats supportés (.vmdk / .qcow2) ou
    pouvant détourner la clé S3 (séparateurs de chemin, `..`).

    Raises:
        HTTPException: 400 si le nom est invalide.
    """
    try:
        validate_upload_filename(filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _validate_upload_size(file_size: int | None):
    """Rejette les uploads dépassant la taille maximale configurée."""
    if file_size is not None and file_size > MAX_UPLOAD_SIZE:
        raise HTTPException(
            status_code=413,
            detail=(
                f"Fichier trop volumineux : {file_size // (1024**3)} Go > "
                f"limite de {settings.max_upload_size_gb} Go."
            ),
        )


@router.post(
    "/presigned-url",
    response_model=PresignedURLResponse,
    summary="Générer une URL pré-signée pour upload direct",
)
async def get_presigned_url(request: PresignedURLRequest):
    """
    Génère une URL pré-signée S3 pour un upload direct PUT.
    Le navigateur utilisera cette URL pour envoyer le fichier
    directement à S3 sans passer par le backend.
    """
    if config_store.s3 is None:
        raise HTTPException(
            status_code=400,
            detail="Configurez d'abord les credentials Object Storage dans les paramètres."
        )

    # Valider le nom et l'extension du fichier (.vmdk / .qcow2)
    _validate_filename(request.filename)

    _validate_upload_size(request.file_size)

    try:
        result = s3_service.generate_presigned_put_url(
            filename=request.filename,
            content_type=request.content_type,
        )
        return PresignedURLResponse(**result, fields={})

    except Exception as e:
        logger.error(f"Erreur génération URL pré-signée : {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post(
    "/multipart/init",
    response_model=MultipartInitResponse,
    summary="Initialiser un upload multipart S3",
)
async def init_multipart_upload(request: PresignedURLRequest):
    """
    Initialise un upload multipart pour les fichiers volumineux (> 5 Go).
    Retourne un upload_id et les URLs pré-signées pour chaque partie.
    """
    if config_store.s3 is None:
        raise HTTPException(
            status_code=400,
            detail="Configurez d'abord les credentials Object Storage."
        )

    _validate_filename(request.filename)

    if request.file_size is None or request.file_size <= 0:
        raise HTTPException(
            status_code=400,
            detail="La taille du fichier (file_size) est requise pour le multipart."
        )

    _validate_upload_size(request.file_size)

    try:
        result = s3_service.initiate_multipart_upload(
            filename=request.filename,
            file_size=request.file_size,
        )
        return MultipartInitResponse(**result)

    except Exception as e:
        logger.error(f"Erreur init multipart : {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/multipart/complete", summary="Finaliser un upload multipart")
async def complete_multipart(request: MultipartCompleteRequest):
    """
    Finalise un upload multipart en combinant toutes les parties.
    Le frontend doit envoyer la liste des ETag de chaque partie.
    """
    if config_store.s3 is None:
        raise HTTPException(status_code=400, detail="Credentials Object Storage non configurées.")

    try:
        result = s3_service.complete_multipart_upload(
            s3_key=request.s3_key,
            upload_id=request.upload_id,
            parts=request.parts,
        )
        return result

    except Exception as e:
        logger.error(f"Erreur finalisation multipart : {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/multipart/refresh-urls", summary="Régénérer les URLs de parties expirées")
async def refresh_multipart_urls(request: MultipartRefreshRequest):
    """
    Régénère les URLs pré-signées des parties d'un upload multipart en cours.
    Permet de poursuivre un très gros transfert dont les URLs initiales ont
    expiré, sans réinitialiser l'upload.
    """
    if config_store.s3 is None:
        raise HTTPException(status_code=400, detail="Credentials Object Storage non configurées.")

    try:
        part_urls = s3_service.generate_part_urls(
            request.s3_key, request.upload_id, request.num_parts
        )
        return {"s3_key": request.s3_key, "upload_id": request.upload_id, "part_urls": part_urls}
    except Exception as e:
        logger.error(f"Erreur régénération URLs multipart : {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/multipart/abort", summary="Annuler un upload multipart")
async def abort_multipart(s3_key: str, upload_id: str):
    """Annule un upload multipart en cours (nettoyage côté S3)."""
    if config_store.s3 is None:
        raise HTTPException(status_code=400, detail="Credentials Object Storage non configurées.")

    try:
        s3_service.abort_multipart_upload(s3_key, upload_id)
        return {"message": "Upload multipart annulé"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/multipart/cleanup", summary="Nettoyer les uploads multipart orphelins")
async def cleanup_multipart(older_than_hours: int = 24):
    """
    Annule les uploads multipart inachevés plus anciens que `older_than_hours`
    (parties facturées laissées par des uploads abandonnés).
    """
    if config_store.s3 is None:
        raise HTTPException(status_code=400, detail="Credentials Object Storage non configurées.")

    try:
        result = s3_service.cleanup_orphan_multipart_uploads(older_than_hours)
        return {"message": "Nettoyage effectué", **result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/objects", summary="Lister les images disque (.vmdk / .qcow2) dans S3")
async def list_objects():
    """Liste toutes les images disque (.vmdk / .qcow2) présentes dans le bucket S3."""
    if config_store.s3 is None:
        raise HTTPException(status_code=400, detail="Credentials Object Storage non configurées.")

    try:
        objects = s3_service.list_vmdk_objects()
        return {"objects": objects, "count": len(objects)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/buckets", summary="Lister les buckets accessibles (explorateur)")
async def list_buckets():
    """
    Liste les buckets Object Storage accessibles avec les credentials du
    profil actif. Le bucket configuré est toujours présent (`configured`).
    """
    if config_store.s3 is None:
        raise HTTPException(status_code=400, detail="Credentials Object Storage non configurées.")
    try:
        return {"buckets": image_catalog.list_buckets(config_store.s3)}
    except Exception as e:
        logger.error(f"Erreur listage buckets : {e}")
        raise HTTPException(status_code=502, detail=str(e)) from e


@router.get("/browse", summary="Parcourir un bucket à la recherche d'images VMware / Proxmox")
async def browse_bucket(
    bucket: Optional[str] = Query(default=None, description="Bucket (défaut : bucket configuré)"),
    prefix: str = Query(default="", max_length=1024, description="Dossier courant"),
    recursive: bool = Query(default=False, description="Rechercher dans toute l'arborescence"),
    continuation_token: Optional[str] = Query(default=None, max_length=2048),
    max_keys: int = Query(default=1000, ge=1, le=1000),
):
    """
    Retourne les sous-dossiers de `prefix` et les images disque trouvées,
    classées par plateforme d'origine (vmware / proxmox / kvm). Les fichiers
    annexes VMware (-flat, -delta, -ctk…) sont signalés non migrables.
    Pagination via `continuation_token` (`next_token` de la réponse).
    """
    if config_store.s3 is None:
        raise HTTPException(status_code=400, detail="Credentials Object Storage non configurées.")
    try:
        return image_catalog.browse(
            config_store.s3, bucket=bucket, prefix=prefix, recursive=recursive,
            continuation_token=continuation_token, max_keys=max_keys,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        logger.error(f"Erreur exploration du bucket {bucket} : {e}")
        raise HTTPException(status_code=502, detail=str(e)) from e


@router.get("/config", summary="Informations sur la configuration d'upload")
async def get_upload_config():
    """
    Retourne les paramètres d'upload pour le frontend
    (seuils, taille des parties, etc.).
    """
    return {
        "multipart_threshold": MULTIPART_THRESHOLD,
        "chunk_size": MULTIPART_CHUNK_SIZE,
        "max_file_size": MAX_UPLOAD_SIZE,
        "allowed_extensions": list(SUPPORTED_DISK_EXTENSIONS),
    }
