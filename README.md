# Cloud Migration Tool — VMDK / QCOW2 / OVA / vzdump → OVHcloud

> **POC** pour migrer des images disque VMware (`.vmdk`, archives `.ova`) ou Proxmox / KVM (`.qcow2`, sauvegardes `vzdump`) vers OVHcloud Public Cloud via Object Storage (S3-compatible), contrôles de compatibilité, conversion QCOW2, et import automatique dans Glance.

---

## Fonctionnalités clés

- 🖥️ **Upload direct navigateur → Object Storage** via URLs pré-signées (PUT simple < 5 Go, multipart parallélisé au-delà), avec **régénération des URLs** expirées et **annulation** d'upload.
- 🗂️ **Explorateur de buckets** : parcourir les buckets du compte Object Storage (dossiers ou recherche récursive), repérer les images **VMware** (`.vmdk`) et **Proxmox / KVM** (`.qcow2`), les **pré-vérifier** sans téléchargement puis migrer la sélection (multi-buckets) — cf. [§ Explorateur](#explorateur-de-buckets-vmware--proxmox).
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

---

## Architecture

```
┌──────────────┐    Pre-signed URL PUT    ┌──────────────────┐
│   Navigateur │ ────────────────────────→ │  OVH Object      │
│   (React)    │                           │  Storage (S3)    │
└──────┬───────┘                           │  gra/sbg/rbx     │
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
- OVHcloud Object Storage est **compatible S3** (endpoints : `s3.gra.io.cloud.ovh.net`, `s3.sbg.io.cloud.ovh.net`, `s3.rbx.io.cloud.ovh.net`).
- La conversion est exécutée en **tâche de fond** (`asyncio.create_task`) → pas de timeout HTTP.
- L'import Glance se fait via l'**API REST directe** (`PUT /v2/images/{id}/file`) pour contourner une validation `disk_format` défaillante de certaines versions d'`openstacksdk`.
- Les propriétés Glance `hw_disk_bus=scsi`, `hw_scsi_model=virtio-scsi`, `hw_vif_model=virtio`, `hw_qemu_guest_agent=yes` sont appliquées automatiquement.

---

## Interface (look & feel)

L'UI adopte un **design clair et épuré** de type tableau de bord :

- Thème clair (fond gris léger avec dégradés radiaux doux), cartes blanches à coins arrondis et ombres légères.
- **Stepper horizontal numéroté** guidant les 3 étapes du workflow, avec progression animée et coche de validation.
- Badges d'icônes arrondis à teinte douce (vert émeraude pour le primaire, bleu pour le stockage, indigo pour OVH).
- Barre supérieure sticky avec logo et pastilles de statut (Config / Upload).

**Design system** centralisé dans `tailwind.config.js` (palettes `brand` / `accent` / `ovh`, ombres `card`) et `src/index.css` (classes utilitaires `.card`, `.input-field`, `.field-label`, `.icon-badge`).

---

## Stack technique

| Composant | Technologie |
|-----------|-------------|
| Backend | Python 3.12, FastAPI, Uvicorn |
| Frontend | React 18, Tailwind CSS 3, Vite 6, lucide-react |
| Object Storage SDK | boto3 (S3-compatible) |
| OpenStack SDK | openstacksdk |
| Conversion | qemu-img (qemu-utils) |
| Conteneurisation | Docker, Docker Compose |

---

## Prérequis

- **Docker** et **Docker Compose** installés
- Un **conteneur OVH Object Storage** (S3-compatible) avec des credentials (Access Key / Secret Key)
- Un **projet OVHcloud Public Cloud** avec un utilisateur OpenStack
- Les images à migrer : `.vmdk` (monolithicSparse ou streamOptimized, fichier unique), `.qcow2` (autonome), archive `.ova` ou sauvegarde Proxmox `vzdump` (`.vma[.zst|.gz|.lzo]`)
- Côté backend (hors Docker) : `qemu-utils` ≥ 6 (`qemu-img`) et `prlimit` (util-linux) pour borner l'inspection des fichiers

---

## Lancement rapide

### Avec Docker Compose (recommandé)

```bash
# Cloner le projet
git clone <repo-url>
cd cloud-migration-app-vmware-openstack

# Lancer les services
docker compose up --build

# Accéder à l'application
# Frontend : http://localhost:5173
# API docs : http://localhost:8000/docs
```

### Sans Docker (développement)

```bash
# ── Backend ──
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# Installer qemu-utils (Ubuntu/Debian)
sudo apt install qemu-utils
uvicorn app.main:app --reload --port 8000

# ── Frontend (dans un autre terminal) ──
cd frontend
npm install
npm run dev
```

> En dev hors Docker, le proxy Vite cible `http://backend:8000` (nom de service Docker).
> Adaptez `frontend/vite.config.js` (`server.proxy['/api'].target`) vers `http://localhost:8000` si besoin.

---

## Structure du projet

```
cloud-migration-app-vmware-openstack/
├── backend/
│   ├── app/
│   │   ├── main.py              # Point d'entrée FastAPI (CORS, routers, health)
│   │   ├── config.py            # Configuration & stockage credentials (mémoire)
│   │   ├── models/
│   │   │   └── schemas.py       # Modèles Pydantic (validation)
│   │   ├── routers/
│   │   │   ├── auth.py          # Authentification GitHub OAuth2
│   │   │   ├── settings.py      # Config, tests connexion, profils, notifications
│   │   │   ├── s3.py            # Endpoints upload S3 (presigned / multipart)
│   │   │   └── conversion.py    # Endpoints conversion, rapport & flavors
│   │   └── services/
│   │       ├── s3_service.py    # Logique S3 (presigned URLs, multipart, CORS)
│   │       ├── glance_service.py # Import OpenStack Glance + flavors Nova
│   │       ├── conversion_service.py # Pipeline VMDK/QCOW2 → QCOW2 → Glance (+ SHA-256)
│   │       ├── disk_inspection.py # Contrôles de compatibilité (en-têtes, qemu-img, MBR/GPT)
│   │       ├── archive_extraction.py # Extraction OVA (OVF/manifeste) et vzdump (lecteur VMA)
│   │       ├── image_catalog.py # Explorateur de buckets (classification VMware / Proxmox)
│   │       ├── report_service.py # Rapport de migration HTML (souveraineté)
│   │       └── notification_service.py # Notifications webhook / e-mail
│   ├── tests/                   # pytest (services + routers, TestClient)
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── App.jsx              # Composant racine (stepper + workflow)
│   │   ├── index.css            # Design system (thème clair, utilitaires)
│   │   ├── components/
│   │   │   ├── Login.jsx            # Page de connexion GitHub
│   │   │   ├── SovereigntyBanner.jsx # Bandeau souveraineté des données
│   │   │   ├── ProfileSelector.jsx  # Sélecteur de profil client (multi-tenant)
│   │   │   ├── Notifications.jsx     # Configuration des notifications
│   │   │   ├── Settings.jsx     # Formulaire credentials
│   │   │   ├── Upload.jsx       # Upload .vmdk / .qcow2 (drag & drop)
│   │   │   ├── BucketBrowser.jsx # Explorateur de buckets (VMware / Proxmox)
│   │   │   └── TaskMonitor.jsx  # Suivi des conversions (SSE, lot, rapport)
│   │   ├── utils/               # cost.js, format.js, disk.js, sovereignty.js (+ tests)
│   │   └── api/
│   │       └── client.js        # Client API axios
│   ├── package.json · tailwind.config.js · vite.config.js
│   └── Dockerfile               # Build multi-stage (Node → Nginx)
├── docker-compose.yml
├── IMPROVEMENTS.md              # Roadmap des améliorations & optimisations
└── README.md
```

---

## Workflow d'utilisation

1. **Configurer** les credentials OVH Object Storage et OVH OpenStack dans l'étape « Configuration » (test de connexion + configuration CORS automatique du bucket).
2. **Uploader** un fichier `.vmdk` ou `.qcow2` (drag & drop ou sélection) → envoi direct vers Object Storage (PUT simple < 5 Go, multipart au-delà).
3. **Convertir & Importer** → le backend contrôle l'image (pré-vol sur l'en-tête, puis contrôles complets), la convertit en QCOW2 normalisé (compressé), vérifie la conversion bit à bit, détecte le firmware (BIOS/UEFI), ajuste la taille virtuelle si c'est sûr, puis l'importe dans Glance et vérifie son intégrité.
4. **Consulter** les contrôles de compatibilité dans la carte de la tâche (ou le rapport HTML) puis **vérifier** l'image dans votre console OVHcloud Public Cloud.

---

## Archives OVA et sauvegardes vzdump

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

---

## Explorateur de buckets (VMware / Proxmox)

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

---

## Compatibilité des images source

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

---

## API Endpoints

| Méthode | Endpoint | Description |
|---------|----------|-------------|
| `GET`  | `/health` | Healthcheck |
| `GET`  | `/api/auth/config` | Indique si la connexion GitHub est activée |
| `GET`  | `/api/auth/github/login` | Démarrer la connexion GitHub (OAuth) |
| `GET`  | `/api/auth/github/callback` | Callback OAuth GitHub |
| `GET`  | `/api/auth/me` | Utilisateur connecté |
| `POST` | `/api/auth/logout` | Se déconnecter |
| `POST` | `/api/settings/s3` | Configurer credentials Object Storage |
| `POST` | `/api/settings/ovh` | Configurer credentials OpenStack |
| `POST` | `/api/settings/all` | Configurer S3 + OVH en une requête |
| `GET`  | `/api/settings/status` | État de la configuration (sans secrets) |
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
| `GET`  | `/api/s3/buckets` | Lister les buckets accessibles |
| `GET`  | `/api/s3/browse` | Parcourir un bucket (`bucket`, `prefix`, `recursive`, `continuation_token`) |
| `GET`  | `/api/conversion/tasks/{id}` | Statut d'une tâche |
| `GET`  | `/api/conversion/tasks/{id}/events` | Flux SSE d'avancement (temps réel) |
| `GET`  | `/api/conversion/tasks/{id}/report` | Rapport de migration (HTML imprimable / PDF) |
| `GET`  | `/api/conversion/tasks` | Lister toutes les tâches |
| `GET`  | `/api/conversion/flavors` | Lister les flavors OVHcloud (Nova) |

---

## Authentification GitHub (optionnelle)

Une page de connexion **« Se connecter avec GitHub »** protège l'application
lorsque l'OAuth est configuré. Tant que `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET`
ne sont pas renseignés, l'application reste ouverte (mode dev).

1. Créer une **OAuth App** sur <https://github.com/settings/developers>
   - *Authorization callback URL* : `https://<votre-domaine>/api/auth/github/callback`
2. Renseigner les variables (cf. `backend/.env.example`) :

   ```env
   GITHUB_CLIENT_ID=...
   GITHUB_CLIENT_SECRET=...
   SESSION_SECRET=<clé aléatoire ≥ 32 caractères>
   # Optionnel : restreindre l'accès à certains comptes
   GITHUB_ALLOWED_LOGINS=alice,bob
   ```

Une fois activé, toutes les routes `/api/*` (hors `/api/auth/*`) exigent une
session GitHub valide. Le **jeton d'API** (`API_TOKEN` → en-tête `X-API-Token`)
reste accepté en parallèle pour les accès programmatiques.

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

> Le cloisonnement repose sur un **profil actif** : basculer de profil oriente les
> opérations suivantes vers les credentials du client concerné. Voir la roadmap
> ([IMPROVEMENTS.md](IMPROVEMENTS.md)) pour l'isolation stricte par tâche.

---

## Intégrité & rapport de migration

- **Empreintes SHA-256** calculées sur le **fichier source** (VMDK/QCOW2, après téléchargement) et
  sur le **QCOW2** (juste avant l'import Glance, après resize éventuel) — preuve de
  non-altération pour l'audit. Calcul par blocs (économe en mémoire) et
  **désactivable** via `COMPUTE_CHECKSUMS=false` pour les très gros disques.
- **Rapport HTML autonome** (`GET /api/conversion/tasks/{id}/report`, `?download=1`
  pour le téléchargement) — imprimable en PDF par le navigateur. Il rappelle la
  **résidence des données** (région OVHcloud en France/UE, conformité RGPD),
  récapitule les tailles/dimensionnement/firmware, et inclut une section **Intégrité** avec
  les empreintes SHA-256 et une section **Contrôles de compatibilité**. Livrable client / trace d'audit.

---

## Notifications de fin de migration

Les migrations durent souvent plusieurs heures : une notification **best-effort**
est envoyée dès qu'une tâche se termine (succès/échec). L'envoi n'échoue **jamais**
le pipeline.

- **Webhook** Slack / Microsoft Teams / JSON générique (format auto-détecté depuis l'URL).
- **E-mail** via SMTP (optionnel).
- Configurable par variables d'environnement **et à chaud** via l'UI /
  `POST /api/settings/notifications`, avec un bouton **Tester**.

```env
NOTIFY_WEBHOOK_URL=https://hooks.slack.com/services/...
NOTIFY_ON=all            # all | success | failure
# E-mail (optionnel) — nécessite un serveur SMTP
NOTIFY_EMAIL_TO=ops@exemple.fr
SMTP_HOST=smtp.exemple.fr
SMTP_PORT=587
SMTP_USER=...
SMTP_PASSWORD=...
```

---

## Tests & qualité

```bash
# Backend : lint + tests
cd backend && ruff check app tests && pytest -q

# Frontend : tests + build
cd frontend && npm test && npm run build
```

Les tests d'intégration `tests/test_qemu_integration.py` fabriquent de vraies
images VMDK/QCOW2 (MBR/GPT, UEFI, backing file, snapshots, corruption) et sont
ignorés si `qemu-img` n'est pas installé (`sudo apt install qemu-utils`).

La **CI GitHub Actions** (`.github/workflows/ci.yml`) installe `qemu-utils`, exécute
ces mêmes étapes plus un **scan de vulnérabilités Trivy** à chaque push / pull request.

---

## Améliorations & optimisations

Ce POC est fonctionnel. Les pistes d'amélioration (sécurité, performance, robustesse,
scalabilité, UX, qualité) sont détaillées et priorisées dans **[IMPROVEMENTS.md](IMPROVEMENTS.md)**.
