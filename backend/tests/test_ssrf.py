"""SEC-20 : aucune URL saisie par l'utilisateur ne fait joindre une adresse interne.

Réseau entièrement simulé : un faux DNS associe des noms à des adresses ;
l'envoi HTTP de requests (HTTPAdapter.send), openstack.connect et boto3.client
sont remplacés par des faux qui notent l'adresse qu'ils auraient jointe. Un
test échoue dès qu'une adresse interne apparaît.
"""

from __future__ import annotations

import io
import ipaddress
from urllib.parse import urlsplit

import pytest
import requests
from requests.adapters import HTTPAdapter

import app.services.glance_service as glance_service
import app.services.s3_service as s3_service
from app.models.schemas import OVHCredentials, S3Credentials, TaskInfo, TaskStatus
from app.services import notification_service as ns

try:  # n'existe qu'avec le correctif
    from app.services import ssrf_guard
except ImportError:  # pragma: no cover - état d'avant SEC-20
    ssrf_guard = None

DNS = {
    "hooks.slack.com": ["198.51.100.20"],
    "redirige.exemple.com": ["198.51.100.40"],
    "interne.exemple.com": ["10.1.2.3"],
    "metadata.exemple.com": ["169.254.169.254"],
    "keystone.interne.exemple.com": ["10.9.9.9"],
    "s3.interne.exemple.com": ["192.168.1.10"],
    "hooks.interne": ["10.20.0.5"],
}
REDIRECTIONS = {"198.51.100.40": "http://interne.exemple.com/admin"}
TEST_NET_2 = ipaddress.ip_network("198.51.100.0/24")  # joue le rôle d'Internet


def _resoudre(hote: str) -> list[str]:
    hote = (hote or "").strip("[]")
    try:
        ipaddress.ip_address(hote)
        return [hote]
    except ValueError:
        return DNS.get(hote, [])


def _publique(adresse: str) -> bool:
    ip = ipaddress.ip_address(adresse)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip in TEST_NET_2 or ip.is_global


class _Journal(list):
    def __init__(self):
        super().__init__()
        self.demandes: list[str] = []  # hôte passé au réseau
        self.host: list[str] = []  # en-tête Host envoyé


@pytest.fixture
def reseau(monkeypatch):
    jointes = _Journal()

    def faux_send(self, request, **kwargs):
        hote = urlsplit(request.url).hostname
        jointes.demandes.append(hote)
        jointes.host.append(request.headers.get("Host", hote))
        adresses = _resoudre(hote)
        if not adresses:
            raise requests.ConnectionError(f"{hote} : nom inconnu")
        jointes.append(adresses[0])
        reponse = requests.Response()
        reponse.request = request
        reponse.url = request.url
        reponse.raw = io.BytesIO(b"")
        reponse._content = b""
        reponse._content_consumed = True
        cible = REDIRECTIONS.get(adresses[0])
        reponse.status_code = 302 if cible else 200
        if cible:
            reponse.headers["Location"] = cible
        return reponse

    monkeypatch.setattr(HTTPAdapter, "send", faux_send)

    def faux_connect(**kwargs):
        jointes.extend(_resoudre(urlsplit(kwargs["auth_url"]).hostname))
        return object()

    def faux_boto3(service, **kwargs):
        jointes.extend(_resoudre(urlsplit(kwargs["endpoint_url"]).hostname))
        return object()

    monkeypatch.setattr(glance_service.openstack, "connect", faux_connect)
    monkeypatch.setattr(s3_service.boto3, "client", faux_boto3)
    glance_service._openstack_conn_cache.clear()
    s3_service._s3_client_cache.clear()

    if ssrf_guard is not None:
        monkeypatch.setattr(ssrf_guard, "_getaddrinfo", lambda hote, port: _resoudre(hote))
        reel = ssrf_guard.raison_refus
        monkeypatch.setattr(
            ssrf_guard, "raison_refus", lambda ip: None if ip in TEST_NET_2 else reel(ip)
        )
    ns.reset_runtime_config()
    yield jointes
    ns.reset_runtime_config()


def _aucune_adresse_interne(jointes):
    internes = [a for a in jointes if not _publique(a)]
    assert not internes, f"connexion ouverte vers une adresse interne : {internes}"


def _tache():
    return TaskInfo(task_id="t1", status=TaskStatus.COMPLETED, image_name="srv",
                    s3_key="k.vmdk", profile="p", region="gra")


# ── Webhook : envoi ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8000/api/settings/s3",
    "http://10.0.0.5/hook",
    "http://169.254.169.254/latest/meta-data/",
    "http://[::1]:8000/hook",
    "http://[::ffff:127.0.0.1]/hook",
    "https://interne.exemple.com/hook",      # nom qui résout vers du privé
    "https://metadata.exemple.com/hook",
    "https://redirige.exemple.com/hook",     # redirection vers du privé
])
def test_webhook_ne_joint_pas_le_reseau_interne(reseau, url):
    # Variable d'environnement ou configuration à chaud : même chemin d'envoi.
    ns.set_runtime_config(webhook_url=url, notify_on="all")
    resultat = ns.notify_task_finished(_tache())
    _aucune_adresse_interne(reseau)
    assert resultat["webhook"] is False


def test_webhook_public_toujours_envoye_sur_ladresse_verifiee(reseau):
    ns.set_runtime_config(webhook_url="https://hooks.slack.com/services/T/B/X", notify_on="all")
    assert ns.notify_task_finished(_tache())["webhook"] is True
    assert list(reseau) == ["198.51.100.20"]
    # Connexion sur l'adresse contrôlée (pas de DNS rebinding), nom conservé
    # pour l'en-tête Host, le SNI et le certificat.
    assert reseau.demandes == ["198.51.100.20"]
    assert reseau.host == ["hooks.slack.com"]


def test_liste_blanche_autorise_un_webhook_interne(reseau, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "ssrf_allowlist", "hooks.interne", raising=False)
    ns.set_runtime_config(webhook_url="http://hooks.interne/alertes", notify_on="all")
    assert ns.notify_task_finished(_tache())["webhook"] is True
    assert list(reseau) == ["10.20.0.5"]


# ── auth_url Keystone et endpoint_url S3 : utilisation ───────────────────────
@pytest.mark.parametrize("auth_url", [
    "https://keystone.interne.exemple.com/v3",   # nom qui résout vers du privé
    "https://metadata.exemple.com/v3",
])
def test_auth_url_interne_refusee_avant_envoi_du_mot_de_passe(reseau, auth_url):
    creds = OVHCredentials.model_construct(
        auth_url=auth_url, project_id="p", username="u", password="secret",
        region="GRA11", user_domain_name="Default",
    )
    with pytest.raises(ValueError, match="destination refusée"):
        glance_service._get_openstack_connection(creds)
    _aucune_adresse_interne(reseau)


def test_endpoint_s3_interne_refuse(reseau):
    creds = S3Credentials.model_construct(
        access_key="AK", secret_key="SK", region="gra", bucket_name="b",
        endpoint_url="https://s3.interne.exemple.com",
    )
    with pytest.raises(ValueError, match="destination refusée"):
        s3_service._get_s3_client(creds)
    _aucune_adresse_interne(reseau)


def test_endpoints_ovh_par_defaut_toujours_acceptes(reseau):
    s3_service._get_s3_client(S3Credentials(access_key="AK", secret_key="SK", bucket_name="b"))
    glance_service._get_openstack_connection(
        OVHCredentials(project_id="p", username="u", password="x")
    )


# ── Saisie : refus explicite (422) ───────────────────────────────────────────
@pytest.mark.parametrize(("chemin", "corps", "message"), [
    ("/api/settings/notifications",
     {"webhook_url": "http://127.0.0.1:8000/", "notify_on": "all", "email_to": []}, "boucle locale"),
    ("/api/settings/notifications",
     {"webhook_url": "http://169.254.169.254/", "notify_on": "all", "email_to": []}, "lien-local"),
    ("/api/settings/notifications",
     {"webhook_url": "http://[::1]/", "notify_on": "all", "email_to": []}, "boucle locale"),
    ("/api/settings/ovh",
     {"auth_url": "http://169.254.169.254/v3", "project_id": "p", "username": "u",
      "password": "x"}, "lien-local"),
    ("/api/settings/ovh",
     {"auth_url": "file:///etc/passwd", "project_id": "p", "username": "u",
      "password": "x"}, "http:// et https://"),
    ("/api/settings/s3",
     {"access_key": "a", "secret_key": "s", "bucket_name": "b",
      "endpoint_url": "https://10.0.0.5"}, "réseau privé"),
])
def test_url_interne_refusee_a_la_saisie(client, chemin, corps, message):
    reponse = client.post(chemin, json=corps)
    assert reponse.status_code == 422, reponse.text
    assert message in reponse.text
