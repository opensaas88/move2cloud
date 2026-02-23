# ──────────────────────────────────────────────
#  Cloud Migration Tool — Backend Dockerfile
#  Image basée sur Python 3.12 slim avec qemu-utils
# ──────────────────────────────────────────────

FROM python:3.12-slim

# Métadonnées
LABEL maintainer="Cloud Migration Team"
LABEL description="Backend FastAPI pour la migration VMDK → OVHcloud"

# Variables d'environnement
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TEMP_DIR=/tmp/cloud-migration

# ── Installation des dépendances système ─────
# qemu-utils : fournit qemu-img pour la conversion VMDK → QCOW2
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        qemu-utils \
        gdisk \
        curl \
    && rm -rf /var/lib/apt/lists/*

# Vérifier que qemu-img est bien installé
RUN qemu-img --version

# ── Répertoire de travail ────────────────────
WORKDIR /app

# ── Installation des dépendances Python ──────
# On copie d'abord requirements.txt pour profiter du cache Docker
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# ── Copie du code source ────────────────────
COPY . .

# ── Création du répertoire temporaire ────────
RUN mkdir -p ${TEMP_DIR}

# ── Exposition du port ───────────────────────
EXPOSE 8000

# ── Healthcheck ──────────────────────────────
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# ── Commande de démarrage ────────────────────
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
