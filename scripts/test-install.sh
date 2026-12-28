#!/usr/bin/env bash
# Tests des contrôles d'install.sh, sans root ni Docker : ./scripts/test-install.sh
# shellcheck disable=SC2034  # variables lues par les fonctions chargées
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
rates=0
verifie() { # verifie <libellé> <attendu> <obtenu>
  if [[ "$3" == *"$2"* ]]; then echo "ok    $1"; else echo "RATÉ  $1 — attendu « $2 », obtenu « $3 »"; rates=$((rates + 1)); fi
}
# Exécute du code dans un shell où install.sh est chargé, sans lancer l'installation.
avec() { INSTALL_TEST=1 INSTALL_DIR="$T/opt" bash -c 'source ./install.sh; id() { echo 0; }; uname() { echo "${ARCHI:-x86_64}"; }; '"$1" 2>&1; }

for cas in "debian 12 accepté" "debian 13 accepté" "debian 11 refusé" "ubuntu 24.04 refusé"; do
  read -r id version attendu <<<"$cas"
  printf 'ID=%s\nVERSION_ID="%s"\nPRETTY_NAME="%s %s"\n' "$id" "$version" "$id" "$version" > "$T/os"
  export OS_RELEASE="$T/os"
  verifie "$cas" "$([ "$attendu" = accepté ] && echo "✓ $id $version" || echo "non pris en charge")" "$(avec verifier_systeme)"
done
printf 'ID=debian\nVERSION_ID="12"\nPRETTY_NAME="debian 12"\n' > "$T/os"
verifie "ARM refusé" "aarch64 non pris en charge" "$(ARCHI=aarch64 avec verifier_systeme)"

for d in exemple.fr migration.exemple.fr a-b.exemple.co.uk; do verifie "domaine $d" oui "$(avec "domaine_valide $d && echo oui")"; done
# shellcheck disable=SC2016  # l'injection doit rester littérale
for d in localhost 203.0.113.10 '-a.fr' 'a b.fr' 'a.fr`id`' ''; do verifie "domaine refusé « $d »" non "$(avec "domaine_valide $(printf %q "$d") || echo non")"; done
verifie "adresse collée du navigateur" "✓ migration.exemple.fr" "$(avec 'ASSUME_YES=true DOMAIN=https://Migration.Exemple.fr/x EMAIL=a@exemple.fr; demander_domaine')"

ressources() { # ressources <RAM en Go> <disque en Go>
  printf 'MemTotal: %s kB\n' "$(($1 * 1048576 - 600000))" > "$T/mem"
  MEMINFO="$T/mem" avec "df() { printf 'x y\n%s %s\n' $2""000000000 $2""000000000; }; verifier_ressources"
}
verifie "24 Go / 500 Go : suffisant" "Ressources suffisantes" "$(ressources 24 500)"
verifie "16 Go : avertissement RAM" "24 Go conseillés" "$(ressources 16 1000)"
verifie "200 Go : avertissement disque" "500 Go conseillés" "$(ressources 32 200)"

verifie "mot de passe de 20 caractères" 20 "$(avec "p=\$(aleatoire 'a-z0-9' 20); echo \${#p}")"
verifie "deux tirages différents" oui "$(avec "[ \"\$(aleatoire 'a-z' 20)\" != \"\$(aleatoire 'a-z' 20)\" ] && echo oui")"
verifie "échec tardif : mot de passe rappelé" "mot de passe : secret" "$(avec 'PASSWORD=secret LOGIN=x; echec raté')"
verifie "DNS absent avec --oui : averti" "ne pointe pas encore" "$(avec 'dig() { :; }; ASSUME_YES=true DOMAIN=a.fr PUBLIC_IP=203.0.113.10; verifier_dns')"
verifie "option inconnue" "Option inconnue" "$(bash install.sh --xyz 2>&1)"

[ "$rates" -eq 0 ] || { echo "$rates test(s) raté(s)."; exit 1; }
echo "Tous les tests passent."
