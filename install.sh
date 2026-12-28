#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────
#  Cloud Migration Tool — installation sur un VPS Debian 12 ou 13
#
#  Installe Docker, récupère l'application, la met derrière Traefik en HTTPS
#  (certificat Let's Encrypt) et crée un compte avec un mot de passe aléatoire.
#
#    curl -fsSL https://raw.githubusercontent.com/opensaas88/cloud-migration-app-vmware-openstack/main/install.sh -o install.sh
#    sudo bash install.sh
#
#  Relancer le script met l'application à jour : domaine, comptes et certificat
#  sont conservés. Options : bash install.sh --aide
# ──────────────────────────────────────────────────────────────────────────────
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/opensaas88/cloud-migration-app-vmware-openstack.git}"
BRANCH="${BRANCH:-main}"
INSTALL_DIR="${INSTALL_DIR:-/opt/cloud-migration}"
JOURNAL=/var/log/cloud-migration-install.log

# Conseillé. Une offre « 24 Go / 500 Go » affiche un peu moins une fois installée
# (noyau, système de fichiers) : l'avertissement se déclenche sous 5 % de marge.
RAM_CONSEILLEE_GO=24
DISQUE_CONSEILLE_GO=500

DOMAIN="" EMAIL="" LOGIN="" DATA_DIR=""
ASSUME_YES=false RESET_PASSWORD=false WINDOWS=true
PASSWORD="" PUBLIC_IP="" HTTPS_OK=false WINDOWS_OK=false
RAM_GO=0 DISQUE_GO=0 DISQUE_LIBRE_GO=0
AVERTISSEMENTS=()

if [ -t 1 ]; then
  GRAS=$'\033[1m' VERT=$'\033[32m' JAUNE=$'\033[33m' ROUGE=$'\033[31m' FIN=$'\033[0m'
else
  GRAS="" VERT="" JAUNE="" ROUGE="" FIN=""
fi

etape()   { printf '\n%s▸ %s%s\n' "$GRAS" "$*" "$FIN"; }
ok()      { printf '  %s✓%s %s\n' "$VERT" "$FIN" "$*"; }
info()    { printf '    %s\n' "$*"; }
alerte()  { printf '  %s! %s%s\n' "$JAUNE" "$*" "$FIN"; }
echec() { # echec <titre> [détails…]
  printf '\n%s✗ %s%s\n' "$ROUGE" "$1" "$FIN" >&2
  shift
  [ $# -eq 0 ] || printf '  %s\n' "$@" >&2
  # Le compte existe déjà : sans ce rappel, son mot de passe serait perdu.
  [ -z "$PASSWORD" ] || printf '\n  Compte déjà créé : %s · mot de passe : %s\n' "$LOGIN" "$PASSWORD" >&2
  exit 1
}

aide() {
  cat <<AIDE
Installe ou met à jour Cloud Migration Tool sur un VPS Debian 12 ou 13.

  sudo bash install.sh [options]

  --domaine NOM         nom de domaine de l'application (sinon demandé)
  --email ADRESSE       adresse pour Let's Encrypt (sinon demandée)
  --utilisateur NOM     identifiant du compte créé (sinon « admin- » et 4 caractères)
  --donnees CHEMIN      dossier des conversions, pour un disque dédié
  --sans-windows        ne pas télécharger les pilotes des VM Windows
  --nouveau-mot-de-passe  remplacer le mot de passe du compte
  --oui                 ne poser aucune question (exige --domaine et --email)
  --aide                afficher cette aide

Dossier d'installation : $INSTALL_DIR (variable INSTALL_DIR).
AIDE
}

lire_options() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --domaine|--email|--utilisateur|--donnees)
        [ -n "${2:-}" ] || echec "L'option $1 attend une valeur."
        case "$1" in
          --domaine) DOMAIN="$2" ;; --email) EMAIL="$2" ;;
          --utilisateur) LOGIN="$2" ;; --donnees) DATA_DIR="$2" ;;
        esac
        shift 2 ;;
      --sans-windows) WINDOWS=false; shift ;;
      --nouveau-mot-de-passe) RESET_PASSWORD=true; shift ;;
      --oui) ASSUME_YES=true; shift ;;
      --aide|-h|--help) aide; exit 0 ;;
      *) echec "Option inconnue : $1" "Voir : bash install.sh --aide" ;;
    esac
  done
}

# Lit une réponse au clavier, même si le script arrive par un tube (curl | bash).
demander() {
  local reponse=""
  $ASSUME_YES && return 1
  read -r -p "  $1" reponse < /dev/tty || echec "Aucun terminal pour répondre." "Utilisez --oui avec --domaine et --email."
  printf '%s' "$reponse"
}

# Valeur d'une clé du .env déjà en place (vide si absente).
valeur_env() {
  [ -f "$INSTALL_DIR/.env" ] || return 0
  sed -n "s/^$1=//p" "$INSTALL_DIR/.env" | tail -n 1
}

aleatoire() { # aleatoire <caractères> <longueur>
  local tirage=""
  while [ "${#tirage}" -lt "$2" ]; do
    tirage+="$(head -c 256 /dev/urandom | LC_ALL=C tr -dc "$1")"
  done
  printf '%s' "${tirage:0:$2}"
}

domaine_valide() { [[ "$1" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]$ ]]; }
email_valide()   { [[ "$1" =~ ^[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}$ ]]; }
ipv4_valide()    { [[ "$1" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; }

# ── Contrôles du serveur ─────────────────────────────────────────────────────

verifier_systeme() {
  etape "Vérification du système"
  [ "$(id -u)" -eq 0 ] || echec "Ce script doit être lancé en root." "sudo bash install.sh"

  local id="" version="" nom=""
  if [ -r "${OS_RELEASE:-/etc/os-release}" ]; then
    # shellcheck disable=SC1090,SC1091
    id="$(. "${OS_RELEASE:-/etc/os-release}"; echo "${ID:-}")"
    # shellcheck disable=SC1090,SC1091
    version="$(. "${OS_RELEASE:-/etc/os-release}"; echo "${VERSION_ID:-}")"
    # shellcheck disable=SC1090,SC1091
    nom="$(. "${OS_RELEASE:-/etc/os-release}"; echo "${PRETTY_NAME:-inconnu}")"
  fi
  case "$id:$version" in
    debian:12|debian:13) ok "$nom" ;;
    *) echec "Système non pris en charge : ${nom:-inconnu}." "Il faut Debian 12 ou Debian 13." ;;
  esac
  [ "$(uname -m)" = "x86_64" ] || echec "Processeur $(uname -m) non pris en charge." "Il faut un VPS x86_64 (Intel ou AMD)."
}

mesurer_ressources() {
  local cible="${DATA_DIR:-/var/lib/docker}"
  # Le dossier n'existe pas encore : on mesure le disque qui le portera.
  while [ ! -d "$cible" ]; do cible="$(dirname "$cible")"; done
  RAM_GO=$(( ($(awk '/^MemTotal:/ {print $2}' "${MEMINFO:-/proc/meminfo}") + 524288) / 1048576 ))
  read -r DISQUE_GO DISQUE_LIBRE_GO < <(df -B1 --output=size,avail "$cible" | awk 'NR==2 {printf "%d %d\n", $1/1e9, $2/1e9}')
}

verifier_ressources() {
  etape "Ressources du serveur"
  mesurer_ressources
  info "RAM : $RAM_GO Go · disque : $DISQUE_GO Go, dont $DISQUE_LIBRE_GO Go libres"
  if [ $((RAM_GO * 100)) -lt $((RAM_CONSEILLEE_GO * 95)) ]; then
    AVERTISSEMENTS+=("RAM : $RAM_GO Go, $RAM_CONSEILLEE_GO Go conseillés. Les conversions seront plus lentes et peuvent échouer.")
  fi
  if [ $((DISQUE_GO * 100)) -lt $((DISQUE_CONSEILLE_GO * 95)) ]; then
    AVERTISSEMENTS+=("Disque : $DISQUE_GO Go, plus de $DISQUE_CONSEILLE_GO Go conseillés. Une conversion demande environ 2,5 fois la taille de l'image.")
  fi
  if [ "$DISQUE_LIBRE_GO" -lt 15 ]; then
    AVERTISSEMENTS+=("Il ne reste que $DISQUE_LIBRE_GO Go libres : l'installation elle-même peut échouer.")
  fi
  local a
  for a in ${AVERTISSEMENTS[@]+"${AVERTISSEMENTS[@]}"}; do alerte "$a"; done
  [ ${#AVERTISSEMENTS[@]} -gt 0 ] || ok "Ressources suffisantes"
}

traefik_en_place() {
  command -v docker >/dev/null && [ -f "$INSTALL_DIR/.env" ] &&
    [ -n "$(cd "$INSTALL_DIR" && docker compose ps -q --status running traefik 2>/dev/null)" ]
}

verifier_ports() {
  # À la mise à jour, c'est notre propre Traefik qui tient les ports.
  traefik_en_place && return 0
  local occupes
  occupes="$(ss -Hltnp '( sport = :80 or sport = :443 )' 2>/dev/null || true)"
  [ -z "$occupes" ] || echec "Les ports 80 et 443 doivent être libres pour Traefik. Déjà utilisés par :" \
    "$(awk '{print $4, $6}' <<<"$occupes")" "Arrêtez ce service (souvent apache2 ou nginx), puis relancez le script."
  ok "Ports 80 et 443 libres"
}

# ── Paquets et Docker ────────────────────────────────────────────────────────

apt_installer() {
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "$@" >/dev/null ||
    echec "Installation impossible : $*" "Vérifiez la connexion du serveur et ses dépôts (apt-get update)."
}

installer_outils() {
  etape "Outils nécessaires"
  apt-get update -qq || echec "apt-get update a échoué." "Vérifiez la connexion du serveur et ses dépôts."
  apt_installer ca-certificates curl git bind9-dnsutils iproute2 libarchive-tools
  ok "Outils installés"
}

installer_docker() {
  etape "Docker"
  if docker compose version >/dev/null 2>&1; then
    systemctl enable --now docker >/dev/null 2>&1 || true
  else
    local paquet codename
    # Paquets Debian incompatibles avec ceux de Docker (docs.docker.com).
    for paquet in docker.io docker-compose docker-doc docker-buildx podman-docker containerd runc; do
      if dpkg -s "$paquet" >/dev/null 2>&1; then
        info "Remplacement du paquet $paquet par la version de Docker"
        DEBIAN_FRONTEND=noninteractive apt-get remove -y -qq "$paquet" >/dev/null
      fi
    done
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc ||
      echec "Le dépôt de Docker est injoignable (download.docker.com)."
    chmod a+r /etc/apt/keyrings/docker.asc
    # shellcheck disable=SC1091
    codename="$(. /etc/os-release; echo "$VERSION_CODENAME")"
    cat > /etc/apt/sources.list.d/docker.sources <<SOURCES
Types: deb
URIs: https://download.docker.com/linux/debian
Suites: $codename
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
SOURCES
    apt-get update -qq
    apt_installer docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    systemctl enable --now docker >/dev/null 2>&1 || true
  fi
  docker info >/dev/null 2>&1 || echec "Docker est installé mais ne démarre pas." "Voir : journalctl -u docker"
  ok "$(docker --version)"
}

# ── Domaine et DNS ───────────────────────────────────────────────────────────

detecter_ip() {
  etape "Adresse IP publique"
  local service
  for service in https://api.ipify.org https://ipv4.icanhazip.com https://ifconfig.me/ip; do
    PUBLIC_IP="$(curl -4 -fsS --max-time 8 "$service" 2>/dev/null | tr -d '[:space:]' || true)"
    ipv4_valide "$PUBLIC_IP" && break
    PUBLIC_IP=""
  done
  if [ -z "$PUBLIC_IP" ]; then
    PUBLIC_IP="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1)"
    [ -n "$PUBLIC_IP" ] || echec "Impossible de trouver l'adresse IPv4 publique du serveur."
    alerte "Adresse lue sur la carte réseau : vérifiez qu'il s'agit bien de l'adresse publique."
  fi
  ok "$PUBLIC_IP"
}

demander_domaine() {
  etape "Nom de domaine"
  DOMAIN="${DOMAIN:-$(valeur_env APP_DOMAIN)}"
  EMAIL="${EMAIL:-$(valeur_env ACME_EMAIL)}"
  if [ -z "$DOMAIN" ]; then
    $ASSUME_YES && echec "--oui exige --domaine."
    info "Chez votre fournisseur DNS, créez un enregistrement :"
    printf '\n      %sType A    migration.votre-domaine.fr    →    %s%s\n\n' "$GRAS" "$PUBLIC_IP" "$FIN"
  fi
  while :; do
    [ -n "$DOMAIN" ] || DOMAIN="$(demander "Nom de domaine de l'application : ")"
    # Tolère une adresse collée depuis le navigateur.
    DOMAIN="${DOMAIN,,}"; DOMAIN="${DOMAIN#http*://}"; DOMAIN="${DOMAIN%%/*}"
    domaine_valide "$DOMAIN" && break
    $ASSUME_YES && echec "Nom de domaine invalide : $DOMAIN"
    alerte "« $DOMAIN » n'est pas un nom de domaine complet (exemple : migration.exemple.fr)."
    DOMAIN=""
  done
  while :; do
    [ -n "$EMAIL" ] || ! $ASSUME_YES || echec "--oui exige --email."
    [ -n "$EMAIL" ] || EMAIL="$(demander "Adresse e-mail (pour le certificat Let's Encrypt) : ")"
    email_valide "$EMAIL" && break
    $ASSUME_YES && echec "Adresse e-mail invalide : $EMAIL"
    alerte "Adresse e-mail invalide."
    EMAIL=""
  done
  ok "$DOMAIN"
}

# Interroge des résolveurs publics : celui du serveur garde les absences en cache.
resoudre() { # resoudre <A|AAAA>
  local r
  for r in 1.1.1.1 8.8.8.8 9.9.9.9; do
    dig +short +time=3 +tries=1 "$1" "$DOMAIN" "@$r" 2>/dev/null | grep -E '^[0-9a-fA-F.:]+$' | grep -v '\.$' | sort -u && return 0
  done
  return 0
}

verifier_dns() {
  local ipv4 ipv6 choix
  while :; do
    ipv4="$(resoudre A)"
    if grep -qxF "$PUBLIC_IP" <<<"$ipv4"; then
      ok "$DOMAIN pointe vers ce serveur ($PUBLIC_IP)"
      break
    fi
    alerte "$DOMAIN ne pointe pas encore vers ce serveur."
    info "Attendu : $PUBLIC_IP · trouvé : $(if [ -n "$ipv4" ]; then paste -sd ' ' <<<"$ipv4"; else echo "aucun enregistrement A"; fi)"
    if $ASSUME_YES; then
      AVERTISSEMENTS+=("$DOMAIN ne pointait pas vers $PUBLIC_IP pendant l'installation.")
      break
    fi
    info "La propagation prend de quelques minutes à quelques heures."
    choix="$(demander "[Entrée] revérifier · [c] continuer quand même (Cloudflare, par exemple) · [q] quitter : ")"
    case "${choix,,}" in
      c) AVERTISSEMENTS+=("$DOMAIN ne pointait pas vers $PUBLIC_IP pendant l'installation."); break ;;
      q) echec "Installation interrompue." "Relancez le script une fois le DNS en place." ;;
    esac
  done
  # Let's Encrypt essaie l'IPv6 d'abord : une adresse étrangère ferait échouer le certificat.
  ipv6="$(resoudre AAAA)"
  if [ -n "$ipv6" ] && ! grep -qiF -f <(sed 's/$/\//' <<<"$ipv6") <<<"$(ip -6 -o addr show scope global 2>/dev/null)"; then
    AVERTISSEMENTS+=("$DOMAIN a aussi une adresse IPv6 ($(paste -sd ' ' <<<"$ipv6")) qui n'est pas celle de ce serveur : supprimez cet enregistrement AAAA si le certificat échoue.")
    alerte "${AVERTISSEMENTS[-1]}"
  fi
}

# ── Application ──────────────────────────────────────────────────────────────

recuperer_application() {
  etape "Récupération de l'application"
  export GIT_TERMINAL_PROMPT=0
  if [ -d "$INSTALL_DIR/.git" ]; then
    git -C "$INSTALL_DIR" fetch -q origin "$BRANCH" || echec "Mise à jour impossible depuis $REPO_URL."
    { git -C "$INSTALL_DIR" checkout -q "$BRANCH" && git -C "$INSTALL_DIR" merge -q --ff-only FETCH_HEAD; } ||
      echec "Des fichiers ont été modifiés dans $INSTALL_DIR." "Voir : git -C $INSTALL_DIR status"
  elif [ -e "$INSTALL_DIR" ] && [ -n "$(ls -A "$INSTALL_DIR")" ]; then
    echec "$INSTALL_DIR existe et n'est pas une installation de l'application."
  else
    git clone -q --branch "$BRANCH" "$REPO_URL" "$INSTALL_DIR" ||
      echec "Téléchargement impossible : $REPO_URL" "Le dépôt doit être public."
  fi
  ok "Version $(git -C "$INSTALL_DIR" log -1 --format='%h du %cs') dans $INSTALL_DIR"
}

ecrire_configuration() {
  etape "Configuration"
  local secret donnees fichiers="docker-compose.prod.yml" kvm_gid=""
  secret="$(valeur_env SESSION_SECRET)"
  donnees="${DATA_DIR:-$(valeur_env CONVERSION_DATA)}"
  if [ -c /dev/kvm ]; then
    fichiers+=":docker-compose.kvm.yml"
    kvm_gid="$(stat -c %g /dev/kvm)"
  fi
  if [ -n "$donnees" ] && [ "$donnees" != conversion-data ]; then
    mkdir -p "$donnees"
    chown 10001:10001 "$donnees"   # compte « appuser » du backend
  fi
  install -d -m 0700 "$INSTALL_DIR/secrets"
  mkdir -p "$INSTALL_DIR/v2v-tools/virtio-win" "$INSTALL_DIR/v2v-tools/virt-tools"
  (umask 077; cat > "$INSTALL_DIR/.env.nouveau") <<ENV
# Écrit par install.sh ; relancer le script pour changer de domaine.
COMPOSE_PROJECT_NAME=cloud-migration
COMPOSE_FILE=$fichiers
APP_DOMAIN=$DOMAIN
ACME_EMAIL=$EMAIL
SESSION_SECRET=${secret:-$(aleatoire 'a-f0-9' 64)}
CONVERSION_DATA=${donnees:-conversion-data}
KVM_GID=$kvm_gid
ENV
  mv "$INSTALL_DIR/.env.nouveau" "$INSTALL_DIR/.env"
  ok "Fichier .env écrit"
  if [ -n "$kvm_gid" ]; then ok "Accélération KVM activée"; else info "Pas de KVM sur ce VPS : la préparation des VM Windows sera plus lente."; fi
}

installer_pilotes_windows() {
  local d="$INSTALL_DIR/v2v-tools"
  if [ -s "$d/virtio-win/virtio-win.iso" ] && [ -s "$d/virt-tools/pnp_wait.exe" ]; then WINDOWS_OK=true; fi
  $WINDOWS || return 0
  etape "Pilotes pour les VM Windows"
  if $WINDOWS_OK; then ok "Déjà présents"; return 0; fi
  info "Téléchargement de plusieurs centaines de Mo…"
  if bash "$INSTALL_DIR/scripts/fetch-v2v-tools.sh"; then
    ok "Pilotes installés"; WINDOWS_OK=true
  else
    AVERTISSEMENTS+=("Pilotes Windows non installés : la migration de VM Linux fonctionne. Relancez install.sh pour réessayer.")
    alerte "${AVERTISSEMENTS[-1]}"
  fi
}

construire() {
  etape "Construction de l'application (5 à 15 minutes)"
  info "Détail : $JOURNAL"
  (cd "$INSTALL_DIR" && docker compose build --pull) >"$JOURNAL" 2>&1 ||
    echec "La construction a échoué. Dernières lignes :" "$(tail -n 15 "$JOURNAL")"
  ok "Images construites"
}

# Écrit le compte ; le mot de passe passe par l'entrée standard, jamais par la
# ligne de commande (visible de tous dans ps).
creer_compte() {
  etape "Compte utilisateur"
  local fichier="$INSTALL_DIR/secrets/local_users.json" premier=""
  if [ -s "$fichier" ]; then
    premier="$(sed -n 's/.*"username": *"\([^"]*\)".*/\1/p' "$fichier" | head -n 1)"
    if ! $RESET_PASSWORD; then
      LOGIN="$premier"
      ok "Comptes existants conservés"
      return 0
    fi
    LOGIN="${LOGIN:-$premier}"
  fi
  # Identifiant non devinable : cinq échecs bloquent un compte 15 minutes, et
  # n'importe qui pourrait sinon bloquer « admin » à distance.
  LOGIN="${LOGIN:-admin-$(aleatoire 'a-z0-9' 4)}"
  [[ "$LOGIN" =~ ^[A-Za-z0-9._@-]{1,64}$ ]] || echec "Identifiant invalide : $LOGIN" "Lettres, chiffres et . _ @ - seulement."
  PASSWORD="$(aleatoire 'A-HJ-NP-Za-km-z2-9' 20)"
  local empreinte
  empreinte="$(printf '%s\n' "$PASSWORD" | docker run --rm -i --network none cloud-migration-backend:local python -m app.hash_password)" ||
    echec "Impossible de calculer l'empreinte du mot de passe."
  # Les autres comptes du fichier sont gardés.
  printf '%s\n%s\n' "$LOGIN" "$empreinte" | docker run --rm -i --network none --user 0 \
    -v "$INSTALL_DIR/secrets:/secrets" cloud-migration-backend:local python -c '
import json, os, sys
nom, empreinte = sys.stdin.read().split("\n")[:2]
chemin = "/secrets/local_users.json"
try:
    comptes = json.load(open(chemin, encoding="utf-8"))
except FileNotFoundError:
    comptes = []
comptes = [c for c in comptes if c.get("username") != nom]
comptes.insert(0, {"username": nom, "passwordHash": empreinte})
# Écrit en place : le conteneur en marche garde le même fichier monté.
with open(os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o400), "w", encoding="utf-8") as f:
    json.dump(comptes, f, indent=2)
    f.write("\n")
os.chown(chemin, 10001, 10001)
' || echec "Impossible d'écrire le fichier des comptes."
  ok "Compte $LOGIN prêt"
}

demarrer() {
  etape "Démarrage"
  (cd "$INSTALL_DIR" && docker compose up -d --remove-orphans --wait --wait-timeout 300) >>"$JOURNAL" 2>&1 ||
    echec "L'application n'a pas démarré. Dernières lignes de $JOURNAL :" "$(tail -n 5 "$JOURNAL")" \
      "Journal des conteneurs :" "$(cd "$INSTALL_DIR" && docker compose logs --tail 15 backend traefik 2>&1)"
  ok "Conteneurs démarrés"
}

# Requête vers le site, sur ce serveur : certains VPS ne joignent pas leur propre IP publique.
site() { curl -sS --max-time 10 --resolve "$DOMAIN:443:127.0.0.1" "$@"; }

verifier_acces() {
  etape "Certificat HTTPS et accès"
  local essai reponse="" options=()
  info "Demande du certificat à Let's Encrypt (jusqu'à 2 minutes)…"
  for essai in $(seq 1 24); do
    if site -f -o /dev/null "https://$DOMAIN/api/auth/config" 2>/dev/null; then HTTPS_OK=true; break; fi
    [ "$essai" -eq 24 ] || sleep 5
  done
  if $HTTPS_OK; then
    ok "Certificat valide"
  else
    options=(-k)
    AVERTISSEMENTS+=("Certificat HTTPS pas encore obtenu : vérifiez que $DOMAIN pointe vers $PUBLIC_IP et que les ports 80 et 443 sont ouverts chez l'hébergeur. Traefik réessaie après « cd $INSTALL_DIR && docker compose restart traefik ».")
    alerte "${AVERTISSEMENTS[-1]}"
  fi
  [ -n "$PASSWORD" ] || return 0
  # Une vraie connexion avec les identifiants annoncés, avant de les afficher.
  reponse="$(printf '{"username":"%s","password":"%s"}' "$LOGIN" "$PASSWORD" |
    site ${options[@]+"${options[@]}"} -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' --data-binary @- "https://$DOMAIN/api/auth/login" 2>/dev/null || true)"
  if [ "$reponse" = 200 ]; then
    ok "Connexion testée avec le compte $LOGIN"
  else
    AVERTISSEMENTS+=("Le test de connexion a échoué (code ${reponse:-aucun}). Voir : cd $INSTALL_DIR && docker compose logs backend")
  fi
}

resume() {
  mesurer_ressources
  local a titre="Installation terminée" ligne="────────────────────────────────────────────────────────────"
  $HTTPS_OK || titre="Application démarrée, HTTPS à terminer"
  printf '\n%s%s\n  %s\n%s%s\n\n' "$GRAS" "$ligne" "$titre" "$ligne" "$FIN"
  printf '  Adresse        %shttps://%s%s\n' "$GRAS" "$DOMAIN" "$FIN"
  printf '  Identifiant    %s%s%s\n' "$GRAS" "$LOGIN" "$FIN"
  if [ -n "$PASSWORD" ]; then
    printf '  Mot de passe   %s%s%s\n' "$GRAS" "$PASSWORD" "$FIN"
    printf '                 Notez-le maintenant : il n'\''est enregistré nulle part.\n'
  else
    printf '  Mot de passe   inchangé (--nouveau-mot-de-passe pour le remplacer)\n'
  fi
  printf '\n  RAM            %s Go (conseillé : %s Go)\n' "$RAM_GO" "$RAM_CONSEILLEE_GO"
  printf '  Stockage       %s Go, dont %s Go libres (conseillé : plus de %s Go)\n' "$DISQUE_GO" "$DISQUE_LIBRE_GO" "$DISQUE_CONSEILLE_GO"
  printf '  VM Windows     %s\n' "$(if $WINDOWS_OK; then echo "pilotes installés"; else echo "pilotes absents (VM Linux seulement)"; fi)"
  if [ ${#AVERTISSEMENTS[@]} -gt 0 ]; then
    printf '\n  %s%sAvertissements%s\n' "$GRAS" "$JAUNE" "$FIN"
    for a in "${AVERTISSEMENTS[@]}"; do printf '  %s!%s %s\n' "$JAUNE" "$FIN" "$a"; done
  fi
  cat <<FIN_RESUME

  Mettre à jour     sudo bash $INSTALL_DIR/install.sh
  Voir les journaux cd $INSTALL_DIR && sudo docker compose logs -f
  Arrêter           cd $INSTALL_DIR && sudo docker compose down

  Un redémarrage efface les accès S3 et OpenStack saisis dans l'application et
  interrompt les migrations en cours.

FIN_RESUME
}

confirmer_mise_a_jour() {
  traefik_en_place || return 0
  $ASSUME_YES && return 0
  alerte "L'application tourne déjà : elle va redémarrer, ce qui interrompt les migrations en cours et efface les accès S3 et OpenStack saisis."
  local reponse
  reponse="$(demander "Continuer ? [o/N] ")"
  [[ "${reponse,,}" =~ ^o(ui)?$ ]] || echec "Mise à jour annulée, rien n'a été modifié."
}

main() {
  lire_options "$@"
  printf '%sCloud Migration Tool — installation%s\n' "$GRAS" "$FIN"
  verifier_systeme
  [ -z "$DATA_DIR" ] || [[ "$DATA_DIR" = /* ]] || echec "--donnees attend un chemin absolu."
  [ -n "$DATA_DIR" ] || case "$(valeur_env CONVERSION_DATA)" in /*) DATA_DIR="$(valeur_env CONVERSION_DATA)" ;; esac
  verifier_ressources
  confirmer_mise_a_jour
  installer_outils
  verifier_ports
  detecter_ip
  demander_domaine
  verifier_dns
  installer_docker
  recuperer_application
  ecrire_configuration
  installer_pilotes_windows
  construire
  creer_compte
  demarrer
  verifier_acces
  resume
}

# Le script peut se remplacer lui-même pendant la mise à jour : tout est chargé
# avant d'agir, et rien n'est lu après. Les tests le chargent sans l'exécuter.
if [ "${INSTALL_TEST:-}" != 1 ]; then
  main "$@"
  exit 0
fi
