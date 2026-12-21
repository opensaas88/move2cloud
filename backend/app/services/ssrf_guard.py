"""Garde contre les requêtes forgées côté serveur (SSRF, SEC-20).

Trois URL saisies par l'utilisateur sont appelées par le serveur : le webhook
de notification, l'``auth_url`` Keystone (qui reçoit le mot de passe
OpenStack) et l'``endpoint_url`` S3. Sans contrôle, elles peuvent viser
``127.0.0.1``, le réseau interne ou les métadonnées cloud ``169.254.169.254``,
directement, par un nom qui y résout, ou par une redirection.

- ``valider_url`` : contrôle à la saisie (schéma http/https, pas
  d'identifiants, pas d'IP interne littérale ni de localhost).
- ``verifier_url`` : résolution puis refus de toute adresse non publique ;
  appelé avant de confier une URL à boto3 ou à openstacksdk.
- ``session_gardee`` : session ``requests`` qui résout, vérifie, puis se
  connecte à l'adresse vérifiée (le nom reste utilisé pour le SNI et le
  certificat) ; utilisée pour le webhook, sans suivre de redirection.

Exceptions légitimes : variable ``SSRF_ALLOWLIST`` (noms exacts, suffixes
``*.exemple.fr``, adresses ou réseaux CIDR, séparés par des virgules).
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter

CONSEIL = (
    "si cette destination interne est légitime, ajoutez son nom ou son réseau à "
    "la variable SSRF_ALLOWLIST (par exemple SSRF_ALLOWLIST=keystone.interne,10.20.0.0/16)"
)

#: Préfixe NAT64 bien connu (RFC 6052) : 64:ff9b::a9fe:a9fe joint 169.254.169.254.
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class DestinationInterdite(ValueError):
    """URL refusée : schéma, hôte ou adresse non publique. Le message dit quoi faire."""


def _effective(ip):
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return ip.ipv4_mapped
        if ip in _NAT64:
            return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip


def raison_refus(ip) -> str | None:
    """Pourquoi l'adresse est refusée, ou ``None`` si elle est publique.

    >>> raison_refus(ipaddress.ip_address("169.254.169.254"))
    'lien-local'
    """
    ip = _effective(ip)
    if ip.is_loopback:
        return "boucle locale"
    if ip.is_link_local:
        return "lien-local"
    if ip.is_multicast:
        return "multicast"
    if ip.is_private:
        return "réseau privé"
    if ip.is_unspecified or ip.is_reserved or not ip.is_global:
        return "plage réservée"
    return None


class ListeBlanche:
    """Destinations internes autorisées (``SSRF_ALLOWLIST``)."""

    def __init__(self, brut: str | None) -> None:
        self.noms: set[str] = set()
        self.suffixes: list[str] = []
        self.reseaux = []
        for entree in (e.strip().lower().rstrip(".") for e in (brut or "").split(",")):
            if not entree:
                continue
            try:
                self.reseaux.append(ipaddress.ip_network(entree, strict=False))
            except ValueError:
                if entree.startswith("*."):
                    self.suffixes.append(entree[1:])
                else:
                    self.noms.add(entree)

    def autorise_nom(self, hote: str) -> bool:
        hote = hote.lower().rstrip(".")
        return hote in self.noms or any(hote.endswith(s) for s in self.suffixes)

    def autorise_ip(self, ip) -> bool:
        return any(ip in r or _effective(ip) in r for r in self.reseaux)


def liste_blanche() -> ListeBlanche:
    # Import local : app.config importe les schémas, qui importent ce module.
    from app.config import settings

    return ListeBlanche(getattr(settings, "ssrf_allowlist", ""))


def _getaddrinfo(hote: str, port: int) -> list[str]:
    """Résolution système (remplacée dans les tests)."""
    return [info[4][0] for info in socket.getaddrinfo(hote, port, type=socket.SOCK_STREAM)]


def _refuser(hote: str, ip, raison: str):
    cible = str(ip) if hote == str(ip) else f"{hote} résout vers {ip}"
    raise DestinationInterdite(f"destination refusée : {cible} ({raison}) ; {CONSEIL}")


def valider_url(url: str, liste: ListeBlanche | None = None) -> str:
    """Contrôle syntaxique d'une URL saisie, sans résolution DNS.

    Raises:
        DestinationInterdite: schéma autre que http/https, hôte absent,
            identifiants dans l'URL, IP interne littérale ou localhost.
    """
    liste = liste or liste_blanche()
    url = (url or "").strip()
    parties = urlsplit(url)
    if parties.scheme.lower() not in ("http", "https"):
        raise DestinationInterdite("seules les URL http:// et https:// sont acceptées")
    hote = parties.hostname
    if not hote:
        raise DestinationInterdite("l'URL ne contient pas de nom d'hôte")
    if parties.username or parties.password:
        raise DestinationInterdite("l'URL ne doit pas contenir d'identifiants (utilisateur:mot de passe@)")
    try:
        ip = ipaddress.ip_address(hote)
    except ValueError:
        nom = hote.lower().rstrip(".")
        if (nom == "localhost" or nom.endswith(".localhost")) and not liste.autorise_nom(nom):
            _refuser(hote, hote, "boucle locale")
        return url
    raison = raison_refus(ip)
    if raison and not liste.autorise_ip(ip):
        _refuser(hote, ip, raison)
    return url


def resoudre_et_verifier(hote: str, port: int, liste: ListeBlanche | None = None) -> str:
    """Résout ``hote`` et retourne l'adresse à joindre, si toutes sont publiques.

    Raises:
        DestinationInterdite: une adresse au moins est interne, ou le nom ne
            se résout pas.
    """
    liste = liste or liste_blanche()
    hote = hote.strip("[]")
    try:
        adresses = [ipaddress.ip_address(hote)]
    except ValueError:
        try:
            adresses = [ipaddress.ip_address(a.split("%")[0]) for a in _getaddrinfo(hote, port)]
        except OSError as exc:
            raise DestinationInterdite(f"{hote} ne se résout pas ({exc})") from exc
    if not adresses:
        raise DestinationInterdite(f"{hote} ne se résout vers aucune adresse")
    if not liste.autorise_nom(hote):
        for ip in adresses:
            raison = raison_refus(ip)
            if raison and not liste.autorise_ip(ip):
                _refuser(hote, ip, raison)
    return str(adresses[0])


def verifier_url(url: str) -> str:
    """``valider_url`` puis résolution et contrôle de l'hôte. Retourne l'URL."""
    liste = liste_blanche()
    valider_url(url, liste)
    parties = urlsplit(url.strip())
    port = parties.port or (443 if parties.scheme.lower() == "https" else 80)
    resoudre_et_verifier(parties.hostname, port, liste)
    return url


class AdaptateurGarde(HTTPAdapter):
    """Adaptateur ``requests`` qui se connecte à l'adresse vérifiée.

    L'URL est réécrite vers l'IP contrôlée ; l'en-tête ``Host`` et, en HTTPS,
    le SNI et la vérification du certificat gardent le nom d'origine. Un DNS
    rebinding ne peut donc pas s'intercaler entre contrôle et connexion.
    """

    def send(self, request, **kwargs):
        parties = urlsplit(request.url)
        hote = parties.hostname
        port = parties.port or (443 if parties.scheme == "https" else 80)
        valider_url(request.url)
        ip = resoudre_et_verifier(hote, port)
        hote_ip = f"[{ip}]" if ":" in ip else ip
        netloc = f"{hote_ip}:{parties.port}" if parties.port else hote_ip
        request.url = urlunsplit(parties._replace(netloc=netloc))
        request.headers["Host"] = f"{hote}:{parties.port}" if parties.port else hote
        if parties.scheme == "https":
            # Une session par envoi : modifier le pool ici reste sans effet de bord.
            self.poolmanager.connection_pool_kw["server_hostname"] = hote
            self.poolmanager.connection_pool_kw["assert_hostname"] = hote
        return super().send(request, **kwargs)


def session_gardee() -> requests.Session:
    """Session ``requests`` dont chaque connexion passe par :class:`AdaptateurGarde`.

    ``trust_env=False`` : un proxy pris dans l'environnement ouvrirait la
    connexion à notre place, sans que l'adresse finale puisse être contrôlée.
    """
    session = requests.Session()
    session.trust_env = False
    session.max_redirects = 0
    adaptateur = AdaptateurGarde()
    session.mount("http://", adaptateur)
    session.mount("https://", adaptateur)
    return session
