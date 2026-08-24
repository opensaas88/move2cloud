"""
Service Glance — Import d'images vers OVHcloud Public Cloud.
Utilise openstacksdk pour s'authentifier via Keystone v3 et créer
des images dans Glance avec les propriétés recommandées par OVH.

Propriétés critiques pour OVH :
  - hw_disk_bus: scsi        → Bus disque performant
  - hw_scsi_model: virtio-scsi → Pilote paravirtualisé
  - disk_format: qcow2       → Format natif QEMU/KVM
  - container_format: bare   → Pas de conteneur supplémentaire
"""

import logging
import os
import threading

import openstack
import requests
from openstack.exceptions import SDKException
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import config_store
from app.models.schemas import OVHCredentials

logger = logging.getLogger(__name__)

# Erreurs réseau transitoires sur lesquelles re-tenter (backoff exponentiel).
_TRANSIENT_ERRORS = (
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
)

# Décorateur de retry réutilisable pour les appels en lecture (idempotents).
transient_retry = retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=4),
    retry=retry_if_exception_type(_TRANSIENT_ERRORS),
    before_sleep=before_sleep_log(logger, logging.WARNING),
)


# Cache des connexions OpenStack, indexé par signature de credentials : éviter
# de ré-authentifier (Keystone) à chaque appel. Un dict (plutôt qu'un unique
# emplacement) évite que des migrations concurrentes de profils différents ne se
# délogent mutuellement la connexion. Protégé par un verrou (construction depuis
# plusieurs threads via run_in_executor).
_openstack_conn_cache: dict = {}
_openstack_conn_lock = threading.Lock()


def _ovh_signature(creds: OVHCredentials) -> tuple:
    """Signature des credentials déterminant la validité de la connexion en cache."""
    return (
        creds.auth_url, creds.project_id, creds.username,
        creds.password, creds.user_domain_name, creds.region,
    )


def _get_openstack_connection(creds: OVHCredentials | None = None):
    """
    Retourne une connexion OpenStack à partir des credentials OVH.

    La connexion est mémoïsée par signature de credentials et réutilisée tant
    qu'elles ne changent pas (le token Keystone est rafraîchi automatiquement par
    le SDK). Passer `creds` explicitement (snapshot d'une tâche) garantit qu'une
    migration reste liée au bon projet même si le profil actif change en cours de
    route. Sinon, le profil actif est utilisé.
    """
    resolved = creds if creds is not None else config_store.ovh
    if resolved is None:
        raise ValueError("Les credentials OVH ne sont pas configurées.")

    signature = _ovh_signature(resolved)
    with _openstack_conn_lock:
        conn = _openstack_conn_cache.get(signature)
        if conn is not None:
            return conn

        try:
            conn = openstack.connect(
                auth_url=resolved.auth_url,
                project_id=resolved.project_id,
                username=resolved.username,
                password=resolved.password,
                user_domain_name=resolved.user_domain_name,
                region_name=resolved.region,
                # Désactiver la découverte automatique des services
                # pour éviter les timeouts sur certains endpoints OVH
                identity_api_version="3",
            )
            logger.info(f"Connexion OpenStack établie (région: {resolved.region})")
            _openstack_conn_cache[signature] = conn
            return conn

        except SDKException as e:
            logger.error(f"Erreur connexion OpenStack : {e}")
            raise


def upload_to_glance(
    qcow2_path: str,
    image_name: str,
    min_disk_gb: int = 0,
    min_ram_mb: int = 0,
    disk_bus: str = "scsi",
    os_type: str = "linux",
    progress_callback=None,
    creds: OVHCredentials | None = None,
) -> str:
    """
    Crée une image dans Glance et upload le fichier QCOW2.

    Args:
        qcow2_path: Chemin local du fichier QCOW2
        image_name: Nom de l'image dans Glance
        min_disk_gb: Taille minimale du disque (Go)
        min_ram_mb: RAM minimale (Mo)
        disk_bus: Bus disque (ide ou scsi)
        progress_callback: Fonction optionnelle (bytes_sent, total)
        creds: Credentials OVH à utiliser (snapshot de tâche) ; profil actif si None.

    Returns:
        L'ID de l'image Glance créée
    """
    conn = _get_openstack_connection(creds)

    try:
        # Étape 1 : Créer l'entrée image dans Glance (sans données)
        logger.info(f"Création de l'image Glance : {image_name}")

        image_attrs = {
            "name": image_name,
            "disk_format": "qcow2",
            "container_format": "bare",
            "min_disk": min_disk_gb,
            "min_ram": min_ram_mb,
            "visibility": "private",
        }

        image = conn.image.create_image(**image_attrs)
        image_id = image.id
        logger.info(f"Image Glance créée avec l'ID : {image_id}")

        # Étape 1b : Appliquer les propriétés matérielles OVHcloud
        # - hw_disk_bus : scsi (recommandé OVH) ou ide (legacy)
        # - hw_vif_model : virtio pour la performance réseau KVM
        # - os_type : linux ou windows (affecte le boot et les drivers)
        # - hw_qemu_guest_agent : active le monitoring OVHcloud
        hw_props = {
            "hw_disk_bus": disk_bus,
            "hw_vif_model": "virtio",
            "hw_qemu_guest_agent": "yes",
            "os_type": os_type,
        }
        if disk_bus == "scsi":
            hw_props["hw_scsi_model"] = "virtio-scsi"

        conn.image.update_image(image_id, **hw_props)
        logger.info(f"Propriétés Glance OVHcloud appliquées : {hw_props}")

        # Étape 2 : Récupérer l'objet image complet puis uploader les données
        # CONTOURNEMENT : upload_image() du SDK valide disk_format/container_format
        # en interne mais ne les lit pas correctement depuis l'objet Image dans
        # certaines versions d'openstacksdk. On utilise l'API REST directement.
        image = conn.image.get_image(image_id)
        logger.info(
            f"Upload du fichier QCOW2 vers Glance ({qcow2_path}) — "
            f"disk_format={image.disk_format}, container_format={image.container_format}"
        )

        # Upload direct via l'API REST Glance (PUT /v2/images/{id}/file)
        # get_endpoint() peut retourner une URL avec ou sans /v2
        endpoint = conn.image.get_endpoint()
        # Normaliser : retirer le /v2 ou /v1 trailing s'il existe
        endpoint_base = endpoint.rstrip("/")
        if endpoint_base.endswith("/v2"):
            endpoint_base = endpoint_base[:-3]
        elif endpoint_base.endswith("/v1"):
            endpoint_base = endpoint_base[:-3]

        upload_url = f"{endpoint_base}/v2/images/{image_id}/file"
        token = conn.auth_token

        file_size = os.path.getsize(qcow2_path)
        logger.info(f"Endpoint Glance brut : {endpoint}")
        logger.info(f"Upload REST vers {upload_url} ({file_size} octets)")

        with open(qcow2_path, "rb") as f:
            resp = requests.put(
                upload_url,
                headers={
                    "X-Auth-Token": token,
                    "Content-Type": "application/octet-stream",
                },
                data=f,
                timeout=7200,  # 2h max pour les gros fichiers
            )

        if resp.status_code not in (200, 204):
            raise RuntimeError(
                f"Upload Glance échoué (HTTP {resp.status_code}): {resp.text}"
            )

        logger.info(f"Upload REST terminé (HTTP {resp.status_code})")

        # Étape 3 : Vérifier que l'image est active
        updated_image = conn.image.get_image(image_id)
        logger.info(
            f"Image Glance {image_id} — statut : {updated_image.status}, "
            f"taille : {updated_image.size} octets"
        )

        if updated_image.status != "active":
            logger.warning(
                f"L'image n'est pas encore active (statut: {updated_image.status}). "
                "Elle sera disponible après traitement par Glance."
            )

        return image_id

    except Exception as e:
        logger.error(f"Erreur upload Glance : {e}")
        # Tenter de supprimer l'image partielle en cas d'échec
        try:
            if "image_id" in locals():
                conn.image.delete_image(image_id)
                logger.info(f"Image partielle {image_id} supprimée")
        except Exception:
            pass
        raise


def test_ovh_connection() -> bool:
    """Teste la connectivité OpenStack en récupérant le token."""
    try:
        conn = _get_openstack_connection()
        # Tenter de lister les images pour valider l'authentification
        images = list(conn.image.images(limit=1))
        logger.info(f"Connexion OVH OK — {len(images)} image(s) trouvée(s)")
        return True

    except Exception as e:
        logger.error(f"Test connexion OVH échoué : {e}")
        return False


@transient_retry
def list_glance_images() -> list[dict]:
    """Liste les images disponibles dans Glance pour ce projet."""
    conn = _get_openstack_connection()
    try:
        images = []
        for img in conn.image.images():
            images.append({
                "id": img.id,
                "name": img.name,
                "status": img.status,
                "size": img.size,
                "disk_format": img.disk_format,
                "created_at": img.created_at,
            })
        return images

    except SDKException as e:
        logger.error(f"Erreur listage images Glance : {e}")
        raise


@transient_retry
def list_flavors() -> list[dict]:
    """
    Liste les flavors disponibles dans la région OVH configurée.
    Utilise l'API Nova Compute via openstacksdk.
    """
    conn = _get_openstack_connection()
    try:
        flavors = []
        for flavor in conn.compute.flavors(details=True):
            if flavor.disk == 0:
                continue
            flavors.append({
                "id": flavor.id,
                "name": flavor.name,
                "vcpus": flavor.vcpus,
                "ram_mb": flavor.ram,
                "disk_gb": flavor.disk,
                "is_public": flavor.is_public,
            })
        flavors.sort(key=lambda f: (f["disk_gb"], f["ram_mb"]))
        logger.info(f"{len(flavors)} flavors récupérés depuis Nova")
        return flavors

    except SDKException as e:
        logger.error(f"Erreur listage flavors Nova : {e}")
        raise
