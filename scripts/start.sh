#!/usr/bin/env bash
# ──────────────────────────────────────────────
#  Cloud Migration Tool — Script de démarrage
# ──────────────────────────────────────────────

set -euo pipefail

GREEN='\033[0;32m'
BLUE='\033[0;34m'
NC='\033[0m'

echo -e "${BLUE}══════════════════════════════════════════${NC}"
echo -e "${BLUE}  Cloud Migration Tool — Démarrage${NC}"
echo -e "${BLUE}  VMDK → QCOW2 → OVHcloud Glance${NC}"
echo -e "${BLUE}══════════════════════════════════════════${NC}"
echo ""

# Vérifier Docker
if ! command -v docker &> /dev/null; then
    echo "❌ Docker n'est pas installé. Veuillez l'installer d'abord."
    exit 1
fi

if ! command -v docker compose &> /dev/null && ! command -v docker-compose &> /dev/null; then
    echo "❌ Docker Compose n'est pas installé."
    exit 1
fi

echo -e "${GREEN}▸${NC} Construction et démarrage des conteneurs..."
docker compose up --build -d

echo ""
echo -e "${GREEN}✓${NC} Application démarrée !"
echo ""
echo -e "  Frontend :  ${GREEN}http://localhost:5173${NC}"
echo -e "  API Docs :  ${GREEN}http://localhost:${BACKEND_PORT:-8880}/docs${NC}"
echo -e "  Health   :  ${GREEN}http://localhost:${BACKEND_PORT:-8880}/health${NC}"
echo ""
echo "  Arrêter : docker compose down"
echo ""
