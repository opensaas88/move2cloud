# Cloud Migration Tool — VMDK → OVHcloud

> **POC** pour migrer des images disque VMware (`.vmdk`) vers OVHcloud Public Cloud via Object Storage (S3-compatible), conversion QCOW2, et import automatique dans Glance.

---

## Architecture

```
┌──────────────┐    Pre-signed URL PUT    ┌──────────────────┐
│   Navigateur │ ────────────────────────→ │  OVH Object      │
│   (React)    │                           │  Storage (S3)    │
└──────┬───────┘                           │  sbg/rbx/gra     │
       │ API REST                          └─────┬────────────┘
       ▼                                         │
┌──────────────┐     qemu-img convert      ┌────▼──────┐
│   FastAPI    │ ────────────────────────→  │  .vmdk    │
│   Backend    │                            │   ↓       │
│              │     Upload QCOW2           │  .qcow2   │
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
- Les propriétés Glance `hw_disk_bus=scsi` et `hw_scsi_model=virtio-scsi` sont appliquées automatiquement.

---

## Stack technique

| Composant | Technologie |
|-----------|-------------|
| Backend | Python 3.12, FastAPI, Uvicorn |
| Frontend | React 18, Tailwind CSS, Vite |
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
cd cloud-migration-app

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

---

## Structure du projet

```
cloud-migration-app/
├── backend/
│   ├── app/
│   │   ├── main.py              # Point d'entrée FastAPI
│   │   ├── config.py            # Configuration & stockage credentials
│   │   ├── models/
│   │   │   └── schemas.py       # Modèles Pydantic (validation)
│   │   ├── routers/
│   │   │   ├── settings.py      # Endpoints configuration
│   │   │   ├── s3.py            # Endpoints upload S3
│   │   │   └── conversion.py    # Endpoints conversion
│   │   └── services/
│   │       ├── s3_service.py    # Logique S3 (presigned URLs, multipart)
│   │       ├── glance_service.py # Import OpenStack Glance
│   │       └── conversion_service.py # Pipeline VMDK → QCOW2
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── App.jsx              # Composant racine (workflow)
│   │   ├── components/
│   │   │   ├── Settings.jsx     # Formulaire credentials
│   │   │   ├── Upload.jsx       # Upload VMDK (drag & drop)
│   │   │   └── TaskMonitor.jsx  # Suivi des conversions
│   │   └── api/
│   │       └── client.js        # Client API axios
│   ├── package.json
│   └── tailwind.config.js
├── docker-compose.yml
└── README.md
```

---

## Workflow d'utilisation

1. **Configurer** les credentials OVH Object Storage et OVH OpenStack dans l'onglet "Configuration"
2. **Uploader** un fichier `.vmdk` (drag & drop ou sélection) → envoi direct vers Object Storage
3. **Convertir** → le backend télécharge le VMDK, le convertit en QCOW2, et l'importe dans Glance
4. **Vérifier** l'image dans votre console OVHcloud Public Cloud

---

## API Endpoints

| Méthode | Endpoint | Description |
|---------|----------|-------------|
| `POST` | `/api/settings/s3` | Configurer credentials Object Storage |
| `POST` | `/api/settings/ovh` | Configurer credentials OpenStack |
| `POST` | `/api/settings/test/s3` | Tester la connexion Object Storage |
| `POST` | `/api/settings/test/ovh` | Tester la connexion OpenStack |
| `POST` | `/api/s3/presigned-url` | Générer URL pré-signée PUT |
| `POST` | `/api/s3/multipart/init` | Initialiser upload multipart |
| `POST` | `/api/s3/multipart/complete` | Finaliser upload multipart |
| `GET`  | `/api/s3/objects` | Lister les VMDK dans S3 |
| `POST` | `/api/conversion/start` | Lancer une conversion |
| `GET`  | `/api/conversion/tasks/{id}` | Statut d'une tâche |
| `GET`  | `/api/conversion/tasks` | Lister toutes les tâches |

---

## Considérations de production

Ce POC est fonctionnel mais nécessiterait les améliorations suivantes pour la production :

- **Persistance des tâches** : Utiliser Redis ou PostgreSQL au lieu de la mémoire
- **File de tâches** : Remplacer `asyncio.create_task` par Celery + Redis pour la scalabilité
- **Sécurité** : Stocker les credentials dans un vault (HashiCorp Vault, AWS Secrets Manager)
- **Monitoring** : Ajouter Prometheus + Grafana pour le suivi des conversions
- **Stockage** : Monter un volume NFS ou un disque SSD dédié pour les fichiers temporaires
- **Authentification** : Ajouter OAuth2/OIDC pour sécuriser l'accès à l'application
