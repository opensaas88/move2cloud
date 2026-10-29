# Améliorations & optimisations

Pistes d'évolution du POC, issues d'une revue du code actuel. Chaque point précise
le **problème observé**, l'**emplacement**, la **proposition** et l'**impact**.

Priorités : **P1** (à traiter en priorité), **P2** (important), **P3** (confort / long terme).
Les **⚡ quick wins** sont des changements à faible effort et fort rapport bénéfice/coût.

> ✅ **Déjà implémentés — lot « quick wins »** : restriction du CORS bucket, origines
> CORS backend via env, parallélisation du multipart, throttling progression/logs,
> `.env.example` + `pydantic-settings`, sémaphore de concurrence.
>
> ✅ **Déjà implémentés — lot « P2 »** : cache des clients boto3/OpenStack,
> `qemu-img` (parallélisme `-m/-W` + compression configurable), healthcheck enrichi
> (qemu-img + espace disque), cycle de vie des tâches (`created_at`/`updated_at` +
> éviction TTL).
>
> ✅ **Déjà implémentés — lot « complet »** : authentification optionnelle par jeton,
> validation serveur de la taille d'upload, retries `tenacity`, nettoyage des
> multipart orphelins, métriques Prometheus, backend Docker non-root, suivi temps
> réel **SSE**, persistance locale de la config non sensible, annulation d'upload
> serveur, **tests** (pytest + vitest), **CI** GitHub Actions, lockfile, pre-commit.
> Détails ci-dessous (items marqués ✅).
>
> ✅ **Déjà implémentés — lot « MSP / souveraineté »** : **auth GitHub OAuth2**,
> **bandeau souveraineté** + **rapport de migration** HTML (résidence UE),
> **estimation coût/flavor + ETA**, **migration par lot** (multi-VM) + tableau de
> bord, **intégrité SHA-256** source/QCOW2, **notifications de fin** (webhook
> Slack/Teams + e-mail SMTP), **profils clients multi-tenant** (cloisonnement des
> credentials). Pistes de suite dans la section **§7 Évolutions à venir**.
>
> ✅ **Déjà implémentés — lot « compatibilité multi-format »** : source **VMDK ou
> QCOW2**, contrôle de signature au **pré-vol** (Range S3), refus des VMDK
> multi-fichiers / deltas et des QCOW2 avec backing file / data-file / chiffrement,
> `qemu-img info/check` bornés (`prlimit`), `qemu-img compare` après conversion,
> détection **BIOS/UEFI** (MBR/GPT), `min_disk` arrondi au Go supérieur, réduction
> de taille **uniquement si les partitions tiennent**, attente `active` + vérification
> **taille/MD5/SHA-512** dans Glance, validation stricte des requêtes.
> ✅ **Explorateur de buckets** (VMware / Proxmox) + endpoint de **pré-vérification**.
> ✅ **Archives OVA et sauvegardes vzdump** (lecteur VMA intégré, manifeste / MD5 vérifiés).
> ✅ **Préparation de l'invité par virt-v2v** (pilotes VirtIO Windows, adaptation Linux).
> Pistes : migration des **disques secondaires** en volumes Block Storage (Cinder),
> restauration depuis **Proxmox Backup Server**, inspection
> invitée via **libguestfs** (`virt-inspector` : OS, pilotes virtio, fstab),
> injection automatique des pilotes (`virt-v2v`).
>
> ⏳ **Reportés (ré-architecture, hors périmètre d'une itération sûre)** :
> file de tâches distribuée **Celery/Redis** + persistance (P1, §4) — remplacerait
> le modèle in-memory actuel qui fonctionne ; **conversion en streaming** sans
> matérialisation (P3, §2) ; **internationalisation** complète de l'UI (P3, §5).

---

## 1. Sécurité 🔒

### P1 — Verrouiller le CORS du bucket Object Storage ⚡ ✅ *implémenté*
- **Problème** : `configure_bucket_cors()` applique `AllowedOrigins: ["*"]`, ce qui autorise n'importe quel site à uploader via les URLs pré-signées.
- **Emplacement** : `backend/app/services/s3_service.py` (`configure_bucket_cors`).
- **Proposition** : restreindre `AllowedOrigins` aux origines du frontend (réutilise la variable d'environnement `CORS_ORIGINS`).
- **Impact** : réduit la surface d'attaque CSRF/upload.

### P1 — Externaliser les origines CORS du backend ⚡ ✅ *implémenté*
- **Problème** : la liste `allow_origins` est codée en dur, et `allow_credentials=True` combiné à des origines larges est risqué.
- **Emplacement** : `backend/app/main.py`.
- **Proposition** : lire les origines depuis l'environnement (`CORS_ORIGINS`), valeurs par défaut pour le dev.

### P2 — Stockage des credentials ✅ *partiel (cloisonnement par profil)*
- **Problème** : credentials S3/OpenStack stockés **en clair, en mémoire, partagés globalement** (singleton `ConfigStore`). Pas de cloisonnement multi-utilisateur.
- **Emplacement** : `backend/app/config.py`.
- **Fait** : `ConfigStore` refactoré en **registre de profils clients** (multi-tenant MSP) — chaque client a son propre couple S3 + OpenStack, sélectionnable via `/api/settings/profiles`. Les credentials ne sont plus mélangés dans un blob global.
- **Reste à faire** : (1) secret manager (HashiCorp Vault / OVH KMS) au lieu de la mémoire ; (2) **isolation stricte par tâche** — snapshot des credentials à la création de la tâche pour que changer de profil actif n'affecte pas une migration en cours (cf. §7).

### P2 — Authentification de l'application ✅ *implémenté*
- **Problème** : aucune authentification ; toute personne accédant à l'URL peut piloter des migrations.
- **Proposition** : OAuth2/OIDC (ex. Keycloak) ou au minimum un token d'API + reverse-proxy authentifié.
- **Fait** : **page de connexion GitHub (OAuth2)** avec session cookie signée + liste blanche optionnelle de logins (`routers/auth.py`, `components/Login.jsx`), **et** jeton d'API (`X-API-Token`) pour l'accès programmatique. Les deux protègent `/api/*` (hors `/api/auth/*`).

### P3 — Validation serveur du contenu uploadé ✅ *implémenté*
- **Problème** : seul le suffixe `.vmdk` est vérifié côté navigateur.
- **Proposition** : vérifier le format réel via `qemu-img info` avant conversion (déjà partiellement fait) et borner la taille acceptée.

---

## 2. Performance & optimisations ⚡

### P1 — Paralléliser l'upload multipart ⚡ ✅ *implémenté*
- **Problème** : les parties sont envoyées **séquentiellement**, ce qui sous-exploite la bande passante sur les gros VMDK.
- **Emplacement** : `frontend/src/api/client.js` (`uploadMultipart`).
- **Proposition** : envoyer 3–4 parties en parallèle (pool de promesses), agréger la progression par cumul d'octets. Gain typique ×2–×4 sur le temps d'upload.

### P2 — Mettre en cache les clients boto3 / OpenStack ✅ *implémenté*
- **Problème** : un nouveau client est créé à **chaque appel** (`_get_s3_client`, `_get_openstack_connection`), ce qui recrée sessions et ré-authentifie (Keystone) inutilement.
- **Emplacement** : `s3_service.py`, `glance_service.py`.
- **Proposition** : mémoïser le client tant que les credentials ne changent pas (invalidation au `config_store.s3/ovh` setter). Réduit la latence des opérations Glance/Nova.

### P2 — Conversion qemu-img : exposer le niveau de parallélisme et la compression ✅ *implémenté*
- **Problème** : `qemu-img convert -c` (compression zlib) est **CPU-intensif** et systématique ; pas de parallélisme explicite.
- **Emplacement** : `conversion_service.py` (`_run_qemu_convert`).
- **Proposition** :
  - ajouter `-m <n>` (coroutines) et `-W` (écritures out-of-order) pour accélérer ;
  - rendre la compression **optionnelle** (compromis taille transférée ↔ temps CPU) ;
  - envisager `-O qcow2` sans `-c` quand le réseau vers Glance n'est pas le goulot.

### P3 — Réduire le bruit de progression / logs ✅ *implémenté*
- **Problème** : `_update_task` logge en `INFO` à **chaque** callback de download (très fréquent), et met à jour la tâche à chaque chunk.
- **Emplacement** : `conversion_service.py` (`download_progress` / `_update_task`).
- **Proposition** : throttler les mises à jour (ex. tous les ≥2 % ou ≥1 s) et passer les logs de progression en `DEBUG`.

### P3 — Pipeline de stockage temporaire
- **Problème** : on télécharge l'intégralité du VMDK puis on convertit → besoin de ~2,5× la taille en disque local.
- **Proposition** (avancé) : explorer le streaming/conversion sans matérialisation complète, ou un volume dédié SSD/NVMe rapide (`TEMP_DIR`).

---

## 3. Fiabilité & robustesse 🛡️

### P1 — Limiter le nombre de conversions concurrentes ✅ *implémenté*
- **Problème** : `asyncio.create_task` lance les pipelines **sans limite** ; N conversions simultanées peuvent saturer CPU et disque (`TEMP_DIR`).
- **Emplacement** : `backend/app/routers/conversion.py` (`start_conversion`).
- **Proposition** : `asyncio.Semaphore` (ou file) bornant la concurrence (ex. `MAX_CONCURRENT_CONVERSIONS`), tâches au-delà mises en attente.

### P2 — Expiration des URLs pré-signées vs gros uploads ✅ *implémenté*
- **Problème** : `PRESIGNED_URL_EXPIRY = 3600` (1 h). Un upload multipart de plusieurs centaines de Go peut dépasser 1 h → les URLs de parties expirent en cours de transfert.
- **Emplacement** : `backend/app/config.py`, `s3_service.py`.
- **Proposition** : augmenter l'expiration (ou la rendre configurable) et/ou permettre la **régénération** des URLs de parties expirées. *(Fait : défaut porté à 24 h et configurable via `PRESIGNED_URL_EXPIRY` ; endpoint `POST /api/s3/multipart/refresh-urls` + ré-essai automatique côté frontend sur HTTP 403.)*

### P2 — Cycle de vie & nettoyage des tâches en mémoire ✅ *implémenté*
- **Problème** : le registre `_tasks` **croît indéfiniment** (jamais purgé) ; perdu au redémarrage.
- **Emplacement** : `conversion_service.py` (`_tasks`).
- **Proposition** : TTL/éviction des tâches terminées, et persistance (cf. §4). Ajouter un champ `created_at`/`updated_at` pour le tri et l'expiration.

### P3 — Simplifier la capture d'exceptions ✅ *implémenté*
- **Problème** : `except (SDKException, RuntimeError, Exception)` est redondant (`Exception` couvre déjà tout).
- **Emplacement** : `glance_service.py` (`upload_to_glance`).
- **Proposition** : capturer `Exception` une fois, ou distinguer explicitement les cas à traiter différemment.

### P3 — Retries avec backoff sur erreurs transitoires ✅ *implémenté*
- **Problème** : pas de retry sur erreurs réseau S3/Glance ponctuelles.
- **Proposition** : retry exponentiel borné (ex. `tenacity`) autour des appels boto3/REST Glance.

### P3 — Nettoyer les uploads multipart orphelins ✅ *implémenté*
- **Problème** : un upload multipart abandonné laisse des parties facturées dans le bucket.
- **Proposition** : exposer/programmer un nettoyage des `list_multipart_uploads` anciens, ou configurer une lifecycle policy.

---

## 4. Scalabilité & passage en production 🚀

### P1 — File de tâches et persistance
- **Problème** : état en mémoire + `asyncio.create_task` ne survivent pas au redémarrage et ne scalent pas horizontalement.
- **Proposition** : **Celery + Redis** (ou RQ) pour la file, **PostgreSQL/Redis** pour l'état des tâches. Permet plusieurs workers et la reprise.

### P2 — Observabilité ✅ *implémenté (métriques Prometheus + logs JSON structurés)*
- **Proposition** : métriques Prometheus (durée des étapes, débit, taux d'échec), traces, et logs structurés (JSON) ; dashboard Grafana.

### P2 — Healthcheck enrichi ✅ *implémenté*
- **Problème** : `/health` ne vérifie que la vivacité de l'API.
- **Proposition** : vérifier la présence de `qemu-img` et l'espace disque de `TEMP_DIR` (readiness probe).

### P3 — Conteneurs durcis ✅ *implémenté (backend non-root + scan Trivy en CI ; pinning par digest à venir)*
- **Proposition** : exécuter le backend en **utilisateur non-root**, build frontend déjà multi-stage (OK), pinner les versions de base images, scan de vulnérabilités (Trivy).

---

## 5. UX / Frontend 🎨

### P2 — Suivi temps réel sans polling ✅ *implémenté*
- **Problème** : `TaskMonitor` interroge `/tasks/{id}` toutes les 2 s.
- **Proposition** : **Server-Sent Events** (ou WebSocket) pour pousser l'avancement → moins de requêtes, UI plus réactive.

### P3 — Reprise/annulation d'upload ✅ *partiel (annulation serveur ; reprise à venir)*
- **Proposition** : conserver l'`upload_id` multipart pour reprendre après coupure ; bouton d'annulation câblé sur `abortMultipartUpload`.

### P3 — Persistance légère côté client ✅ *implémenté*
- **Proposition** : mémoriser la dernière configuration non sensible (région, endpoint, bucket) dans `localStorage` pour éviter la re-saisie.

### P3 — Internationalisation
- **Proposition** : l'UI est en français ; extraire les libellés (i18n) si une version EN est visée.

---

## 6. Qualité & DevOps ✅

### P1 — Tests automatisés ✅ *implémenté*
- **Problème** : aucun test.
- **Proposition** :
  - **Backend** : `pytest` + `moto` (mock S3) et mocks openstacksdk ; tests unitaires des services et d'intégration des routers (`TestClient`).
  - **Frontend** : `vitest` + Testing Library sur les composants clés (stepper, upload, parsing d'erreurs).

### P2 — Intégration continue ✅ *implémenté*
- **Proposition** : GitHub Actions — lint (`ruff`/`eslint`), `pytest`, `npm run build`, scan d'images. Bloquer la PR si rouge.

### P2 — Fichier `.env.example` et configuration centralisée ⚡ ✅ *implémenté*
- **Problème** : les paramètres (TEMP_DIR, tailles de chunk, expirations, origines CORS, concurrence) sont éparpillés/codés en dur.
- **Proposition** : `pydantic-settings` (`BaseSettings`) + `.env.example` documenté.

### P3 — Lockfile & reproductibilité ✅ *implémenté*
- **Proposition** : committer `frontend/package-lock.json` et **épingler** les versions Python (déjà fait dans `requirements.txt`) pour des builds reproductibles.

### P3 — Pré-commit ✅ *implémenté*
- **Proposition** : hooks `pre-commit` (ruff, black/prettier, end-of-file-fixer) pour homogénéiser le style.

---

## 7. Évolutions à venir 🔭

Pistes issues des derniers lots (MSP / souveraineté), priorisées.

### P1 — Vérification d'intégrité **post-import**
- **Contexte** : on calcule aujourd'hui le SHA-256 du QCOW2 **avant** l'upload Glance, mais on ne le **re-vérifie pas** côté OVH.
- **Emplacement** : `services/conversion_service.py`, `services/glance_service.py`.
- **Proposition** : après l'import, récupérer le `checksum`/`os_hash_value` exposé par Glance et le comparer à l'empreinte locale ; marquer la tâche `integrity_verified` et l'afficher dans le rapport. Preuve de bout-en-bout.

### P1 — Isolation stricte des credentials par tâche (multi-tenant)
- **Contexte** : le cloisonnement repose sur un **profil actif** global. Changer de profil pendant qu'une migration tourne réoriente les appels S3/Glance vers le nouveau profil.
- **Emplacement** : `services/conversion_service.py`, `services/s3_service.py`, `services/glance_service.py`.
- **Proposition** : **capturer un snapshot** des credentials du profil à la création de la tâche et le passer explicitement aux services (au lieu de lire `config_store` globalement), pour des migrations concurrentes multi-clients réellement isolées.

### P2 — Durcir le webhook de notification (SSRF)
- **Contexte** : `NOTIFY_WEBHOOK_URL` est librement configurable via l'API ; le serveur émet une requête sortante vers cette URL (vecteur SSRF potentiel).
- **Emplacement** : `services/notification_service.py`.
- **Proposition** : restreindre au schéma `https` (fait a minima : validation du schéma), puis **liste blanche** de domaines et/ou blocage des IP privées/loopback en production.

### P2 — Vérification d'intégrité de bout en bout de l'upload S3
- **Proposition** : fournir le `Content-MD5`/checksum par partie au multipart et vérifier l'ETag agrégé, pour détecter une corruption pendant le transfert navigateur → Object Storage.

### P3 — Reprise d'upload après coupure
- **Proposition** : persister l'`upload_id` + les parties déjà confirmées (localStorage) pour **reprendre** un gros transfert interrompu au lieu de tout renvoyer.

### P3 — Coût & notifications enrichis
- **Proposition** : intégrer la **grille tarifaire réelle** OVH (API catalogue) plutôt qu'une estimation, et ajouter des canaux de notification (SMS, PagerDuty) + un récapitulatif de **lot** (n succès / n échecs) en une seule notification.

### P3 — File de tâches distribuée & persistance
- Voir §4 P1 (Celery/Redis + PostgreSQL) — prérequis d'un vrai passage en production multi-workers avec reprise sur redémarrage.

---

## Synthèse des quick wins ⚡

| # | Action | Fichier | Effort |
|---|--------|---------|--------|
| 1 | Restreindre `AllowedOrigins` du bucket | `s3_service.py` | Faible |
| 2 | Origines CORS via env | `main.py` | Faible |
| 3 | Paralléliser le multipart | `client.js` | Moyen |
| 4 | Throttle progression/logs | `conversion_service.py` | Faible |
| 5 | `.env.example` + `BaseSettings` | `config.py` | Faible |
| 6 | Sémaphore de concurrence | `conversion.py` | Faible |
