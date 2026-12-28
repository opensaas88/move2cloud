## Installer sur un VPS

Un script installe Docker, l'application et un certificat HTTPS, puis crée votre compte.

### Avant d'installer

| Besoin | Détail |
|---|---|
| Un VPS réservé à l'application | **Debian 12 ou 13**, processeur x86_64, accès root |
| Mémoire | **24 Go de RAM** conseillés |
| Stockage | Plus de **500 Go** conseillés : une conversion demande environ 2,5 fois la taille de l'image |
| Un nom de domaine | Par exemple `migration.exemple.fr`, dont vous pouvez modifier le DNS |
| Réseau | Ports **80** et **443** libres sur le serveur et ouverts chez l'hébergeur |

Avec moins de mémoire ou de disque, le script avertit et continue.

### Lancer le script

Connectez-vous au VPS en SSH, puis lancez :

```bash
curl -fsSL https://raw.githubusercontent.com/opensaas88/move2cloud/main/install.sh -o install.sh
sudo bash install.sh
```

1. Le script contrôle le système et affiche **l'adresse IP publique** du serveur.
2. Chez votre fournisseur DNS, créez un enregistrement **A** qui associe votre domaine à cette adresse.
3. Saisissez le domaine, puis une adresse e-mail pour le certificat Let's Encrypt.
4. Le script vérifie que le domaine pointe vers le serveur. Appuyez sur **Entrée** pour revérifier
   pendant la propagation du DNS.
5. L'installation se termine seule. Comptez 5 à 15 minutes pour la construction de l'application.

### À la fin

<!-- terminal -->

**Notez le mot de passe** : il n'est affiché qu'une fois et n'est enregistré nulle part. Ouvrez
ensuite l'adresse indiquée et passez à [Se connecter](#se-connecter).

### Gérer l'installation

| Besoin | Commande |
|---|---|
| Mettre à jour | `sudo bash /opt/cloud-migration/install.sh` |
| Remplacer le mot de passe | `sudo bash /opt/cloud-migration/install.sh --nouveau-mot-de-passe` |
| Changer de domaine | `sudo bash /opt/cloud-migration/install.sh --domaine nouveau.exemple.fr` |
| Ranger les conversions sur un autre disque | `sudo bash /opt/cloud-migration/install.sh --donnees /mnt/disque` |
| Voir les journaux | `cd /opt/cloud-migration && sudo docker compose logs -f` |

> **Avant une mise à jour**, attendez la fin des migrations. Un redémarrage les interrompt et efface
> les accès saisis dans l'application.

La connexion par GitHub, les e-mails et les autres comptes se règlent dans le
[README](https://github.com/opensaas88/move2cloud/blob/main/README.md).

### Si l'installation échoue

| Message | Que faire |
|---|---|
| « Système non pris en charge » | Réinstallez le VPS en Debian 12 ou 13 |
| « Les ports 80 et 443 doivent être libres » | Arrêtez le service cité, souvent `apache2` ou `nginx` |
| Le domaine « ne pointe pas encore vers ce serveur » | Vérifiez l'enregistrement A, puis patientez : la propagation peut prendre quelques heures |
| « Certificat HTTPS pas encore obtenu » | Vérifiez le DNS et l'ouverture des ports 80 et 443, puis relancez Traefik avec la commande affichée |
| « Pilotes Windows non installés » | Les VM Linux migrent normalement. Relancez le script pour réessayer. |
| « La construction a échoué » | Lisez `/var/log/cloud-migration-install.log`, puis relancez le script |
