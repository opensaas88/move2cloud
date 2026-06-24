# Cloud Migration Tool — VMDK → OVHcloud

> **POC** pour migrer des images disque VMware (`.vmdk`) vers OVHcloud Public Cloud via Object Storage (S3-compatible), conversion QCOW2, et import automatique dans Glance.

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
- Les fichiers VMDK à migrer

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
│   │   │   ├── settings.py      # Endpoints configuration & tests connexion
│   │   │   ├── s3.py            # Endpoints upload S3 (presigned / multipart)
│   │   │   └── conversion.py    # Endpoints conversion & flavors
│   │   └── services/
│   │       ├── s3_service.py    # Logique S3 (presigned URLs, multipart, CORS)
│   │       ├── glance_service.py # Import OpenStack Glance + flavors Nova
│   │       └── conversion_service.py # Pipeline VMDK → QCOW2 → Glance
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── App.jsx              # Composant racine (stepper + workflow)
│   │   ├── index.css            # Design system (thème clair, utilitaires)
│   │   ├── components/
│   │   │   ├── Settings.jsx     # Formulaire credentials
│   │   │   ├── Upload.jsx       # Upload VMDK (drag & drop)
│   │   │   └── TaskMonitor.jsx  # Suivi des conversions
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
2. **Uploader** un fichier `.vmdk` (drag & drop ou sélection) → envoi direct vers Object Storage (PUT simple < 5 Go, multipart au-delà).
3. **Convertir & Importer** → le backend télécharge le VMDK, le convertit en QCOW2 (compressé), ajuste éventuellement la taille virtuelle (flavor cible), puis l'importe dans Glance.
4. **Vérifier** l'image dans votre console OVHcloud Public Cloud.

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
| `POST` | `/api/s3/presigned-url` | Générer URL pré-signée PUT |
| `POST` | `/api/s3/multipart/init` | Initialiser upload multipart |
| `POST` | `/api/s3/multipart/complete` | Finaliser upload multipart |
| `POST` | `/api/s3/multipart/abort` | Annuler un upload multipart |
| `GET`  | `/api/s3/objects` | Lister les VMDK dans S3 |
| `POST` | `/api/conversion/start` | Lancer une conversion |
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

## Améliorations & optimisations

Ce POC est fonctionnel. Les pistes d'amélioration (sécurité, performance, robustesse,
scalabilité, UX, qualité) sont détaillées et priorisées dans **[IMPROVEMENTS.md](IMPROVEMENTS.md)**.
