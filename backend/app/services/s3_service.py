"""
Service S3 — Génération d'URLs pré-signées, multipart upload, téléchargement.
Utilise boto3 pour interagir avec OVHcloud Object Storage (API S3-compatible).
Le choix des URLs pré-signées permet au navigateur d'uploader directement
vers le stockage objet sans transiter par le backend, ce qui est critique
pour les fichiers volumineux (>50 Go).

Endpoints OVHcloud S3 :
  - https://s3.gra.io.cloud.ovh.net  (Gravelines)
  - https://s3.sbg.io.cloud.ovh.net  (Strasbourg)
  - https://s3.rbx.io.cloud.ovh.net  (Roubaix)
  - https://s3.eu-west-par.io.cloud.ovh.net  (Paris)
"""

import logging
import math
import threading

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError, ConnectionClosedError, EndpointConnectionError
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import MULTIPART_CHUNK_SIZE, PRESIGNED_URL_EXPIRY, config_store, settings
from app.models.schemas import SUPPORTED_DISK_EXTENSIONS, S3Credentials
from app.services import ssrf_guard

logger = logging.getLogger(__name__)

# Erreurs réseau transitoires sur lesquelles re-tenter (backoff exponentiel).
_TRANSIENT_S3_ERRORS = (EndpointConnectionError, ConnectionClosedError, ConnectionError)

# Décorateur de retry réutilisable : 3 tentatives, backoff 1s→4s.
transient_retry = retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=4),
    retry=retry_if_exception_type(_TRANSIENT_S3_ERRORS),
    before_sleep=before_sleep_log(logger, logging.WARNING),
)


class S3ObjectNotFoundError(Exception):
    """Raised when an S3 object does not exist."""
    def __init__(self, bucket: str, key: str):
        self.bucket = bucket
        self.key = key
        super().__init__(
            f"Fichier '{key}' introuvable dans le bucket '{bucket}'. "
            f"Vérifiez que le fichier a été uploadé avec succès."
        )


# Mapping des régions OVH vers les endpoints S3
OVH_S3_ENDPOINTS = {
    "gra": "https://s3.gra.io.cloud.ovh.net",
    "sbg": "https://s3.sbg.io.cloud.ovh.net",
    "rbx": "https://s3.rbx.io.cloud.ovh.net",
    "eu-west-par": "https://s3.eu-west-par.io.cloud.ovh.net",
}


def _get_endpoint_url(creds: S3Credentials) -> str:
    """
    Résout l'endpoint S3 OVHcloud à partir de la région.
    Si un endpoint personnalisé est fourni, il est utilisé en priorité.
    """
    if creds.endpoint_url and creds.endpoint_url.startswith("https://"):
        return creds.endpoint_url
    region = creds.region.lower()
    return OVH_S3_ENDPOINTS.get(region, OVH_S3_ENDPOINTS["gra"])


# Cache des clients boto3, indexé par signature de credentials : recréer un
# client à chaque appel est coûteux (nouvelle session). Un dict (plutôt qu'un
# unique emplacement) évite que des migrations concurrentes de profils
# différents ne se délogent mutuellement le client en cache. Protégé par un
# verrou car construit depuis plusieurs threads (run_in_executor).
_s3_client_cache: dict = {}
_s3_client_lock = threading.Lock()


def _s3_signature(creds: S3Credentials) -> tuple:
    """Signature des credentials déterminant la validité du client en cache."""
    return (creds.access_key, creds.secret_key, creds.region, _get_endpoint_url(creds))


def _resolve_s3_creds(creds: S3Credentials | None) -> S3Credentials:
    """Retourne les credentials fournies, sinon celles du profil actif."""
    resolved = creds if creds is not None else config_store.s3
    if resolved is None:
        raise ValueError("Les credentials OVH Object Storage ne sont pas configurées.")
    return resolved


def _get_s3_client(creds: S3Credentials | None = None):
    """
    Retourne un client boto3 S3 configuré pour OVHcloud Object Storage.

    Le client est mémoïsé par signature de credentials et réutilisé tant que
    celles-ci ne changent pas. Passer `creds` explicitement (snapshot d'une
    tâche) garantit qu'une migration reste liée au bon client même si le profil
    actif change en cours de route. Sinon, le profil actif est utilisé.

    Lève une ValueError si aucune credential n'est disponible.
    """
    resolved = _resolve_s3_creds(creds)
    signature = _s3_signature(resolved)

    with _s3_client_lock:
        client = _s3_client_cache.get(signature)
        if client is not None:
            return client

        endpoint_url = _get_endpoint_url(resolved)
        if endpoint_url not in OVH_S3_ENDPOINTS.values():
            # SEC-20 : endpoint saisi par l'utilisateur ; résolu et refusé s'il
            # vise une adresse interne (DestinationInterdite est une ValueError).
            ssrf_guard.verifier_url(endpoint_url)
        logger.info(f"Connexion S3 OVHcloud : {endpoint_url}")
        client = boto3.client(
            "s3",
            aws_access_key_id=resolved.access_key,
            aws_secret_access_key=resolved.secret_key,
            endpoint_url=endpoint_url,
            region_name=resolved.region,
            config=BotoConfig(signature_version="s3v4"),
        )
        _s3_client_cache[signature] = client
        return client


def generate_presigned_put_url(filename: str, content_type: str = "application/octet-stream") -> dict:
    """
    Génère une URL pré-signée PUT pour un upload direct depuis le navigateur.
    Adaptée aux fichiers de petite taille (< 5 Go).

    Returns:
        dict avec upload_url, s3_key, method
    """
    client = _get_s3_client()
    bucket = config_store.s3.bucket_name
    s3_key = f"vmdk-uploads/{filename}"

    try:
        url = client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": bucket,
                "Key": s3_key,
                "ContentType": content_type,
            },
            ExpiresIn=PRESIGNED_URL_EXPIRY,
        )
        logger.info(f"URL pré-signée PUT générée pour ovh-s3://{bucket}/{s3_key}")
        return {"upload_url": url, "s3_key": s3_key, "method": "PUT"}

    except ClientError as e:
        logger.error(f"Erreur lors de la génération de l'URL pré-signée OVH : {e}")
        raise


def initiate_multipart_upload(filename: str, file_size: int) -> dict:
    """
    Initialise un upload multipart S3 et génère des URLs pré-signées
    pour chaque partie. Indispensable pour les fichiers > 5 Go.

    Args:
        filename: Nom du fichier disque (.vmdk / .qcow2)
        file_size: Taille totale en octets

    Returns:
        dict avec upload_id, s3_key, part_urls
    """
    client = _get_s3_client()
    bucket = config_store.s3.bucket_name
    s3_key = f"vmdk-uploads/{filename}"

    try:
        # Étape 1 : Initialiser le multipart upload
        response = client.create_multipart_upload(
            Bucket=bucket,
            Key=s3_key,
            ContentType="application/octet-stream",
        )
        upload_id = response["UploadId"]
        logger.info(f"Multipart upload initié : {upload_id} pour {s3_key}")

        # Étape 2 : Calculer le nombre de parties
        num_parts = math.ceil(file_size / MULTIPART_CHUNK_SIZE)
        logger.info(f"Fichier de {file_size} octets → {num_parts} parties de {MULTIPART_CHUNK_SIZE} octets")

        # Étape 3 : Générer une URL pré-signée pour chaque partie
        part_urls = generate_part_urls(s3_key, upload_id, num_parts)

        return {
            "upload_id": upload_id,
            "s3_key": s3_key,
            "part_urls": part_urls,
        }

    except ClientError as e:
        logger.error(f"Erreur multipart init : {e}")
        raise


def generate_part_urls(s3_key: str, upload_id: str, num_parts: int) -> list[str]:
    """
    (Re)génère les URLs pré-signées des parties d'un upload multipart existant.

    Utile pour rafraîchir des URLs expirées au cours d'un très gros transfert
    (au-delà de `PRESIGNED_URL_EXPIRY`), sans réinitialiser l'upload.
    """
    client = _get_s3_client()
    bucket = config_store.s3.bucket_name

    part_urls = []
    for part_number in range(1, num_parts + 1):
        url = client.generate_presigned_url(
            "upload_part",
            Params={
                "Bucket": bucket,
                "Key": s3_key,
                "UploadId": upload_id,
                "PartNumber": part_number,
            },
            ExpiresIn=PRESIGNED_URL_EXPIRY,
        )
        part_urls.append(url)
    return part_urls


def complete_multipart_upload(s3_key: str, upload_id: str, parts: list[dict]) -> dict:
    """
    Finalise un upload multipart en combinant toutes les parties.

    Args:
        s3_key: Clé de l'objet dans S3
        upload_id: ID de l'upload multipart
        parts: Liste de {"PartNumber": int, "ETag": str}
    """
    client = _get_s3_client()
    bucket = config_store.s3.bucket_name

    try:
        response = client.complete_multipart_upload(
            Bucket=bucket,
            Key=s3_key,
            UploadId=upload_id,
            MultipartUpload={"Parts": parts},
        )
        logger.info(f"Multipart upload finalisé pour {s3_key}")
        return {"location": response.get("Location", ""), "s3_key": s3_key}

    except ClientError as e:
        logger.error(f"Erreur finalisation multipart : {e}")
        # Tenter d'annuler l'upload multipart en cas d'échec
        try:
            client.abort_multipart_upload(
                Bucket=bucket, Key=s3_key, UploadId=upload_id
            )
        except Exception:
            pass
        raise


def abort_multipart_upload(s3_key: str, upload_id: str):
    """Annule un upload multipart (nettoyage en cas d'erreur côté client)."""
    client = _get_s3_client()
    bucket = config_store.s3.bucket_name
    try:
        client.abort_multipart_upload(
            Bucket=bucket, Key=s3_key, UploadId=upload_id
        )
        logger.info(f"Multipart upload annulé : {upload_id}")
    except ClientError as e:
        logger.warning(f"Erreur lors de l'annulation multipart : {e}")


@transient_retry
def check_object_exists(s3_key: str, creds: S3Credentials | None = None) -> dict:
    """
    Vérifie qu'un objet existe dans S3 et retourne ses métadonnées.
    Re-tenté automatiquement en cas d'erreur réseau transitoire.

    Args:
        s3_key: Clé de l'objet S3.
        creds: Credentials à utiliser (snapshot de tâche) ; profil actif si None.

    Returns:
        dict avec ContentLength, ContentType, etc. (réponse head_object)

    Raises:
        S3ObjectNotFoundError: Si l'objet n'existe pas
    """
    resolved = _resolve_s3_creds(creds)
    client = _get_s3_client(resolved)
    bucket = resolved.bucket_name

    try:
        return client.head_object(Bucket=bucket, Key=s3_key)
    except ClientError as e:
        if e.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            raise S3ObjectNotFoundError(bucket, s3_key) from e
        raise


def download_from_s3(s3_key: str, local_path: str, progress_callback=None,
                     creds: S3Credentials | None = None, total_size: int | None = None):
    """
    Télécharge un fichier S3 vers le système de fichiers local.
    Utilisé par le service de conversion pour récupérer l'image source.

    Args:
        s3_key: Clé de l'objet S3
        local_path: Chemin de destination local
        progress_callback: Fonction optionnelle appelée avec (bytes_transferred)
        creds: Credentials à utiliser (snapshot de tâche) ; profil actif si None.
        total_size: Taille connue (octets). Si fournie, évite un head_object
            redondant (l'appelant l'a déjà obtenue).
    """
    resolved = _resolve_s3_creds(creds)
    client = _get_s3_client(resolved)
    bucket = resolved.bucket_name

    try:
        # Récupérer la taille (pour la progression) si l'appelant ne l'a pas déjà.
        if total_size is None:
            head = check_object_exists(s3_key, creds=resolved)
            total_size = head["ContentLength"]
        logger.info(f"Téléchargement de ovh-s3://{bucket}/{s3_key} ({total_size} octets)")

        # Callback pour boto3 (reçoit le nombre d'octets transférés)
        callback = None
        if progress_callback:
            # boto3 télécharge par plages en parallèle : le callback est appelé
            # depuis plusieurs threads, le cumul doit être protégé par un verrou.
            transferred = {"bytes": 0}
            lock = threading.Lock()

            def _callback(chunk_size):
                with lock:
                    transferred["bytes"] += chunk_size
                    done = transferred["bytes"]
                progress_callback(done, total_size)

            callback = _callback

        client.download_file(
            Bucket=bucket,
            Key=s3_key,
            Filename=local_path,
            Callback=callback,
        )
        logger.info(f"Téléchargement terminé : {local_path}")
        return total_size

    except S3ObjectNotFoundError:
        logger.error(f"Objet S3 introuvable : {s3_key}")
        raise
    except ClientError as e:
        logger.error(f"Erreur de téléchargement S3 : {e}")
        raise


@transient_retry
def list_buckets(creds: S3Credentials | None = None) -> list[str]:
    """
    Liste les noms des buckets accessibles avec ces credentials.

    Retourne une liste vide si le compte n'a pas le droit `ListBuckets`
    (l'appelant retombe alors sur le bucket configuré).
    """
    client = _get_s3_client(_resolve_s3_creds(creds))
    try:
        return sorted(b["Name"] for b in client.list_buckets().get("Buckets", []))
    except ClientError as e:
        logger.warning(f"ListBuckets refusé : {e}")
        return []


@transient_retry
def list_objects_page(
    creds: S3Credentials,
    prefix: str = "",
    delimiter: str | None = "/",
    continuation_token: str | None = None,
    max_keys: int = 1000,
) -> dict:
    """
    Lit une page de `list_objects_v2` dans le bucket ciblé par `creds`.

    Args:
        creds: credentials (bucket_name = bucket à lister).
        prefix: préfixe (dossier) à lister.
        delimiter: "/" pour regrouper en dossiers ; None pour une liste récursive.
        continuation_token: jeton de page renvoyé par l'appel précédent.
        max_keys: taille de page (1-1000).

    Returns:
        dict {objects: [{key, size, last_modified}], folders: [str], next_token}.
    """
    client = _get_s3_client(creds)
    params = {"Bucket": creds.bucket_name, "Prefix": prefix, "MaxKeys": max(1, min(max_keys, 1000))}
    if delimiter:
        params["Delimiter"] = delimiter
    if continuation_token:
        params["ContinuationToken"] = continuation_token
    page = client.list_objects_v2(**params)
    return {
        "objects": [
            {"key": o["Key"], "size": o["Size"], "last_modified": o["LastModified"].isoformat()}
            for o in page.get("Contents", [])
        ],
        "folders": [p["Prefix"] for p in page.get("CommonPrefixes", [])],
        "next_token": page.get("NextContinuationToken") if page.get("IsTruncated") else None,
    }


@transient_retry
def read_object_head(s3_key: str, length: int, creds: S3Credentials | None = None) -> bytes:
    """
    Lit les `length` premiers octets d'un objet (requête HTTP Range).

    Utilisé au pré-vol pour valider la signature et l'en-tête du disque AVANT
    d'en télécharger l'intégralité (plusieurs centaines de Go potentiellement).

    Args:
        s3_key: Clé de l'objet S3.
        length: Nombre d'octets à lire (> 0).
        creds: Credentials à utiliser (snapshot de tâche) ; profil actif si None.

    Returns:
        Les octets lus (moins de `length` si l'objet est plus petit).

    Raises:
        S3ObjectNotFoundError: Si l'objet n'existe pas.
    """
    resolved = _resolve_s3_creds(creds)
    client = _get_s3_client(resolved)
    bucket = resolved.bucket_name
    try:
        response = client.get_object(Bucket=bucket, Key=s3_key, Range=f"bytes=0-{length - 1}")
        return response["Body"].read(length)
    except ClientError as e:
        if e.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            raise S3ObjectNotFoundError(bucket, s3_key) from e
        raise


@transient_retry
def list_vmdk_objects() -> list[dict]:
    """
    Liste les images disque (.vmdk / .qcow2) présentes dans le bucket S3.
    Paginé : ne tronque pas silencieusement au-delà de 1000 objets.

    Le nom historique est conservé pour compatibilité (préfixe `vmdk-uploads/`
    inchangé afin de retrouver les objets déjà uploadés).
    """
    client = _get_s3_client()
    bucket = config_store.s3.bucket_name

    try:
        objects = []
        paginator = client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix="vmdk-uploads/"):
            for obj in page.get("Contents", []):
                if obj["Key"].lower().endswith(tuple(SUPPORTED_DISK_EXTENSIONS)):
                    objects.append({
                        "key": obj["Key"],
                        "size": obj["Size"],
                        "last_modified": obj["LastModified"].isoformat(),
                    })
        return objects

    except ClientError as e:
        logger.error(f"Erreur listage S3 : {e}")
        raise


def delete_s3_object(s3_key: str):
    """Supprime un objet du bucket S3 (nettoyage post-conversion)."""
    client = _get_s3_client()
    bucket = config_store.s3.bucket_name
    try:
        client.delete_object(Bucket=bucket, Key=s3_key)
        logger.info(f"Objet S3 supprimé : {s3_key}")
    except ClientError as e:
        logger.warning(f"Erreur suppression S3 : {e}")


def cleanup_orphan_multipart_uploads(older_than_hours: int = 24) -> dict:
    """
    Annule les uploads multipart inachevés plus anciens que `older_than_hours`.
    Un upload multipart abandonné laisse des parties **facturées** dans le bucket ;
    ce nettoyage libère l'espace et réduit les coûts.

    Returns:
        dict avec le nombre d'uploads inspectés et annulés.
    """
    from datetime import datetime, timedelta, timezone

    client = _get_s3_client()
    bucket = config_store.s3.bucket_name
    cutoff = datetime.now(timezone.utc) - timedelta(hours=older_than_hours)

    inspected, aborted = 0, 0
    try:
        # Paginé : un bucket avec > 1000 uploads orphelins était tronqué,
        # laissant l'excédent non annulé (et donc facturé).
        paginator = client.get_paginator("list_multipart_uploads")
        uploads = (
            upload
            for page in paginator.paginate(Bucket=bucket)
            for upload in page.get("Uploads", [])
        )
        for upload in uploads:
            inspected += 1
            initiated = upload.get("Initiated")
            # Normaliser en aware-datetime pour la comparaison
            if initiated is not None and initiated.tzinfo is None:
                initiated = initiated.replace(tzinfo=timezone.utc)
            if initiated is not None and initiated > cutoff:
                continue  # Trop récent, possiblement encore en cours
            try:
                client.abort_multipart_upload(
                    Bucket=bucket, Key=upload["Key"], UploadId=upload["UploadId"]
                )
                aborted += 1
                logger.info(
                    f"Upload multipart orphelin annulé : {upload['Key']} "
                    f"({upload['UploadId']})"
                )
            except ClientError as e:
                logger.warning(f"Échec annulation upload orphelin : {e}")

        return {"inspected": inspected, "aborted": aborted}

    except ClientError as e:
        logger.error(f"Erreur listage des uploads multipart : {e}")
        raise


def configure_bucket_cors():
    """
    Configure le CORS sur le bucket OVH Object Storage pour autoriser
    les uploads directs depuis le navigateur (pre-signed URL PUT).
    Doit être appelé après la configuration des credentials.
    """
    client = _get_s3_client()
    bucket = config_store.s3.bucket_name

    # Restreint aux origines du frontend (configurables via CORS_ORIGINS)
    # plutôt qu'un wildcard "*", pour limiter la surface d'attaque.
    cors_config = {
        "CORSRules": [
            {
                "AllowedOrigins": settings.cors_origins,
                "AllowedMethods": ["GET", "PUT", "POST", "DELETE", "HEAD"],
                "AllowedHeaders": ["*"],
                "ExposeHeaders": ["ETag", "x-amz-request-id"],
                "MaxAgeSeconds": 3600,
            }
        ]
    }

    try:
        client.put_bucket_cors(
            Bucket=bucket,
            CORSConfiguration=cors_config,
        )
        logger.info(f"CORS configuré sur le bucket {bucket}")
        return True
    except ClientError as e:
        logger.warning(f"Impossible de configurer le CORS sur le bucket : {e}")
        return False


def test_s3_connection() -> bool:
    """Teste la connectivité OVHcloud Object Storage et configure le CORS."""
    try:
        client = _get_s3_client()
        client.list_objects_v2(
            Bucket=config_store.s3.bucket_name, MaxKeys=1
        )
        # Configurer automatiquement le CORS pour les uploads directs
        configure_bucket_cors()
        return True
    except Exception as e:
        logger.error(f"Test connexion OVH Object Storage échoué : {e}")
        return False
