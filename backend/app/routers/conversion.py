"""
Router Conversion — Déclenche et supervise les tâches de conversion.
Utilise asyncio.create_task() pour lancer les conversions en arrière-plan
sans bloquer l'API (pas de timeout HTTP).
"""

import asyncio
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse

from app.config import DEFAULT_PROFILE, config_store
from app.models.schemas import (
    ConversionRequest,
    FlavorInfo,
    GuestPreparation,
    PreflightRequest,
    TaskInfo,
)
from app.profile_session import visible_profiles
from app.services import (
    conversion_service,
    glance_service,
    guest_preparation,
    image_catalog,
    report_service,
)
from app.services.s3_service import S3ObjectNotFoundError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/conversion", tags=["Conversion"])

# Références fortes vers les tâches de fond en cours. `asyncio.create_task` ne
# conserve qu'une référence faible : sans cela, une tâche encore en attente
# (sémaphore) peut être ramassée par le GC et annulée silencieusement.
_background_tasks: set = set()


def _visible_task(task_id: str, request: Request) -> TaskInfo:
    """
    Retourne la tâche si elle appartient à un profil que la session a
    sélectionné (SEC-25), sinon 404 — sans révéler qu'elle existe ailleurs.
    """
    task = conversion_service.get_task(task_id)
    if task is None or (task.profile or DEFAULT_PROFILE) not in visible_profiles(request):
        raise HTTPException(status_code=404, detail=f"Tâche '{task_id}' introuvable.")
    return task


@router.post(
    "/start",
    response_model=TaskInfo,
    summary="Lancer une migration VMDK/QCOW2 → QCOW2 + import Glance",
)
async def start_conversion(request: ConversionRequest):
    """
    Crée une tâche de migration (source .vmdk ou .qcow2) et la lance en
    arrière-plan. Retourne immédiatement les informations de la tâche
    (task_id) ; la progression et les contrôles de compatibilité sont suivis
    via SSE (`/tasks/{id}/events`) ou polling.

    La requête est validée par `ConversionRequest` (extension supportée, pas
    de traversée de chemin, bus/OS/firmware énumérés) → 422 sinon.
    """
    # Vérifier que les credentials sont configurées
    if not config_store.is_configured:
        raise HTTPException(
            status_code=400,
            detail="Les credentials S3 et OVH doivent être configurées "
                   "avant de lancer une conversion."
        )

    # Préparation virt-v2v forcée : refus immédiat si elle ne peut pas aboutir.
    if request.guest_preparation == GuestPreparation.VIRT_V2V:
        missing = guest_preparation.capabilities().missing_for(request.os_type)
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Préparation virt-v2v impossible sur ce serveur : manquant — {', '.join(missing)}.",
            )

    try:
        # Créer la tâche (état PENDING)
        task = conversion_service.create_conversion_task(
            s3_key=request.s3_key,
            image_name=request.image_name,
            min_disk_gb=request.min_disk_gb,
            min_ram_mb=request.min_ram_mb,
            disk_bus=request.disk_bus.value,
            os_type=request.os_type.value,
            firmware=request.firmware.value,
            bucket=request.bucket,
            guest_preparation=request.guest_preparation.value,
        )

        # Snapshot des credentials du profil actif AU MOMENT de la requête :
        # la migration restera liée à ce client même si le profil actif change
        # ou si la tâche patiente dans la file du sémaphore (isolation multi-tenant).
        # Bucket source éventuellement différent (explorateur) : même compte S3.
        s3_creds = image_catalog.creds_for_bucket(config_store.s3, request.bucket)
        ovh_creds = config_store.ovh

        # Lancer le pipeline en arrière-plan (non-bloquant). On conserve une
        # référence forte à la tâche pour éviter son annulation par le GC.
        bg_task = asyncio.create_task(
            conversion_service.run_conversion_pipeline(
                task_id=task.task_id,
                s3_key=request.s3_key,
                image_name=request.image_name,
                min_disk_gb=request.min_disk_gb,
                min_ram_mb=request.min_ram_mb,
                disk_bus=request.disk_bus.value,
                os_type=request.os_type.value,
                s3_creds=s3_creds,
                ovh_creds=ovh_creds,
                firmware=request.firmware.value,
                guest_preparation=request.guest_preparation.value,
            )
        )
        _background_tasks.add(bg_task)
        bg_task.add_done_callback(_background_tasks.discard)

        logger.info(f"Tâche {task.task_id} lancée en arrière-plan")
        return task

    except Exception as e:
        logger.error(f"Erreur au lancement de la conversion : {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/capabilities", summary="Capacités de préparation de l'invité (virt-v2v)")
async def get_capabilities():
    """
    Indique si virt-v2v et ses dépendances (virtio-win, rhsrvany, KVM) sont
    disponibles sur le serveur, pour adapter les options proposées par l'UI.
    """
    caps = await asyncio.get_running_loop().run_in_executor(None, guest_preparation.capabilities)
    return {"virt_v2v": caps.as_dict()}


@router.post(
    "/preflight",
    summary="Pré-vérifier la compatibilité d'une image sans la migrer",
)
async def preflight(request: PreflightRequest):
    """
    Lit l'en-tête de l'image (premier Mo, requête Range) et retourne les
    contrôles de compatibilité de premier niveau : format réel, sous-format
    VMDK, backing file / chiffrement QCOW2, taille virtuelle.

    Permet de valider une sélection (explorateur de buckets) avant de lancer
    les migrations, sans télécharger les disques.
    """
    if config_store.s3 is None:
        raise HTTPException(status_code=400, detail="Credentials Object Storage non configurées.")

    s3_creds = image_catalog.creds_for_bucket(config_store.s3, request.bucket)
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None, lambda: conversion_service.preflight_image(request.s3_key, s3_creds)
        )
    except S3ObjectNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        logger.error(f"Erreur pré-vérification : {e}")
        raise HTTPException(status_code=502, detail=f"Lecture de l'image impossible : {e}") from e


@router.get(
    "/tasks/{task_id}",
    response_model=TaskInfo,
    summary="Obtenir le statut d'une tâche",
)
async def get_task_status(task_id: str, request: Request):
    """
    Retourne l'état actuel d'une tâche de conversion.
    Le frontend appelle ce endpoint toutes les 2-3 secondes (polling)
    pour mettre à jour la barre de progression.
    """
    return _visible_task(task_id, request)


@router.get(
    "/tasks/{task_id}/report",
    response_class=HTMLResponse,
    summary="Rapport de migration (HTML imprimable / PDF)",
)
async def task_report(task_id: str, request: Request, download: bool = False):
    """
    Génère un rapport de migration HTML autonome (imprimable en PDF par le
    navigateur) — livrable client/audit rappelant la résidence des données.
    """
    task = _visible_task(task_id, request)

    html = report_service.render_html(task)
    headers = {}
    if download:
        name = (task.image_name or task.task_id).replace("/", "_")
        headers["Content-Disposition"] = f'attachment; filename="rapport-migration-{name}.html"'
    return HTMLResponse(content=html, headers=headers)


@router.get(
    "/tasks/{task_id}/events",
    summary="Flux temps réel de l'état d'une tâche (Server-Sent Events)",
)
async def task_events(task_id: str, request: Request):
    """
    Flux SSE poussant l'avancement d'une tâche au frontend, sans polling.
    Le client se connecte via `EventSource` et reçoit un événement à chaque
    changement d'état, jusqu'à la fin (completed/failed).
    """
    _visible_task(task_id, request)

    return StreamingResponse(
        conversion_service.task_event_stream(task_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # désactive le buffering nginx
        },
    )


@router.get(
    "/tasks",
    response_model=list[TaskInfo],
    summary="Lister toutes les tâches",
)
async def list_tasks(request: Request):
    """
    Retourne les tâches des profils que la session a sélectionnés (SEC-25) :
    un opérateur ne voit pas les migrations des autres clients.
    """
    visible = visible_profiles(request)
    return [t for t in conversion_service.get_all_tasks() if (t.profile or DEFAULT_PROFILE) in visible]


@router.get(
    "/flavors",
    response_model=list[FlavorInfo],
    summary="Lister les flavors OVHcloud disponibles",
)
async def list_flavors():
    """
    Retourne les flavors Nova disponibles dans la région configurée.
    Permet au frontend de proposer un sélecteur de flavor avec
    auto-remplissage du disque et de la RAM.
    """
    if not config_store.is_configured:
        raise HTTPException(
            status_code=400,
            detail="Les credentials OVH doivent être configurées pour lister les flavors."
        )

    try:
        flavors = glance_service.list_flavors()
        return flavors
    except Exception as e:
        logger.error(f"Erreur listage flavors : {e}")
        raise HTTPException(status_code=500, detail=str(e))
