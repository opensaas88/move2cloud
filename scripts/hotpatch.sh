#!/usr/bin/env bash
# ──────────────────────────────────────────────
#  Hotpatch — Copie les fichiers modifiés dans
#  le conteneur backend et relance uvicorn.
#  Usage : ./scripts/hotpatch.sh
# ──────────────────────────────────────────────

set -euo pipefail

CONTAINER="migration-backend"
GREEN='\033[0;32m'
NC='\033[0m'

echo "▸ Copie des fichiers modifiés dans le conteneur…"

docker cp backend/app/services/conversion_service.py ${CONTAINER}:/app/app/services/conversion_service.py
docker cp backend/app/services/glance_service.py ${CONTAINER}:/app/app/services/glance_service.py
docker cp backend/requirements.txt ${CONTAINER}:/app/requirements.txt

echo "▸ Relance du process uvicorn (SIGHUP)…"
docker exec ${CONTAINER} kill -HUP 1

echo -e "${GREEN}✓${NC} Backend patché sans redéploiement !"
echo "  Les modifications sont actives immédiatement."
