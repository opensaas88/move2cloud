"""
Configuration globale — Paramètres applicatifs + stockage des credentials.

Les paramètres (répertoire temporaire, tailles de chunk, expirations, origines
CORS, concurrence) sont centralisés via pydantic-settings et surchargeables par
variables d'environnement ou fichier `.env` (cf. `.env.example`).

Les credentials S3/OpenStack restent stockés en mémoire pour ce POC.
En production, utiliser un vault (HashiCorp Vault, OVH KMS, etc.).

Multi-tenant (MSP) : les credentials sont cloisonnés par **profil client** via
`ConfigStore`. Chaque profil possède son propre jeu S3 + OpenStack ; le profil
« actif » alimente les services (S3/Glance) de façon transparente, ce qui évite
de mélanger les credentials de plusieurs clients dans un singleton partagé.
"""

import os
import re
from contextvars import ContextVar, Token
from typing import Annotated, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.models.schemas import OVHCredentials, S3Credentials


# ──────────────────────────────────────────────
#  Paramètres applicatifs (env / .env)
# ──────────────────────────────────────────────
class Settings(BaseSettings):
    """Paramètres de l'application, surchargeables par l'environnement."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Répertoire temporaire pour les conversions (VMDK + QCOW2)
    temp_dir: str = "/tmp/cloud-migration"

    # Logging : niveau et format ("text" lisible en dev, "json" structuré en prod)
    log_level: str = "INFO"
    log_format: str = "text"

    # Taille d'une partie pour le multipart upload (100 Mo)
    multipart_chunk_size: int = 100 * 1024 * 1024

    # Expiration des URLs pré-signées (24 h : couvre les gros uploads multipart)
    presigned_url_expiry: int = 24 * 3600

    # Nombre maximum de conversions exécutées en parallèle (CPU/disque)
    max_concurrent_conversions: int = 2

    # Durée de rétention des tâches terminées (succès/échec) avant éviction, en s
    task_retention_seconds: int = 24 * 3600

    # Jeton d'API : si défini (non vide), toutes les routes /api/* exigent
    # un en-tête `X-API-Token` (ou `?token=`).
    api_token: str = ""

    # SEC-07 : sans API_TOKEN ni OAuth GitHub, l'application refuse de démarrer.
    # Ce drapeau, réservé au poste de développement, rétablit l'ancien mode
    # ouvert (toutes les routes /api/* sans authentification) et le signale par
    # un avertissement au démarrage. Ne JAMAIS l'activer sur une instance
    # joignable : elle exposerait les buckets et projets OpenStack des clients.
    allow_unauthenticated_dev: bool = False

    # ── Authentification GitHub (OAuth2 Authorization Code) ──
    # Renseigner client id + secret active la page de connexion GitHub et
    # protège les routes /api/* (hors /api/auth/*). Vide = OAuth désactivé.
    github_client_id: str = ""
    github_client_secret: str = ""
    # URL de callback enregistrée sur l'app GitHub. Si vide, dérivée de la requête.
    github_redirect_uri: str = ""
    # Liste blanche des logins GitHub autorisés (CSV). Obligatoire dès que
    # l'OAuth est activé (SEC-07) : vide, aucun compte n'est accepté.
    github_allowed_logins: Annotated[list[str], NoDecode] = []
    # ── Comptes locaux (identifiant / mot de passe, sans GitHub) ──
    # Chemin d'un fichier JSON `[{"username": …, "passwordHash": …}]` dont les
    # empreintes viennent de `python -m app.hash_password`. Vide, absent ou
    # invalide = connexion locale désactivée (cf. app/local_accounts.py).
    local_users_file: str = ""
    # Clé de signature des cookies de session. À DÉFINIR en production.
    session_secret: str = "dev-only-change-me-please-32chars-min"
    # Cookie de session envoyé en HTTPS seulement. À activer derrière un proxy
    # HTTPS ; en HTTP (poste de développement), la connexion ne tiendrait pas.
    session_cookie_secure: bool = False
    # URL de redirection du frontend après connexion réussie.
    frontend_url: str = "/"

    # Taille maximale acceptée pour un upload VMDK (Go) — validation serveur.
    max_upload_size_gb: int = 500

    # Calcul des empreintes SHA-256 (source + QCOW2) pour l'audit d'intégrité.
    # Chaque empreinte impose une lecture complète du disque : désactivable
    # (COMPUTE_CHECKSUMS=false) pour accélérer les migrations de très gros VMDK.
    compute_checksums: bool = True

    # ── Notifications de fin de migration ──
    # Webhook HTTP appelé lorsqu'une tâche atteint un état terminal. Le format
    # (Slack / Microsoft Teams / JSON générique) est détecté depuis l'URL.
    # Vide = notifications webhook désactivées.
    notify_webhook_url: str = ""
    # Filtre : "all" (succès + échec), "success" ou "failure".
    notify_on: str = "all"
    # Délai max (s) d'un appel de notification (webhook ou SMTP).
    notify_timeout_seconds: int = 10
    # ── Garde SSRF (SEC-20) ──
    # Le webhook, l'auth_url Keystone et l'endpoint S3 saisis par l'utilisateur
    # ne joignent jamais une adresse privée, de boucle locale, lien-local
    # (169.254.169.254), multicast ou réservée. Exceptions légitimes : noms
    # exacts, suffixes « *.exemple.fr », adresses ou réseaux CIDR, séparés par
    # des virgules. Ex. : SSRF_ALLOWLIST=keystone.interne,10.20.0.0/16
    ssrf_allowlist: str = ""
    # ── E-mail (SMTP) optionnel ──
    # Liste CSV de destinataires. Vide = e-mail désactivé.
    notify_email_to: Annotated[list[str], NoDecode] = []
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True

    # Exposition des métriques Prometheus sur /metrics.
    enable_metrics: bool = True

    # ── Paramètres qemu-img (conversion VMDK → QCOW2) ──
    # Compression zlib : réduit la taille transférée au prix de CPU.
    qemu_compress: bool = True
    # Nombre de coroutines parallèles (`-m`) pour accélérer la conversion.
    qemu_coroutines: int = 8
    # Écritures out-of-order (`-W`) : gain de perf, désactivé si compression.
    qemu_out_of_order: bool = True

    # ── Contrôles de compatibilité (source VMDK / QCOW2 → OVHcloud) ──
    # Vérification bit à bit source ↔ QCOW2 (`qemu-img compare`) après
    # conversion. Garantit l'absence d'altération mais relit les deux images.
    verify_conversion: bool = True
    # Garde-fous ressources pour `qemu-img info/check/dd` sur un fichier non
    # fiable (cf. OSSA Glance) : temps CPU (s) et mémoire virtuelle (Mo) max.
    qemu_inspect_cpu_seconds: int = 30
    qemu_inspect_memory_mb: int = 1024
    # Octets lus en début d'objet S3 (requête Range) pour valider la signature
    # du format AVANT de télécharger l'intégralité du disque.
    preflight_header_bytes: int = 1024 * 1024
    # Délai max (s) d'attente du passage de l'image Glance à l'état `active`.
    glance_active_timeout_seconds: int = 600

    # ── Préparation de l'invité (virt-v2v) ──
    # Binaire virt-v2v (paquet virt-v2v, nécessite libguestfs).
    virt_v2v_binary: str = "virt-v2v"
    # Pilotes VirtIO pour Windows : ISO virtio-win ou répertoire extrait.
    # Vide = emplacements standard (/usr/share/virtio-win[/virtio-win.iso]).
    virtio_win: str = ""
    # Répertoire contenant rhsrvany.exe (scripts de premier démarrage Windows).
    virt_tools_dir: str = "/usr/share/virt-tools"
    # Backend libguestfs : « direct » (qemu lancé directement, sans libvirtd).
    libguestfs_backend: str = "direct"
    # Délai max (s) d'une préparation virt-v2v (émulation sans KVM : lente).
    v2v_timeout_seconds: int = 4 * 3600

    # Origines autorisées pour le CORS (backend FastAPI + bucket Object Storage).
    # NoDecode : on désactive le décodage JSON automatique de pydantic-settings
    # pour pouvoir fournir une liste CSV (`a,b,c`) via l'environnement.
    cors_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
        "http://frontend:5173",
        "http://frontend:3000",
    ]

    @field_validator(
        "cors_origins", "github_allowed_logins", "notify_email_to", mode="before"
    )
    @classmethod
    def _split_csv(cls, value):
        """Accepte une liste CSV (`a,b,c`) depuis l'environnement."""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def github_oauth_enabled(self) -> bool:
        """Vrai si l'authentification GitHub est configurée."""
        return bool(self.github_client_id and self.github_client_secret)

    @property
    def local_login_enabled(self) -> bool:
        """Vrai si LOCAL_USERS_FILE désigne un fichier contenant au moins un compte valide."""
        # Import local : app.local_accounts ne dépend pas de la configuration.
        from app.local_accounts import local_login_enabled

        return local_login_enabled(self.local_users_file)


settings = Settings()

# ──────────────────────────────────────────────
#  Constantes dérivées (rétro-compatibilité des imports)
# ──────────────────────────────────────────────
TEMP_DIR = settings.temp_dir
MULTIPART_CHUNK_SIZE = settings.multipart_chunk_size
PRESIGNED_URL_EXPIRY = settings.presigned_url_expiry

os.makedirs(TEMP_DIR, exist_ok=True)


#  Nom du profil par défaut (toujours présent, non supprimable).
DEFAULT_PROFILE = "default"

#  Caractères autorisés dans un nom de profil (clé de registre + libellé rapport).
_PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9 ._\-]{1,64}$")

#  Profil actif du contexte courant (SEC-25). Une requête HTTP le reçoit de sa
#  session (middleware `bind_session_profile`, `main.py`) ; une tâche asyncio en
#  hérite à sa création. Il était auparavant un attribut du singleton, donc
#  partagé par tous les opérateurs : un changement de profil dans un navigateur
#  réorientait les téléversements des autres vers le bucket d'un autre client.
_current_profile: ContextVar[Optional[str]] = ContextVar("cmt_current_profile", default=None)


class ConfigStore:
    """
    Registre des credentials, cloisonné par **profil client** (multi-tenant MSP).

    Chaque profil contient un jeu indépendant de credentials S3 + OpenStack.
    Le profil « actif » est exposé via les propriétés `s3` / `ovh`, ce qui
    préserve la compatibilité avec le code existant (services S3 / Glance), tout
    en évitant de mélanger les credentials de plusieurs clients.

    Le registre des profils est partagé ; le **choix** du profil actif ne l'est
    pas : il vit dans le contexte de la requête (session de l'opérateur), cf.
    `_current_profile`. Hors requête (tests, scripts), il vaut `default`
    tant que `select_profile` / `create_profile` n'ont pas été appelés.

    Singleton : thread-safe grâce au GIL Python pour ces opérations simples.
    """

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init_state()
        return cls._instance

    def _init_state(self):
        """(Ré)initialise le registre avec un unique profil par défaut, vide."""
        self._profiles: dict[str, dict] = {DEFAULT_PROFILE: {"s3": None, "ovh": None}}
        _current_profile.set(None)

    # ── Profil actif (porté par le contexte, SEC-25) ───────
    @property
    def active_profile(self) -> str:
        """
        Nom du profil actif **pour le contexte courant** (la session de
        l'opérateur dans une requête). Un profil supprimé entre-temps retombe
        sur le profil par défaut.
        """
        name = _current_profile.get()
        return name if name in self._profiles else DEFAULT_PROFILE

    def bind(self, name: Optional[str]) -> Token:
        """
        Fixe le profil actif du contexte courant sans le valider (une session
        peut désigner un profil supprimé depuis : `active_profile` retombe
        alors sur `default`). Retourne le jeton à passer à `unbind`.
        """
        return _current_profile.set(name)

    def unbind(self, token: Token) -> None:
        """Restaure le profil actif du contexte précédent."""
        _current_profile.reset(token)

    def _current(self) -> dict:
        return self._profiles[self.active_profile]

    @property
    def s3(self) -> Optional[S3Credentials]:
        return self._current()["s3"]

    @s3.setter
    def s3(self, value: S3Credentials):
        self._current()["s3"] = value

    @property
    def ovh(self) -> Optional[OVHCredentials]:
        return self._current()["ovh"]

    @ovh.setter
    def ovh(self, value: OVHCredentials):
        self._current()["ovh"] = value

    @property
    def is_configured(self) -> bool:
        """Vérifie que les deux jeux de credentials du profil actif sont renseignés."""
        current = self._current()
        return current["s3"] is not None and current["ovh"] is not None

    def clear_active(self) -> None:
        """
        Efface les credentials (S3 + OpenStack) du **profil actif** uniquement,
        sans toucher aux autres profils ni au profil lui-même.

        Utilisé par la « déconnexion » : l'opérateur peut ainsi resaisir des
        identifiants pour le client courant. Les clients boto3/OpenStack en cache
        ne sont pas purgés : indexés par signature de credentials, ils ne seront
        plus sélectionnés tant que les mêmes identifiants ne sont pas ressaisis.

        Example:
            >>> config_store.s3 = creds_s3
            >>> config_store.clear_active()
            >>> config_store.is_configured
            False
        """
        current = self._current()
        current["s3"] = None
        current["ovh"] = None

    # ── Gestion des profils clients ────────────────────────
    @staticmethod
    def _normalize(name: str) -> str:
        """Valide et normalise un nom de profil (lève ValueError si invalide)."""
        candidate = (name or "").strip()
        if not _PROFILE_NAME_RE.match(candidate):
            raise ValueError(
                "Nom de profil invalide : 1 à 64 caractères alphanumériques, "
                "espace, point, tiret ou underscore."
            )
        return candidate

    def list_profiles(self) -> list[dict]:
        """
        Retourne un résumé (sans secrets) de tous les profils, le profil actif
        en premier, puis par ordre alphabétique.
        """
        summaries = []
        active = self.active_profile
        for name, profile in self._profiles.items():
            s3, ovh = profile["s3"], profile["ovh"]
            summaries.append({
                "name": name,
                "active": name == active,
                "s3_configured": s3 is not None,
                "ovh_configured": ovh is not None,
                "s3_bucket": s3.bucket_name if s3 else None,
                "s3_region": s3.region if s3 else None,
                "ovh_region": ovh.region if ovh else None,
            })
        summaries.sort(key=lambda s: (not s["active"], s["name"].lower()))
        return summaries

    def create_profile(self, name: str, activate: bool = True) -> str:
        """
        Crée un profil client vide (idempotent) et l'active par défaut.
        Retourne le nom normalisé.
        """
        normalized = self._normalize(name)
        self._profiles.setdefault(normalized, {"s3": None, "ovh": None})
        if activate:
            _current_profile.set(normalized)
        return normalized

    def select_profile(self, name: str) -> str:
        """Active un profil existant. Lève KeyError s'il n'existe pas."""
        normalized = self._normalize(name)
        if normalized not in self._profiles:
            raise KeyError(normalized)
        _current_profile.set(normalized)
        return normalized

    def delete_profile(self, name: str) -> None:
        """
        Supprime un profil. Le profil par défaut ne peut pas être supprimé.
        Si le profil actif est supprimé, on retombe sur le profil par défaut.
        """
        normalized = self._normalize(name)
        if normalized == DEFAULT_PROFILE:
            raise ValueError("Le profil par défaut ne peut pas être supprimé.")
        if normalized not in self._profiles:
            raise KeyError(normalized)
        del self._profiles[normalized]
        if _current_profile.get() == normalized:
            _current_profile.set(None)

    def reset(self):
        """Réinitialise toute la configuration (tous les profils)."""
        self._init_state()


# Instance globale
config_store = ConfigStore()
