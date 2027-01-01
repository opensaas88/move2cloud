# Cloud Migration Tool — VMDK / QCOW2 / OVA / vzdump → OVHcloud

> **POC** pour migrer des images disque VMware (`.vmdk`, archives `.ova`) ou Proxmox / KVM (`.qcow2`, sauvegardes `vzdump`) vers OVHcloud Public Cloud via Object Storage (S3-compatible), contrôles de compatibilité, conversion QCOW2, et import automatique dans Glance.

> 📖 **Vous utilisez l'application pour migrer des VM ?** Suivez le [guide utilisateur](frontend/src/guide/guide-utilisateur.md), aussi ouvert par le bouton « Guide » de l'application.

**[Documentation illustrée](https://opensaas88.github.io/move2cloud/)** : installer l'application sur un VPS et l'utiliser, avec captures d'écran.
Elle est générée par `npm run doc` (depuis `frontend/`) à partir de `docs/installation.md` et du guide utilisateur.

## Prérequis

- **Docker** et **Docker Compose** installés (chemin recommandé).
- Sans Docker : **Python 3.12** (`backend/Dockerfile`, `python:3.12-slim` ; CI `.github/workflows/ci.yml:20`)
  et **Node 24** (`frontend/Dockerfile` ; CI `.github/workflows/ci.yml`),
  avec pip et npm.
- Côté backend hors Docker : `qemu-utils` ≥ 6 (`qemu-img`), `lzop` (sauvegardes `.vma.lzo`) et
  `prlimit` (util-linux) pour borner l'inspection des fichiers ; pour la préparation des invités,
  `virt-v2v` et `libguestfs-tools` (voir « Préparation de l'invité »).
- Un **conteneur OVH Object Storage** (S3-compatible) avec ses identifiants (Access Key / Secret Key).
- Un **projet OVHcloud Public Cloud** avec un utilisateur OpenStack.
- Facultatif : une **OAuth App GitHub** pour la page de connexion.
- Les images à migrer : `.vmdk` (monolithicSparse ou streamOptimized, fichier unique), `.qcow2`
  (autonome), archive `.ova` ou sauvegarde Proxmox `vzdump` (`.vma[.zst|.gz|.lzo]`).

## Installation

1. Cloner le dépôt et entrer dans le dossier :

   ```bash
   git clone https://github.com/opensaas88/move2cloud.git
   cd move2cloud
   ```

2. Créer la configuration du backend (voir « Configuration ») :

   ```bash
   cp backend/.env.example backend/.env
   ```

3. Facultatif, pour préparer des VM Windows avec virt-v2v : récupérer les pilotes VirtIO et
   `rhsrvany.exe` dans `./v2v-tools/` (monté par `docker-compose.yml:27-28`). Le script exige
   `curl` et `bsdtar`.

   ```bash
   ./scripts/fetch-v2v-tools.sh
   ```

4. Sans Docker uniquement, installer les dépendances :

   ```bash
   cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt && cd ..
   cd frontend && npm ci && cd ..
   ```

## Configuration et variables d'environnement

Le backend lit ses réglages dans l'environnement ou dans le fichier `.env` du répertoire de
lancement (`backend/app/config.py:33-35`). Modèle commenté : `backend/.env.example`. Toutes les
variables ont une valeur par défaut. Les identifiants **Object Storage et OpenStack** ne passent
pas par l'environnement : ils se saisissent dans l'interface (étape « Configuration »), par profil
client, et ne sont gardés **qu'en mémoire** (`backend/app/config.py:186-209`) — un redémarrage
les efface.

> **Avec Docker Compose, `backend/.env` est copié dans l'image au build.** `docker-compose.yml`
> ne déclare pas d'`env_file` et ne passe que `TEMP_DIR` (`docker-compose.yml:18-20`) ;
> `backend/Dockerfile` copie tout le dossier (`COPY . .`) et il n'y a pas de
> `backend/.dockerignore`. Toute modification de `backend/.env` demande
> `docker compose up --build`, et l'image contient les secrets qui y figurent.

### Accès et authentification

| Variable | Obligatoire | Valeur par défaut | Rôle | Lue dans |
|---|---|---|---|---|
| `API_TOKEN` | voir ci-dessous | vide (désactivé) | Jeton exigé dans l'en-tête `X-API-Token` sur `/api/*` | `backend/app/config.py:58` |
| `GITHUB_CLIENT_ID` | voir ci-dessous | vide | Avec le secret, active la page de connexion GitHub | `backend/app/config.py:63` |
| `GITHUB_CLIENT_SECRET` | voir ci-dessous | vide | **Secret** de l'OAuth App GitHub | `backend/app/config.py:64` |
| `GITHUB_REDIRECT_URI` | non | dérivée de la requête | URL de callback forcée | `backend/app/config.py:66` |
| `GITHUB_ALLOWED_LOGINS` | **oui si OAuth actif** | vide (démarrage refusé si OAuth actif) | Logins GitHub autorisés (CSV) | `backend/app/config.py:68` |
| `LOCAL_USERS_FILE` | non | vide (désactivé) | Fichier JSON des comptes locaux identifiant / mot de passe (voir « Comptes locaux ») | `backend/app/config.py` |
| `SESSION_SECRET` | **oui si OAuth ou comptes locaux** | valeur de développement connue | **Secret** de signature des cookies de session (≥ 32 caractères) | `backend/app/config.py:70` |
| `FRONTEND_URL` | non | `/` | Redirection après connexion | `backend/app/config.py:72` |
| `CORS_ORIGINS` | en production | origines `localhost`, `127.0.0.1` et `frontend`, ports 3000 et 5173 | Origines autorisées (backend et bucket), CSV | `backend/app/config.py:142` |

> **Authentification obligatoire.** Le backend refuse de démarrer si aucune méthode n'est
> configurée (`API_TOKEN`, OAuth GitHub ou comptes locaux), ou si l'OAuth GitHub est active sans
> `GITHUB_ALLOWED_LOGINS` (`backend/app/auth_policy.py`). Sur un poste de développement seulement,
> `ALLOW_UNAUTHENTICATED_DEV=1` rétablit le mode ouvert : **ne jamais exposer une telle instance.**
> Voir [Authentification](#authentification-obligatoire).

> **Mise en garde — `SESSION_SECRET`.** La valeur par défaut du code est publique : avec elle, un
> cookie de session se forge. Le démarrage est donc **refusé** si GitHub ou des comptes locaux sont
> configurés et que `SESSION_SECRET` est vide, trop court ou garde cette valeur
> (`backend/app/auth_policy.py`). Générer une valeur aléatoire propre à chaque instance. Le cookie est émis sans
> l'attribut `Secure` (`backend/app/main.py:122`) : servir l'application en HTTPS.

> **Mise en garde — `?token=`.** Le jeton d'API est aussi accepté en paramètre d'URL
> (`backend/app/main.py:96`), où il finit dans les journaux d'accès. Préférer l'en-tête
> `X-API-Token`.

### Conversion, stockage et préparation des invités

| Variable | Obligatoire | Valeur par défaut | Rôle | Lue dans |
|---|---|---|---|---|
| `TEMP_DIR` | non | `/tmp/cloud-migration` | Répertoire de travail (≈ 2× la taille du disque) | `backend/app/config.py:38` |
| `MULTIPART_CHUNK_SIZE` | non | 100 Mio | Taille d'une partie d'upload multipart | `backend/app/config.py:45` |
| `PRESIGNED_URL_EXPIRY` | non | 86400 s | Validité des URL pré-signées | `backend/app/config.py:48` |
| `MAX_CONCURRENT_CONVERSIONS` | non | `2` | Conversions en parallèle | `backend/app/config.py:51` |
| `TASK_RETENTION_SECONDS` | non | 86400 s | Rétention des tâches terminées | `backend/app/config.py:54` |
| `MAX_UPLOAD_SIZE_GB` | non | `500` | Taille maximale d'un upload | `backend/app/config.py:75` |
| `COMPUTE_CHECKSUMS` | non | `true` | Empreintes SHA-256 source et QCOW2 | `backend/app/config.py:80` |
| `QEMU_COMPRESS` | non | `true` | Compression zlib du QCOW2 | `backend/app/config.py:106` |
| `QEMU_COROUTINES` | non | `8` | Parallélisme de `qemu-img convert` (`-m`) | `backend/app/config.py:108` |
| `QEMU_OUT_OF_ORDER` | non | `true` | Écritures dans le désordre (`-W`) | `backend/app/config.py:110` |
| `VERIFY_CONVERSION` | non | `true` | `qemu-img compare` source ↔ QCOW2 | `backend/app/config.py:115` |
| `QEMU_INSPECT_CPU_SECONDS` | non | `30` | Borne CPU de `qemu-img info/check` | `backend/app/config.py:118` |
| `QEMU_INSPECT_MEMORY_MB` | non | `1024` | Borne mémoire de `qemu-img info/check` | `backend/app/config.py:119` |
| `PREFLIGHT_HEADER_BYTES` | non | 1 Mio | Octets lus pour le pré-vol | `backend/app/config.py:122` |
| `GLANCE_ACTIVE_TIMEOUT_SECONDS` | non | `600` | Attente de l'état `active` dans Glance | `backend/app/config.py:124` |
| `VIRTIO_WIN` | non | vide (`/usr/share/virtio-win`) | ISO ou répertoire des pilotes VirtIO Windows | `backend/app/config.py:131` |
| `VIRT_TOOLS_DIR` | non | `/usr/share/virt-tools` | Répertoire de `rhsrvany.exe` / `pnp_wait.exe` | `backend/app/config.py:133` |
| `LIBGUESTFS_BACKEND` | non | `direct` | Backend libguestfs | `backend/app/config.py:135` |
| `V2V_TIMEOUT_SECONDS` | non | `14400` (4 h) | Délai maximal d'une préparation virt-v2v | `backend/app/config.py:137` |

### Observabilité et notifications

| Variable | Obligatoire | Valeur par défaut | Rôle | Lue dans |
|---|---|---|---|---|
| `LOG_LEVEL` | non | `INFO` | Niveau de journalisation | `backend/app/config.py:41` |
| `LOG_FORMAT` | non | `text` | `text` ou `json` | `backend/app/config.py:42` |
| `ENABLE_METRICS` | non | `true` | Métriques Prometheus sur `/metrics` | `backend/app/config.py:102` |
| `NOTIFY_WEBHOOK_URL` | non | vide (désactivé) | Webhook de fin (Slack, Teams, JSON) | `backend/app/config.py:86` |
| `NOTIFY_ON` | non | `all` | `all`, `success` ou `failure` | `backend/app/config.py:88` |
| `NOTIFY_TIMEOUT_SECONDS` | non | `10` | Délai d'un envoi | `backend/app/config.py:90` |
| `NOTIFY_EMAIL_TO` | non | vide (désactivé) | Destinataires e-mail (CSV) | `backend/app/config.py:93` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_FROM`, `SMTP_USE_TLS` | si e-mail | vide, `587`, vide, vide, `true` | Serveur SMTP | `backend/app/config.py:94-99` |
| `SMTP_PASSWORD` | si e-mail | vide | **Secret** SMTP | `backend/app/config.py:97` |

### Connexion GitHub

1. Créer une **OAuth App** sur <https://github.com/settings/developers>, avec pour
   *Authorization callback URL* : `https://<votre-domaine>/api/auth/github/callback`.
2. Renseigner `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GITHUB_ALLOWED_LOGINS` et
   `SESSION_SECRET` dans `backend/.env`.

Une fois activé, toutes les routes `/api/*` (hors `/api/auth/*`) exigent une session GitHub
valide. Le **jeton d'API** (`API_TOKEN` → en-tête `X-API-Token`) reste accepté en parallèle pour
les accès programmatiques.

## Lancement en local

### Avec Docker Compose (recommandé)

```bash
docker compose up --build
```

- Frontend : http://localhost:5173 (`docker-compose.yml:44`)
- Documentation de l'API : http://localhost:8880/docs (`docker-compose.yml`, port de l'hôte réglable par `BACKEND_PORT`)

`./scripts/start.sh` fait la même chose en arrière-plan (`docker compose up --build -d`) après
avoir vérifié la présence de Docker. Pour la préparation virt-v2v, vérifier les dépendances :

```bash
curl -s localhost:8880/api/conversion/capabilities   # windows_ready: true attendu
```

Il n'y a pas de compte de démonstration : sans authentification configurée, le backend ne démarre
pas (voir « Authentification obligatoire » dans « Configuration »).

### Sans Docker (développement)

```bash
# Backend (depuis backend/, venv activé)
uvicorn app.main:app --reload --port 8880

# Frontend (dans un autre terminal, depuis frontend/)
npm run dev
```

> En dev hors Docker, le proxy Vite cible `http://backend:8000` (nom de service Docker,
> `frontend/vite.config.js`). Adaptez `server.proxy['/api'].target` vers `http://localhost:8880`.

### Tests et vérifications avant commit

Mêmes étapes que la CI (`.github/workflows/ci.yml`) :

```bash
cd backend && ruff check app tests && pytest -q && cd ..
cd frontend && npm test && npm run build && cd ..
```

Les tests d'intégration `backend/tests/test_qemu_integration.py` fabriquent de vraies images
VMDK/QCOW2 (MBR/GPT, UEFI, backing file, snapshots, corruption) et sont ignorés si `qemu-img`
n'est pas installé. Des hooks `pre-commit` sont déclarés dans `.pre-commit-config.yaml`
(espaces, fins de fichier, YAML, gros fichiers, ruff).

## Déploiement

### Sur un VPS (recommandé)

Il faut un VPS **Debian 12 ou 13** en x86_64, réservé à l'application, et un nom de domaine. Conseillé :
**24 Go de RAM** et **plus de 500 Go de disque** ; en dessous, le script avertit et continue.

```bash
curl -fsSL https://raw.githubusercontent.com/opensaas88/move2cloud/main/install.sh -o install.sh
sudo bash install.sh
```

Le script affiche l'adresse IP publique à déclarer dans le DNS, attend que le domaine pointe dessus, puis installe Docker,
l'application et Traefik avec un certificat Let's Encrypt. Il termine par l'adresse, un identifiant et un mot de passe
aléatoire, affiché une seule fois. Les ports 80 et 443 doivent être libres sur le serveur et ouverts chez l'hébergeur.

| Besoin | Commande |
|---|---|
| Mettre à jour | `sudo bash /opt/cloud-migration/install.sh` |
| Remplacer le mot de passe | `sudo bash /opt/cloud-migration/install.sh --nouveau-mot-de-passe` |
| Changer de domaine | `sudo bash /opt/cloud-migration/install.sh --domaine nouveau.exemple.fr` |
| Conversions sur un disque dédié | `sudo bash install.sh --donnees /mnt/disque` |
| Sans aucune question | `sudo bash install.sh --domaine … --email … --oui` |

Une mise à jour peut redémarrer l'application : elle efface alors les accès saisis et interrompt les migrations en cours.

- **Fichiers** : `docker-compose.prod.yml` (Traefik, interface Nginx, API), `deploy/traefik/routes.yml` (routes),
  `docker-compose.kvm.yml` (ajouté si le VPS expose `/dev/kvm`). Le script écrit `.env` et `secrets/`, tous deux hors git.
- **Réglages facultatifs** (GitHub, SMTP…) : les écrire dans `/opt/cloud-migration/secrets/backend.env`, au format de
  `backend/.env.example`, puis `docker compose up -d` dans `/opt/cloud-migration`.
- **Autres comptes** : voir « Comptes locaux ».
- **Tests du script** : `./scripts/test-install.sh`.

### Autrement

`docker-compose.yml` est un environnement de **développement** : l'interface y tourne en serveur Vite (`npm run dev`).

Avant toute exposition hors du poste :

- configurer l'OAuth GitHub (avec `GITHUB_ALLOWED_LOGINS`) ou des comptes locaux, avec un
  `SESSION_SECRET` propre, et ne pas définir `ALLOW_UNAUTHENTICATED_DEV` ;
- restreindre `CORS_ORIGINS` à l'origine réelle du frontend ;
- servir en HTTPS, avec `SESSION_COOKIE_SECURE=true` ;
- dimensionner `TEMP_DIR` (volume `conversion-data`, `docker-compose.yml:24`) à au moins deux
  fois la taille des plus gros disques migrés.

Il n'y a ni base de données ni migration : tâches et identifiants vivent en mémoire du processus.
Un redémarrage (y compris `scripts/hotpatch.sh`, qui envoie `SIGHUP` au processus principal)
efface les identifiants saisis et l'historique, et abandonne les migrations en cours.

> **Mise en garde — profils clients.** Le profil actif est propre à la session de chaque opérateur,
> mais ce n'est pas un contrôle d'accès : tout utilisateur authentifié peut sélectionner n'importe
> quel profil. Voir [Profils clients](#profils-clients-multi-tenant-msp).

> **Mise en garde — « Tester la connexion » réécrit le CORS du bucket.** Le test Object Storage
> appelle `configure_bucket_cors()` (`backend/app/services/s3_service.py:578-588`), qui remplace
> les règles CORS existantes du bucket. Vérifier les règles du client avant de tester.

## Dépannage

- **« Blocked request. This host (…) is not allowed »** : le frontend du compose tourne avec le serveur de développement de vite, qui refuse les noms d'hôte inconnus depuis vite 6.0.9. Déclarer le nom public dans le `.env` à la racine (`VITE_ALLOWED_HOSTS=move2cloud.example.fr`, plusieurs noms séparés par des virgules), puis `docker compose up -d frontend`.

- **Windows démarre en `INACCESSIBLE_BOOT_DEVICE` ou `0xc0000225` sur OVHcloud** → pilotes
  VirtIO absents → préparation de l'invité en mode `auto` ou `virt-v2v`, après
  `./scripts/fetch-v2v-tools.sh` ; contrôler `GET /api/conversion/capabilities`.
- **virt-v2v très lent** → l'appliance libguestfs tourne en émulation → décommenter
  `devices: /dev/kvm` dans `docker-compose.yml:32-33` si l'hôte expose `/dev/kvm`.
- **Le frontend lancé hors Docker n'atteint pas l'API** → le proxy Vite vise `backend:8000`
  (`frontend/vite.config.js`) → le pointer vers `http://localhost:8880`.
- **Une modification de `backend/.env` n'est pas prise en compte (Docker)** → le fichier est
  copié dans l'image au build → `docker compose up --build`.
- **Identifiants et tâches disparus** → redémarrage du backend (état en mémoire) → ressaisir les
  identifiants ; les tâches en cours sont perdues.
- **Le navigateur refuse l'upload direct (CORS)** → origine absente de `CORS_ORIGINS` ou CORS du
  bucket non configuré → ajuster `CORS_ORIGINS`, puis « Tester la connexion » (voir la mise en
  garde de « Déploiement »).
- **Migration refusée par un contrôle bloquant** → image incompatible (snapshot, backing file,
  VMDK multi-fichiers…) → voir « Compatibilité des images source » ci-dessous.

## Pour aller plus loin

### Fonctionnalités clés

- 🖥️ **Upload direct navigateur → Object Storage** via URLs pré-signées (PUT simple < 5 Go, multipart parallélisé au-delà), avec **régénération des URLs** expirées et **annulation** d'upload.
- 🗂️ **Explorateur de buckets** : parcourir les buckets du compte Object Storage (dossiers ou recherche récursive), repérer les images **VMware** (`.vmdk`) et **Proxmox / KVM** (`.qcow2`), les **pré-vérifier** sans téléchargement puis migrer la sélection (multi-buckets) — cf. [§ Explorateur](#explorateur-de-buckets-vmware--proxmox).
- 🪟 **Préparation automatique de l'invité avec virt-v2v** : injection des pilotes VirtIO Windows (viostor/vioscsi, NetKVM), adaptation Linux (initramfs virtio), retrait de VMware Tools — évite `INACCESSIBLE_BOOT_DEVICE` / `0xc0000225` au premier démarrage sur OVHcloud — cf. [§ virt-v2v](#préparation-de-linvité-virt-v2v).
- 📦 **Archives de VM** : **OVA** VMware (descripteur OVF + manifeste) et **sauvegardes Proxmox vzdump** (`.vma`, `.vma.zst`, `.vma.gz`, `.vma.lzo`) — le disque de démarrage est extrait (intégrité vérifiée) et la configuration de la VM (OS, firmware, vCPU/RAM) sert de garde-fou — cf. [§ Archives](#archives-ova-et-sauvegardes-vzdump).
- 💽 **Deux formats source au choix : VMDK (VMware) ou QCOW2** — le format est déduit de l'extension puis **vérifié sur le contenu réel** du fichier.
- 🧪 **Contrôles de compatibilité** bloquants/non bloquants (signature, sous-format VMDK, backing file, chiffrement, corruption, firmware BIOS/UEFI, pilotes VirtIO, dimensionnement) — cf. [§ Compatibilité](#compatibilité-des-images-source).
- 🔄 **Conversion → QCOW2 normalisé** (`qemu-img`, compression & parallélisme configurables), **vérification bit à bit** source ↔ QCOW2, puis **import Glance** avec les propriétés matérielles recommandées par OVH (dont UEFI) et **vérification d'intégrité** côté Glance.
- 📊 **Suivi temps réel** de chaque migration en **SSE** (sans polling), **migration par lot** (multi-VM) et **tableau de bord** global.
- 🏢 **Profils clients (multi-tenant MSP)** — credentials S3 + OpenStack **cloisonnés par client** au lieu d'un singleton partagé.
- 🔒 **Intégrité SHA-256** du VMDK source et du QCOW2 (preuve de non-altération, audit).
- 🧾 **Rapport de migration** HTML imprimable (→ PDF) rappelant la **souveraineté des données** (résidence UE) — livrable client / audit.
- 💶 **Estimation coût & flavor + ETA** dans l'UI, à partir de la taille et du dimensionnement.
- 🔔 **Notifications de fin** (webhook Slack / Teams / générique + e-mail SMTP), best-effort et configurables à chaud.
- 🔐 **Authentification GitHub (OAuth2)** optionnelle + **jeton d'API** pour l'accès programmatique.
- ✅ **Tests** (pytest + vitest), **CI** GitHub Actions (lint, tests, build, scan Trivy), **métriques Prometheus** et **logs JSON** structurés.

### Deux styles d'interface

L'interface existe en style **Lumière** (par défaut, clair ou sombre) et en style **classique**, l'écran d'origine. Chacun
bascule de l'un à l'autre dans l'en-tête, sur l'écran de connexion ou dans le guide ; le choix est gardé dans le navigateur.
Avant de modifier un écran, lire [docs/STYLES.md](docs/STYLES.md).

### Architecture

```
┌──────────────┐    Pre-signed URL PUT    ┌──────────────────┐
│   Navigateur │ ────────────────────────→ │  OVH Object      │
│   (React)    │                           │  Storage (S3)    │
└──────┬───────┘                           │ gra/sbg/rbx/paris│
       │ API REST                          └─────┬────────────┘
       ▼                                         │
┌──────────────┐     qemu-img convert      ┌────▼──────┐
│   FastAPI    │ ────────────────────────→  │  .vmdk    │
│   Backend    │                            │   ↓       │
│              │     Upload QCOW2 (REST)    │  .qcow2   │
│              │ ────────────────────────→  └────┬──────┘
└──────────────┘                                 │
                                                 ▼
                                        ┌────────────────┐
                                        │  OVHcloud      │
                                        │  Glance        │
                                        │  (hw_disk_bus= │
                                        │   scsi)        │
                                        └────────────────┘
```

**Points clés :**
- L'upload du VMDK va **directement du navigateur vers OVH Object Storage** via des URLs pré-signées (pas de transit par le backend → pas d'OOM).
- OVHcloud Object Storage est **compatible S3** (endpoints : `s3.gra.io.cloud.ovh.net`, `s3.sbg.io.cloud.ovh.net`, `s3.rbx.io.cloud.ovh.net`, `s3.eu-west-par.io.cloud.ovh.net`).
- La conversion est exécutée en **tâche de fond** (`asyncio.create_task`) → pas de timeout HTTP.
- L'import Glance se fait via l'**API REST directe** (`PUT /v2/images/{id}/file`) pour contourner une validation `disk_format` défaillante de certaines versions d'`openstacksdk`.
- Les propriétés Glance `hw_disk_bus=scsi`, `hw_scsi_model=virtio-scsi`, `hw_vif_model=virtio`, `hw_qemu_guest_agent=yes` sont appliquées automatiquement.

### Workflow d'utilisation

1. **Configurer** les credentials OVH Object Storage et OVH OpenStack dans l'étape « Configuration » (test de connexion + configuration CORS automatique du bucket).
2. **Uploader** un fichier `.vmdk` ou `.qcow2` (drag & drop ou sélection) → envoi direct vers Object Storage (PUT simple < 5 Go, multipart au-delà).
3. **Convertir & Importer** → le backend contrôle l'image (pré-vol sur l'en-tête, puis contrôles complets), la convertit en QCOW2 normalisé (compressé), vérifie la conversion bit à bit, détecte le firmware (BIOS/UEFI), ajuste la taille virtuelle si c'est sûr, puis l'importe dans Glance et vérifie son intégrité.
4. **Consulter** les contrôles de compatibilité dans la carte de la tâche (ou le rapport HTML) puis **vérifier** l'image dans votre console OVHcloud Public Cloud.

### Préparation de l'invité (virt-v2v)

Une VM venant de VMware (ou d'un KVM sans pilotes VirtIO) ne trouve pas son disque
au démarrage sur le bus VirtIO d'OVHcloud : Windows affiche `0xc0000225` ou
`INACCESSIBLE_BOOT_DEVICE`. L'option **« Préparation de l'invité »** confie le disque
à [virt-v2v](https://libguestfs.org/virt-v2v.1.html) avant la conversion finale :

| Mode | Comportement |
|------|--------------|
| `auto` (défaut) | virt-v2v pour les VM **Windows** si les dépendances sont présentes ; sinon avertissement et import sans préparation |
| `virt-v2v` | toujours (Windows **et** Linux) ; dépendance manquante → refus immédiat (HTTP 400 / contrôle bloquant avant téléchargement) |
| `none` | disque importé tel quel |

Ce que fait virt-v2v : inspection de l'OS, installation des pilotes VirtIO Windows
(déclarés pilotes de démarrage dans le registre), qemu-guest-agent au premier démarrage,
désinstallation de VMware Tools ; pour Linux, initramfs avec modules virtio, fstab/grub.
L'application reprend ensuite **le bus disque, le firmware et la carte réseau configurés
par virt-v2v** (description libvirt produite) pour les propriétés Glance — par exemple
repli sur `ide` si aucun pilote n'a pu être installé. Le disque étant volontairement
modifié, la vérification bit à bit porte sur l'image préparée → QCOW2 final.
Le journal de virt-v2v (étapes, avertissements, messages) est repris dans la tâche et le rapport.

**Installation** (image Docker, `WITH_V2V=true` par défaut) :

```bash
./scripts/fetch-v2v-tools.sh        # virtio-win.iso + rhsrvany.exe → ./v2v-tools/
docker compose up -d --build backend
curl -s localhost:8880/api/conversion/capabilities   # windows_ready: true attendu
```

- **KVM** : décommentez `devices: /dev/kvm` dans `docker-compose.yml` si l'hôte l'expose ;
  sans KVM, l'appliance libguestfs tourne en émulation (≈ 3 min pour un petit Linux, bien plus pour Windows).
- Sans Docker : paquets `virt-v2v libguestfs-tools` + un noyau lisible dans `/boot`,
  `VIRTIO_WIN` et `VIRT_TOOLS_DIR` dans `backend/.env`.
- virt-v2v ≥ 2.3 requis pour préparer Windows au bus **virtio-scsi** (`--block-driver`) ;
  avec une version antérieure (Debian 12 : 2.2), le bus `virtio` (virtio-blk) est retenu.

### Archives OVA et sauvegardes vzdump

Une archive contient une VM complète : le pipeline en extrait le **disque de
démarrage** puis applique les contrôles et la conversion habituels.

| | OVA (VMware) | vzdump (Proxmox VE) |
|---|---|---|
| Extensions | `.ova` | `.vma`, `.vma.zst`, `.vma.gz`, `.vma.lzo` |
| Pré-vol (1 Mo, sans téléchargement) | archive tar, descripteur `.ovf` en tête, disques déclarés | signature et en-tête VMA (MD5), périphériques, `qemu-server.conf` (lzo : après téléchargement) |
| Intégrité | empreintes SHA-1/256/512 du **manifeste** `.mf` (descripteur + disque) | **MD5 de chaque extent** + UUID de la sauvegarde |
| Disque extrait | VMDK streamOptimized (gzip `ovf:compression` géré) ou QCOW2 | disque brut **creux** (seuls les blocs présents sont écrits) |
| Disque de démarrage | premier disque du matériel virtuel | `boot: order=…` / `bootdisk:` ; jamais `efidisk`/`tpmstate`/`cloudinit` |
| Informations reprises | OS (`vmw:osType`), firmware (`vmw:Config firmware=efi`), vCPU, RAM, contrôleur | `ostype`, `bios: ovmf`, `cores`×`sockets`, `memory`, `scsihw` |

Garde-fous :
- **Sécurité** : membres d'OVA limités aux fichiers réguliers à la racine (refus des
  liens, chemins absolus, `..`, sous-dossiers) ; descripteur OVF sans `DOCTYPE`/`ENTITY` ;
  taille décompressée bornée par la capacité déclarée ; disques découpés (`ovf:chunkSize`) refusés.
- **Firmware** : en mode `auto`, celui déclaré par la VM (UEFI/BIOS) est utilisé ;
  une incohérence avec la table de partitions est signalée.
- **OS** : un OS déclaré différent de celui choisi déclenche un avertissement.
- **Autres disques** : listés en avertissement (à importer séparément en volumes
  Block Storage) — seul le disque de démarrage devient une image Glance.
- **Espace disque** : l'archive puis le disque extrait sont stockés temporairement
  (archive supprimée après extraction ; marge ×1,6 pour une OVA, ×2,5 pour un vzdump compressé).

Non supporté : sauvegardes de **conteneurs LXC** (`vzdump-lxc-*.tar.*`, signalées
non migrables dans l'explorateur) et format **Proxmox Backup Server** (dédupliqué,
à restaurer d'abord). Dépendances : `zstandard` (Python) et `lzop` (paquet système, inclus dans l'image Docker).

### Explorateur de buckets (VMware / Proxmox)

Onglet **Conversion → « Explorer les buckets »** :

1. Choisir un bucket parmi ceux accessibles avec les credentials du profil actif
   (`GET /api/s3/buckets` ; le bucket configuré est toujours proposé, même sans droit `ListBuckets`).
2. Naviguer dans les dossiers (fil d'Ariane) ou activer la **recherche récursive**
   pour lister toutes les images de l'arborescence (`GET /api/s3/browse`, paginé).
3. Filtrer par plateforme. La plateforme est déduite du nom :

   | Objet | Plateforme | Migrable |
   |-------|------------|----------|
   | `*.vmdk` | VMware | ✅ |
   | `*-flat.vmdk`, `*-delta.vmdk`, `*-sesparse.vmdk`, `*-000001.vmdk`, `*-ctk.vmdk`, `*-s001.vmdk` | VMware (fichier annexe) | ❌ (raison affichée) |
   | `vm-<vmid>-disk-<n>.qcow2`, `base-<vmid>-disk-<n>.qcow2`, `…/images/<vmid>/*.qcow2` | Proxmox VE (n° de VM affiché) | ✅ |
   | autre `*.qcow2` | KVM générique | ✅ |
   | `*.ova` | VMware (archive) | ✅ |
   | `*.ovf` seul | VMware | ❌ (migrer l'`.ova`) |
   | `vzdump-qemu-<vmid>-*.vma[.zst\|.gz\|.lzo]` | Proxmox VE (sauvegarde, n° de VM affiché) | ✅ |
   | `vzdump-lxc-<vmid>-*.tar.*` | Proxmox VE (conteneur) | ❌ |

4. **Pré-vérifier** une image ou toute la sélection (`POST /api/conversion/preflight`) :
   seul le premier Mo est lu (requête *Range*) pour contrôler format réel, sous-format
   VMDK, backing file / chiffrement QCOW2 et taille virtuelle.
5. Cocher des images (éventuellement dans **plusieurs buckets**), régler les options
   communes (OS, bus, firmware, RAM, suffixe) puis **Migrer** : une tâche par image,
   avec le bucket source mémorisé (`bucket` dans `POST /api/conversion/start`, rapport HTML).

Les buckets explorés doivent appartenir au **même compte Object Storage** que le profil
(mêmes credentials, même région/endpoint). Les sauvegardes Proxmox `vzdump`
(`.vma.zst`) et les archives `.ova` ne sont pas des disques directement migrables.

### Compatibilité des images source

Les contrôles sont exécutés **du moins coûteux au plus coûteux** ; tout contrôle
**bloquant** interrompt la migration avec un message explicite (visible dans l'UI,
le rapport HTML et la notification de fin).

| Étape | Contrôle | Niveau |
|-------|----------|--------|
| Requête | Extension `.vmdk` / `.qcow2`, nom sans `/` ni `..`, bus (`scsi`/`virtio`/`ide`), OS, firmware (`auto`/`bios`/`uefi`), tailles ≥ 0 | 400 / 422 |
| **Pré-vol** (1 Mo lu par requête *Range*, **avant** téléchargement) | Signature réelle = extension (refus d'un raw, VHD(X), VDI… renommé) | ⛔ |
| | VMDK : sous-format `monolithicSparse` / `streamOptimized` uniquement ; refus des VMDK **multi-fichiers** (descripteur + `-flat`/`-s001`), des **deltas de snapshot** (`parentCID`, `vmfsSparse`, `seSparse`) et des extents externes | ⛔ |
| | QCOW2 : version 2/3 ; refus **backing file**, **data-file externe**, **chiffrement**, image marquée **corrompue**, *features* inconnues | ⛔ |
| | QCOW2 : snapshots internes (non migrés), image *dirty* | ⚠️ |
| Téléchargement | Taille reçue = taille annoncée par S3 (fichier complet) | ⛔ |
| Source | `qemu-img info` (format imposé, borné CPU/mémoire via `prlimit`) : cohérence de la taille virtuelle, absence de fichier externe | ⛔ |
| | `qemu-img check` : corruption de métadonnées ⛔ ; clusters orphelins ⚠️ | ⛔ / ⚠️ |
| Conversion | `qemu-img compare` source ↔ QCOW2 (désactivable : `VERIFY_CONVERSION=false`) | ⛔ |
| | QCOW2 produit autonome, taille virtuelle identique, `qemu-img check` | ⛔ |
| Démarrage | Table de partitions MBR/GPT ; **firmware détecté** (GPT + ESP sans partition BIOS boot → UEFI) → `hw_firmware_type=uefi` + `hw_machine_type=q35` | ℹ️ / ⚠️ |
| | Firmware forcé différent du firmware détecté ; disque sans table de partitions | ⚠️ |
| | Windows sur bus VirtIO : pilotes `vioscsi`/`viostor`/`NetKVM` requis ; Linux : modules virtio dans l'initramfs | ⚠️ / ℹ️ |
| Dimensionnement | `min_disk` = taille virtuelle **arrondie au Go supérieur** (Nova refuse un flavor plus petit) ; réduction (`--shrink`) **seulement si toutes les partitions tiennent** dans le disque cible, sinon taille d'origine conservée | ⚠️ |
| Glance | Attente de l'état `active` (`GLANCE_ACTIVE_TIMEOUT_SECONDS`), refus si `killed` ; **taille + MD5 + SHA-512** de l'image stockée comparés au fichier envoyé (calculés pendant l'envoi) — image supprimée en cas d'écart | ⛔ |

**Préparer une VM VMware** : consolider les snapshots, désinstaller VMware Tools,
installer `qemu-guest-agent` et — sous Windows — les pilotes **virtio-win** avant
l'export ; exporter en **OVF/OVA** (disque `streamOptimized`) ou en fichier unique
(`vmware-vdiskmanager -r src.vmdk -t 0 dst.vmdk`).
**Préparer un QCOW2** : l'aplatir s'il dépend d'un fichier de base
(`qemu-img convert -O qcow2 src.qcow2 flat.qcow2`).

> Sécurité : aucun appel à `qemu-img` n'est fait avant validation de l'en-tête en
> Python pur ; le format est toujours imposé (`-f`) et l'inspection est bornée en
> ressources — protection contre les images forgées (lecture de fichiers de l'hôte
> via backing/extents, cf. CVE-2024-32498).

Variables associées (`backend/.env.example`) : `VERIFY_CONVERSION`,
`QEMU_INSPECT_CPU_SECONDS`, `QEMU_INSPECT_MEMORY_MB`, `PREFLIGHT_HEADER_BYTES`,
`GLANCE_ACTIVE_TIMEOUT_SECONDS`.

> Le préfixe S3 historique `vmdk-uploads/` est conservé pour les deux formats
> (compatibilité avec les objets déjà uploadés).

### Profils clients (multi-tenant MSP)

Un prestataire (MSP) gérant plusieurs clients peut **cloisonner les credentials
par client** au lieu d'un jeu global partagé. Chaque **profil** possède son propre
couple Object Storage + OpenStack ; le **profil actif** alimente de façon
transparente les services S3/Glance (les caches de connexion s'invalident
automatiquement au changement de profil).

- Sélecteur de profil en tête de l'étape « Configuration » : créer, basculer, supprimer.
- Le profil est **tracé sur chaque tâche** et apparaît dans le rapport de migration.
- Le profil `default` est toujours présent et non supprimable.

> Le cloisonnement repose sur un **profil actif** : basculer de profil oriente les
> opérations suivantes vers les credentials du client concerné. Voir la roadmap
> ([IMPROVEMENTS.md](IMPROVEMENTS.md)) pour l'isolation stricte par tâche.

### Volumétrie du disque de conversion

Chaque migration télécharge la source dans `TEMP_DIR` puis y écrit le QCOW2 :
le serveur refuse de la lancer si l'espace libre est inférieur à **2,5 fois** la
taille de la source (davantage pour une archive OVA ou vzdump, dont le disque
est extrait). L'écran **Conversion** montre cette règle **avant** le lancement :

- la carte **« Disque de conversion »** affiche l'espace libre et le total, une
  jauge (occupé, conversions en cours, besoin de la migration choisie), la
  source sélectionnée et sa taille, le besoin estimé et l'espace libre après la
  migration, puis le verdict « Assez d'espace » ou « Espace insuffisant ». Dans
  ce dernier cas, le bouton de lancement est désactivé ; le contrôle du serveur
  reste la vraie garde. Si la taille de la source n'est pas connue de l'écran
  (clé saisie à la main, absente de la liste), un texte neutre remplace le verdict ;
- une **pastille « Disque : N Go libres »** dans l'en-tête, orange sous 10 %
  libres ou sous 50 Go, rafraîchie toutes les 60 s, à chaque changement d'étape
  et au retour sur l'onglet.

« Libre » s'entend **après** l'espace encore réservé par les conversions en
cours (réservation du pré-vol moins ce qui est déjà écrit dans leur répertoire
de travail). Ces réservations vivent en mémoire, comme le registre des tâches.
Source : `GET /api/system/storage` (`backend/app/routers/system.py`), protégée
comme les autres routes `/api/*` ; le facteur 2,5 est la constante
`DISK_SPACE_FACTOR` de `backend/app/services/conversion_service.py`, partagée
avec le contrôle du pré-vol.

### Intégrité & rapport de migration

- **Empreintes SHA-256** calculées sur le **fichier source** (VMDK/QCOW2, après téléchargement) et
  sur le **QCOW2** (juste avant l'import Glance, après resize éventuel) — preuve de
  non-altération pour l'audit. Calcul par blocs (économe en mémoire) et
  **désactivable** via `COMPUTE_CHECKSUMS=false` pour les très gros disques.
- **Rapport HTML autonome** (`GET /api/conversion/tasks/{id}/report`, `?download=1`
  pour le téléchargement) — imprimable en PDF par le navigateur. Il rappelle la
  **résidence des données** (région OVHcloud en France/UE, conformité RGPD),
  récapitule les tailles/dimensionnement/firmware, et inclut une section **Intégrité** avec
  les empreintes SHA-256 et une section **Contrôles de compatibilité**. Livrable client / trace d'audit.

### Notifications de fin de migration

Les migrations durent souvent plusieurs heures : une notification **best-effort**
est envoyée dès qu'une tâche se termine (succès/échec). L'envoi n'échoue **jamais**
le pipeline.

- **Webhook** Slack / Microsoft Teams / JSON générique (format auto-détecté depuis l'URL).
- **E-mail** via SMTP (optionnel).
- Configurable par variables d'environnement **et à chaud** via l'UI /
  `POST /api/settings/notifications`, avec un bouton **Tester**.

### API Endpoints

| Méthode | Endpoint | Description |
|---------|----------|-------------|
| `GET`  | `/health` | Healthcheck |
| `GET`  | `/api/auth/config` | Méthodes de connexion activées (`github_enabled`, `local_enabled`) |
| `POST` | `/api/auth/login` | Connexion par identifiant / mot de passe (comptes locaux) |
| `GET`  | `/api/auth/github/login` | Démarrer la connexion GitHub (OAuth) |
| `GET`  | `/api/auth/github/callback` | Callback OAuth GitHub |
| `GET`  | `/api/auth/me` | Utilisateur connecté |
| `POST` | `/api/auth/logout` | Se déconnecter |
| `POST` | `/api/settings/s3` | Configurer credentials Object Storage |
| `POST` | `/api/settings/ovh` | Configurer credentials OpenStack |
| `POST` | `/api/settings/all` | Configurer S3 + OVH en une requête |
| `GET`  | `/api/settings/status` | État de la configuration (sans secrets) |
| `POST` | `/api/settings/disconnect` | Déconnexion : effacer les identifiants du profil actif |
| `POST` | `/api/settings/test/s3` | Tester la connexion Object Storage (+ CORS) |
| `POST` | `/api/settings/test/ovh` | Tester la connexion OpenStack |
| `GET`  | `/api/settings/profiles` | Lister les profils clients (multi-tenant) |
| `POST` | `/api/settings/profiles` | Créer (et activer) un profil client |
| `POST` | `/api/settings/profiles/select` | Activer un profil client existant |
| `DELETE` | `/api/settings/profiles/{name}` | Supprimer un profil client |
| `GET`  | `/api/settings/notifications` | État des notifications de fin |
| `POST` | `/api/settings/notifications` | Configurer les notifications (runtime) |
| `POST` | `/api/settings/notifications/test` | Envoyer une notification de test |
| `POST` | `/api/s3/presigned-url` | Générer URL pré-signée PUT |
| `POST` | `/api/s3/multipart/init` | Initialiser upload multipart |
| `POST` | `/api/s3/multipart/complete` | Finaliser upload multipart |
| `POST` | `/api/s3/multipart/refresh-urls` | Régénérer les URLs de parties expirées |
| `POST` | `/api/s3/multipart/abort` | Annuler un upload multipart |
| `POST` | `/api/s3/multipart/cleanup` | Nettoyer les uploads multipart orphelins |
| `GET`  | `/api/s3/objects` | Lister les images `.vmdk` / `.qcow2` dans S3 |
| `POST` | `/api/conversion/start` | Lancer une migration (`.vmdk` / `.qcow2`, `firmware`: auto/bios/uefi, `bucket` optionnel) |
| `POST` | `/api/conversion/preflight` | Pré-vérifier une image (en-tête seul, sans migration) |
| `GET`  | `/api/conversion/capabilities` | Disponibilité de virt-v2v, virtio-win, rhsrvany, KVM |
| `GET`  | `/api/s3/buckets` | Lister les buckets accessibles |
| `GET`  | `/api/s3/browse` | Parcourir un bucket (`bucket`, `prefix`, `recursive`, `continuation_token`) |
| `GET`  | `/api/conversion/tasks/{id}` | Statut d'une tâche |
| `GET`  | `/api/conversion/tasks/{id}/events` | Flux SSE d'avancement (temps réel) |
| `GET`  | `/api/conversion/tasks/{id}/report` | Rapport de migration (HTML imprimable / PDF) |
| `GET`  | `/api/conversion/tasks` | Lister toutes les tâches |
| `GET`  | `/api/conversion/flavors` | Lister les flavors OVHcloud (Nova) |
| `GET`  | `/api/system/storage` | Volumétrie de `TEMP_DIR` (total, occupé, libre, réservé par les conversions en cours) ; avec `?name=…&size=…`, besoin estimé de ces sources |

---

## Authentification (obligatoire)

L'application **refuse de démarrer** si aucune authentification n'est
configurée : il faut un jeton d'API (`API_TOKEN`), l'OAuth GitHub ou des
comptes locaux (`LOCAL_USERS_FILE`), décrits ci-dessous, seuls ou combinés. Le message d'erreur au démarrage rappelle les
variables attendues. Quand l'OAuth est activée, la liste blanche
`GITHUB_ALLOWED_LOGINS` est **obligatoire** : sans elle, le démarrage échoue
aussi (sinon tout compte GitHub pourrait se connecter).

Sur un poste de développement seulement, `ALLOW_UNAUTHENTICATED_DEV=1` rétablit
le mode ouvert (toutes les routes `/api/*` sans authentification) et affiche un
avertissement au démarrage. Ne jamais l'utiliser sur une instance joignable.

### Connexion GitHub

Une page de connexion **« Se connecter avec GitHub »** protège l'application
lorsque l'OAuth est configurée.

1. Créer une **OAuth App** sur <https://github.com/settings/developers>
   - *Authorization callback URL* : `https://<votre-domaine>/api/auth/github/callback`
2. Renseigner les variables (cf. `backend/.env.example`) :

   ```env
   GITHUB_CLIENT_ID=...
   GITHUB_CLIENT_SECRET=...
   SESSION_SECRET=<clé aléatoire ≥ 32 caractères>
   # Obligatoire : comptes autorisés à se connecter
   GITHUB_ALLOWED_LOGINS=alice,bob
   ```

Une fois activé, toutes les routes `/api/*` (hors `/api/auth/*`) exigent une
session GitHub valide. Le **jeton d'API** (`API_TOKEN` → en-tête `X-API-Token`)
reste accepté en parallèle pour les accès programmatiques.

### Comptes locaux (identifiant / mot de passe)

Pour les opérateurs sans compte GitHub, l'écran de connexion propose aussi un
formulaire **Identifiant / Mot de passe**. Il n'y a **pas d'inscription** : les
comptes sont déclarés côté serveur, dans un fichier JSON désigné par
`LOCAL_USERS_FILE`. Si GitHub n'est pas configuré, seul ce formulaire s'affiche.

1. Fabriquer l'empreinte du mot de passe (12 caractères minimum ; saisie
   masquée et confirmée dans un terminal, sinon première ligne de l'entrée
   standard) :

   ```bash
   cd backend && python -m app.hash_password
   # ou, image déjà construite :
   docker compose run --rm --no-deps backend python -m app.hash_password
   ```

   Le résultat ressemble à `scrypt$32768$8$1$<sel>$<empreinte>` : scrypt de la
   bibliothèque standard, sel aléatoire, paramètres inclus dans l'empreinte.

2. Écrire le fichier, **hors suivi git** (par exemple `./secrets/local_users.json` :
   le dossier `secrets/` est ignoré par `.gitignore`) :

   ```json
   [
     {"username": "operateur1", "passwordHash": "scrypt$32768$8$1$…$…"},
     {"username": "operateur2", "passwordHash": "scrypt$32768$8$1$…$…"}
   ]
   ```

3. Le monter en **secret Docker** et pointer la variable dessus, dans
   `docker-compose.yml` :

   ```yaml
   services:
     backend:
       environment:
         - LOCAL_USERS_FILE=/run/secrets/local_users.json
       secrets:
         - local_users.json

   secrets:
     local_users.json:
       file: ./secrets/local_users.json
   ```

   Avec Compose sans Swarm, le fichier est monté tel quel : il doit être lisible
   par l'utilisateur du conteneur (`appuser`, uid 10001, `backend/Dockerfile`).
   Sinon la connexion locale reste désactivée et le journal dit « illisible ».

Comportement :

- Le fichier est **relu quand il change** : ajouter un compte ne demande pas de
  redémarrage, et **retirer une ligne coupe l'accès** du compte à sa requête
  suivante, même si son cookie de session est encore valide.
- Un fichier absent, illisible, mal formé ou sans compte valide **désactive** la
  connexion locale, avec un message dans les journaux qui ne cite jamais son
  contenu. Une entrée invalide est ignorée (journal : « entrée n°… ignorée »),
  les autres restent utilisables.
- Une session locale donne **les mêmes droits** qu'une session GitHub autorisée.
  `GET /api/auth/me` renvoie `{"login", "name", "avatar_url": null, "provider": "local"}`.
- Identifiant inconnu et mauvais mot de passe reçoivent la **même réponse 401** ;
  pour un identifiant inconnu, un scrypt factice est calculé pour que le temps de
  réponse ne révèle pas si le compte existe.
- **5 échecs en 15 minutes**, par identifiant **ou** par adresse IP, bloquent la
  connexion (429 et en-tête `Retry-After`), même avec le bon mot de passe.
  Les compteurs sont **en mémoire, par processus** : ils repartent de zéro au
  redémarrage et ne sont pas partagés entre plusieurs workers uvicorn.
  Derrière un reverse proxy, lancer uvicorn avec `--proxy-headers
  --forwarded-allow-ips=<ip du proxy>`, sinon tous les utilisateurs partagent
  l'adresse du proxy et cinq échecs bloquent tout le monde.
- `SESSION_SECRET` signe aussi ces sessions : le changer en production.

---

## Profils clients (multi-tenant MSP)

Un prestataire (MSP) gérant plusieurs clients peut **cloisonner les credentials
par client** au lieu d'un jeu global partagé. Chaque **profil** possède son propre
couple Object Storage + OpenStack ; le **profil actif** alimente de façon
transparente les services S3/Glance (les caches de connexion s'invalident
automatiquement au changement de profil).

- Sélecteur de profil en tête de l'étape « Configuration » : créer, basculer, supprimer.
- Le profil est **tracé sur chaque tâche** et apparaît dans le rapport de migration.
- Le profil `default` est toujours présent et non supprimable.

> Le **profil actif est propre à chaque session** (cookie de session du
> navigateur) : basculer de profil n'oriente que les opérations suivantes **de
> cet opérateur** vers les credentials du client concerné ; les autres opérateurs
> gardent le leur. Une session neuve démarre sur `default`.
>
> La liste des tâches, leur suivi (SSE) et les rapports sont **limités aux
> profils que la session a créés ou sélectionnés** (plus `default`). Ce n'est
> pas un contrôle d'accès : tout utilisateur authentifié peut encore
> sélectionner n'importe quel profil. Un client HTTP sans cookie (jeton d'API)
> travaille sur `default`. Voir la roadmap
> ([IMPROVEMENTS.md](IMPROVEMENTS.md)) pour l'isolation stricte par tâche.

---

## Intégrité & rapport de migration

- Thème clair (fond gris léger avec dégradés radiaux doux), cartes blanches à coins arrondis et ombres légères.
- **Stepper horizontal numéroté** guidant les 3 étapes du workflow, avec progression animée et coche de validation.
- Badges d'icônes arrondis à teinte douce (vert émeraude pour le primaire, bleu pour le stockage, indigo pour OVH).
- Barre supérieure sticky avec logo et pastilles de statut (Config / Upload).

**Design system** centralisé dans `tailwind.config.js` (palettes `brand` / `accent` / `ovh`, ombres `card`) et `src/index.css` (classes utilitaires `.card`, `.input-field`, `.field-label`, `.icon-badge`).

### Stack technique

| Composant | Technologie |
|-----------|-------------|
| Backend | Python 3.12, FastAPI, Uvicorn |
| Frontend | React 18, Tailwind CSS 3, Vite 6, lucide-react |
| Object Storage SDK | boto3 (S3-compatible) |
| OpenStack SDK | openstacksdk |
| Conversion | qemu-img (qemu-utils) |
| Conteneurisation | Docker, Docker Compose |

### Structure du projet

```

**Destinations internes refusées (SEC-20).** Le webhook, l'`auth_url` Keystone
et l'`endpoint_url` S3 sont des URL saisies par l'utilisateur et appelées par le
serveur : elles n'acceptent que `http`/`https` et ne joignent jamais une adresse
privée, de boucle locale, lien-local (dont `169.254.169.254`), multicast ou
réservée, ni à la saisie (réponse 422), ni à l'usage (après résolution DNS). Le
webhook se connecte à l'adresse vérifiée et ne suit aucune redirection : donner
l'URL finale. Les endpoints OVHcloud par défaut ne sont pas concernés. Pour un
webhook, un Keystone ou un S3 interne légitime, les déclarer dans
`SSRF_ALLOWLIST` (noms exacts, suffixes `*.exemple.fr`, adresses ou réseaux CIDR,
séparés par des virgules), par exemple `SSRF_ALLOWLIST=keystone.interne,10.20.0.0/16`.

---

## Tests & qualité

```bash
# Backend : lint + tests
cd backend && ruff check app tests && pytest -q

# Frontend : tests + build
cd frontend && npm test && npm run build
```

### Améliorations & optimisations

Ce POC est fonctionnel. Les pistes d'amélioration (sécurité, performance, robustesse,
scalabilité, UX, qualité) sont détaillées et priorisées dans **[IMPROVEMENTS.md](IMPROVEMENTS.md)**.

## Licence

Propriétaire — usage interne opensaas88.
