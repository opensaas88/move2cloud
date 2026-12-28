#!/usr/bin/env bash
# ──────────────────────────────────────────────
#  Récupère les dépendances Windows de virt-v2v :
#    - virtio-win.iso  : pilotes VirtIO (viostor, vioscsi, NetKVM…)
#    - rhsrvany.exe / pnp_wait.exe : scripts de premier démarrage Windows
#      (paquet Fedora mingw32-srvany)
#  Destination : ./v2v-tools/ (monté par docker-compose.yml).
#  Usage : ./scripts/fetch-v2v-tools.sh [version_fedora]
# ──────────────────────────────────────────────
set -euo pipefail

FEDORA_RELEASE="${1:-40}"
DEST="$(cd "$(dirname "$0")/.." && pwd)/v2v-tools"
VIRTIO_WIN_URL="${VIRTIO_WIN_URL:-https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/stable-virtio/virtio-win.iso}"
# Une version de Fedora en fin de vie quitte le dépôt courant pour les archives.
FEDORA_PATH="fedora/linux/releases/${FEDORA_RELEASE}/Everything/x86_64/os/Packages/m/"
FEDORA_MIRRORS=(
  "https://dl.fedoraproject.org/pub/${FEDORA_PATH}"
  "https://archives.fedoraproject.org/pub/archive/${FEDORA_PATH}"
)

for tool in curl bsdtar; do
  command -v "$tool" >/dev/null || { echo "✗ $tool requis (bsdtar : paquet libarchive-tools)"; exit 1; }
done
mkdir -p "$DEST/virtio-win" "$DEST/virt-tools"

echo "▸ Téléchargement de virtio-win.iso…"
# Nom provisoire : un téléchargement interrompu ne passe pas pour une ISO valide.
curl -fL --progress-bar -o "$DEST/virtio-win/virtio-win.iso.part" "$VIRTIO_WIN_URL"
mv "$DEST/virtio-win/virtio-win.iso.part" "$DEST/virtio-win/virtio-win.iso"

echo "▸ Recherche du paquet mingw32-srvany (Fedora ${FEDORA_RELEASE})…"
RPM_NAME=""
for FEDORA_PACKAGES in "${FEDORA_MIRRORS[@]}"; do
  RPM_NAME="$(curl -fsSL "$FEDORA_PACKAGES" 2>/dev/null | grep -o 'mingw32-srvany-[^"]*\.noarch\.rpm' | sort -V | tail -1 || true)"
  [ -z "$RPM_NAME" ] || break
done
[ -n "$RPM_NAME" ] || { echo "✗ mingw32-srvany introuvable pour Fedora ${FEDORA_RELEASE}"; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
curl -fsSL -o "$WORK/srvany.rpm" "${FEDORA_PACKAGES}${RPM_NAME}"
(cd "$WORK" && bsdtar -xf srvany.rpm)
for exe in rhsrvany.exe pnp_wait.exe; do
  found="$(find "$WORK" -name "$exe" -print -quit)"
  [ -n "$found" ] || { echo "✗ $exe absent de $RPM_NAME"; exit 1; }
  cp "$found" "$DEST/virt-tools/$exe"
done

echo "✓ Dépendances virt-v2v prêtes dans $DEST :"
ls -la "$DEST/virtio-win" "$DEST/virt-tools"
echo "  Pris en compte aussitôt : bouton « Actualiser » de l'étape Conversion."
