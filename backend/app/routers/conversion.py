"""
Router Conversion — Déclenche et supervise les tâches de conversion.
Utilise asyncio.create_task() pour lancer les conversions en arrière-plan
sans bloquer l'API (pas de timeout HTTP).
"""

import asyncio
import logging
from fastapi import APIRouter, HTTPException

from app.config import config_store
from app.models.schemas import ConversionRequest, TaskInfo, FlavorInfo
from app.services import conversion_service, glance_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/conversion", tags=["Conversion"])


@router.post(
    "/start",
    response_model=TaskInfo,
    summary="Lancer une conversion VMDK → QCOW2 + import Glance",
)
async def start_conversion(request: ConversionRequest):
    """
    Crée une tâche de conversion et la lance en arrière-plan.
    Retourne immédiatement les informations de la tâche (task_id)
    pour permettre au frontend de suivre la progression via polling.
    """
    # Vérifier que les credentials sont configurées
    if not config_store.is_configured:
        raise HTTPException(
            status_code=400,
            detail="Les credentials S3 et OVH doivent être configurées "
                   "avant de lancer une conversion."
        )

    try:
        # Créer la tâche (état PENDING)
        task = conversion_service.create_conversion_task(
            s3_key=request.s3_key,
            image_name=request.image_name,
            min_disk_gb=request.min_disk_gb,
            min_ram_mb=request.min_ram_mb,
            disk_bus=request.disk_bus,
            os_type=request.os_type,
        )

        # Lancer le pipeline en arrière-plan (non-bloquant)
        asyncio.create_task(
            conversion_service.run_conversion_pipeline(
                task_id=task.task_id,
                s3_key=request.s3_key,
                image_name=request.image_name,
                min_disk_gb=request.min_disk_gb,
                min_ram_mb=request.min_ram_mb,
                disk_bus=request.disk_bus,
                os_type=request.os_type,
            )
        )

        logger.info(f"Tâche {task.task_id} lancée en arrière-plan")
        return task

    except Exception as e:
        logger.error(f"Erreur au lancement de la conversion : {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get(
    "/tasks/{task_id}",
    response_model=TaskInfo,
    summary="Obtenir le statut d'une tâche",
)
async def get_task_status(task_id: str):
    """
    Retourne l'état actuel d'une tâche de conversion.
    Le frontend appelle ce endpoint toutes les 2-3 secondes (polling)
    pour mettre à jour la barre de progression.
    """
    task = conversion_service.get_task(task_id)
    if task is None:
        raise HTTPException(
            status_code=404,
            detail=f"Tâche '{task_id}' introuvable."
        )
    return task


@router.get(
    "/tasks",
    response_model=list[TaskInfo],
    summary="Lister toutes les tâches",
)
async def list_tasks():
    """Retourne la liste de toutes les tâches de conversion."""
    return conversion_service.get_all_tasks()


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
