# Cloud Migration Tool — VMDK → OVHcloud

> **POC** pour migrer des images disque VMware (`.vmdk`) vers OVHcloud Public Cloud via Object Storage (S3-compatible), conversion QCOW2, et import automatique dans Glance.

---

## Fonctionnalités clés

- 🖥️ **Upload direct navigateur → Object Storage** via URLs pré-signées (PUT simple < 5 Go, multipart parallélisé au-delà), avec **régénération des URLs** expirées et **annulation** d'upload.
- 🔄 **Conversion VMDK → QCOW2** (`qemu-img`, compression & parallélisme configurables) puis **import Glance** avec les propriétés matérielles recommandées par OVH.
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
│   │   │   ├── auth.py          # Authentification GitHub OAuth2
│   │   │   ├── settings.py      # Config, tests connexion, profils, notifications
│   │   │   ├── s3.py            # Endpoints upload S3 (presigned / multipart)
│   │   │   └── conversion.py    # Endpoints conversion, rapport & flavors
│   │   └── services/
│   │       ├── s3_service.py    # Logique S3 (presigned URLs, multipart, CORS)
│   │       ├── glance_service.py # Import OpenStack Glance + flavors Nova
│   │       ├── conversion_service.py # Pipeline VMDK → QCOW2 → Glance (+ SHA-256)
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
│   │   │   ├── Upload.jsx       # Upload VMDK (drag & drop)
│   │   │   └── TaskMonitor.jsx  # Suivi des conversions (SSE, lot, rapport)
│   │   ├── utils/               # cost.js, format.js, sovereignty.js (+ tests)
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

- **Empreintes SHA-256** calculées sur le **VMDK source** (après téléchargement) et
  sur le **QCOW2** (juste avant l'import Glance, après resize éventuel) — preuve de
  non-altération pour l'audit. Calcul par blocs (économe en mémoire) et
  **désactivable** via `COMPUTE_CHECKSUMS=false` pour les très gros disques.
- **Rapport HTML autonome** (`GET /api/conversion/tasks/{id}/report`, `?download=1`
  pour le téléchargement) — imprimable en PDF par le navigateur. Il rappelle la
  **résidence des données** (région OVHcloud en France/UE, conformité RGPD),
  récapitule les tailles/dimensionnement, et inclut une section **Intégrité** avec
  les empreintes SHA-256. Livrable client / trace d'audit.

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

La **CI GitHub Actions** (`.github/workflows/ci.yml`) exécute ces mêmes étapes plus
un **scan de vulnérabilités Trivy** à chaque push / pull request.

---

## Améliorations & optimisations

Ce POC est fonctionnel. Les pistes d'amélioration (sécurité, performance, robustesse,
scalabilité, UX, qualité) sont détaillées et priorisées dans **[IMPROVEMENTS.md](IMPROVEMENTS.md)**.
