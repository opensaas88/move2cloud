# Guide utilisateur

Ce guide s'adresse aux opérateurs qui migrent des machines virtuelles VMware, Proxmox ou KVM vers
OVHcloud Public Cloud avec Cloud Migration. Il ne demande pas de connaître le code.
L'installation et l'administration du serveur sont décrites dans le [README](../README.md).

## Sommaire

1. [L'essentiel](#lessentiel)
2. [Ce qu'il faut avant de commencer](#ce-quil-faut-avant-de-commencer)
3. [Se connecter](#se-connecter)
4. [Étape 1 : Configuration](#étape-1--configuration)
5. [Étape 2 : Upload disque](#étape-2--upload-disque)
6. [Étape 3 : Conversion](#étape-3--conversion)
7. [Suivre une migration](#suivre-une-migration)
8. [Migrer plusieurs images](#migrer-plusieurs-images)
9. [Migrer une VM Windows](#migrer-une-vm-windows)
10. [Après la migration](#après-la-migration)
11. [Travailler pour plusieurs clients](#travailler-pour-plusieurs-clients)
12. [Résoudre un problème](#résoudre-un-problème)
13. [Glossaire](#glossaire)

## L'essentiel

Une migration se fait en trois étapes, affichées en haut de l'écran :

1. **Configuration** : saisir les accès à l'Object Storage et au projet OpenStack.
2. **Upload disque** : envoyer l'image de la VM dans l'Object Storage.
3. **Conversion** : contrôler l'image, la convertir en QCOW2 et l'importer dans Glance, le
   catalogue d'images d'OpenStack.

Vous obtenez une **image** dans votre projet OVHcloud. L'application ne crée pas l'instance :
vous la créez ensuite à partir de cette image.

Trois points à connaître avant de lancer une migration :

- **Restez sur l'étape « Conversion » pendant la migration.** Si vous changez d'étape ou rechargez
  la page, les tâches disparaissent de l'écran. Elles continuent sur le serveur
  (voir [Retrouver une tâche](#retrouver-une-tâche-disparue-de-lécran)).
- **Réglez les notifications avant de valider vos accès.** Une fois les deux accès validés,
  l'étape « Configuration » n'est plus accessible
  (voir [Modifier la configuration](#modifier-la-configuration-après-validation)).
- **Un redémarrage du serveur efface tout** : accès saisis, profils clients, liste des tâches et
  rapports. Les migrations en cours sont perdues.

## Ce qu'il faut avant de commencer

### Accès

| Pour | Il vous faut |
|---|---|
| L'application | Un compte GitHub autorisé, ou un identifiant créé par l'administrateur |
| OVHcloud Object Storage | Access Key, Secret Key, région (GRA, SBG ou RBX), nom d'un bucket existant |
| OVHcloud Public Cloud | Project ID, région (par exemple `GRA11`), utilisateur OpenStack et son mot de passe |

> **Attention, bucket déjà utilisé.** Le bouton « Sauvegarder & Tester » de l'Object Storage
> **remplace les règles CORS du bucket**. Si une autre application s'en sert, relevez ses règles
> avant, ou utilisez un bucket dédié à la migration.

### Formats acceptés

| Origine | Fichiers | Remarques |
|---|---|---|
| VMware | `.vmdk` | Un seul fichier autonome |
| VMware | `.ova` | Seul le disque de démarrage est migré |
| Proxmox VE | `.vma`, `.vma.zst`, `.vma.gz`, `.vma.lzo` | Sauvegardes `vzdump` de VM ; seul le disque de démarrage est migré |
| KVM, Proxmox | `.qcow2` | Sans fichier de base (« backing file ») ni chiffrement |

Ne sont **pas** acceptés :

- les VMDK en plusieurs fichiers (`-flat.vmdk`, `-s001.vmdk`) et les fichiers de snapshot
  (`-delta.vmdk`, `-000001.vmdk`) ;
- un `.ovf` seul : exportez en `.ova` ;
- les conteneurs LXC (`vzdump-lxc-…`) ;
- les sauvegardes Proxmox Backup Server, à restaurer d'abord.

Le nom du fichier peut contenir des lettres, des chiffres, des espaces et `. _ - ( ) +`.

### Préparer la VM source

1. Consolidez ou supprimez les snapshots.
2. Notez la configuration réseau : adresse IP, masque, passerelle, DNS.
3. Vérifiez que vous connaissez un compte administrateur local.
4. Si possible, désinstallez VMware Tools et installez `qemu-guest-agent`.
5. Arrêtez complètement la VM, puis exportez-la, de préférence en OVA.

Pour Windows, suivez aussi [Migrer une VM Windows](#migrer-une-vm-windows) **avant l'export**.

Si votre disque n'est pas dans le bon format :

```bash
# VMDK en plusieurs fichiers → un seul fichier
vmware-vdiskmanager -r source.vmdk -t 0 disque-unique.vmdk

# QCOW2 dépendant d'un fichier de base → fichier autonome
qemu-img convert -O qcow2 source.qcow2 autonome.qcow2
```

## Se connecter

Selon le réglage du serveur, l'écran de connexion propose un bouton **Continuer avec GitHub**, un
formulaire **Identifiant / Mot de passe**, ou les deux.

Après 5 échecs avec un mot de passe, la connexion est bloquée 15 minutes, même avec le bon mot de
passe. Il n'y a pas d'inscription : demandez un accès à l'administrateur.

Pour vous déconnecter, cliquez sur l'icône de sortie à côté de votre nom, en haut à droite.

## Étape 1 : Configuration

![Étape Configuration : profil client, accès Object Storage et OpenStack, notifications](images/etape-1-configuration.png)

Procédez dans cet ordre, car l'application passe à l'étape 2 dès que les deux accès sont validés.

1. **Profil client.** Gardez `default`, ou cliquez sur **Nouveau client** pour séparer les accès
   d'un client (voir [Travailler pour plusieurs clients](#travailler-pour-plusieurs-clients)).
2. **Notifications de fin** (facultatif). Renseignez un webhook Slack, Teams ou générique, ou des
   adresses e-mail. Cliquez sur **Enregistrer**, puis sur **Tester**. Les e-mails ne partent que si
   l'administrateur a configuré un serveur SMTP. Ce réglage est commun à tous les utilisateurs.
3. **OVH Object Storage.** Saisissez les clés, la région et le bucket. L'endpoint suit la région
   choisie. Cliquez sur **Sauvegarder & Tester**.
4. **OVHcloud OpenStack.** Saisissez le Project ID, la région, l'utilisateur et le mot de passe.
   Cliquez sur **Sauvegarder & Tester**.

Votre navigateur retient les champs non sensibles, comme la région et le nom du bucket. Il ne
retient jamais les clés ni les mots de passe, qui restent en mémoire sur le serveur.

### Modifier la configuration après validation

Une fois les deux accès enregistrés, un clic sur « Configuration » ramène aussitôt à « Upload
disque ». C'est une limite actuelle de l'interface. Pour changer d'accès, de profil ou de
notifications, demandez à l'administrateur la page de documentation de l'API
(`http://<serveur>:8000/docs`), ouvrez-la **dans le même navigateur** et sur le même nom de
serveur, puis exécutez l'une de ces requêtes :

| But | Requête |
|---|---|
| Ressaisir les accès du profil actif | `POST /api/settings/disconnect` |
| Créer un autre profil client | `POST /api/settings/profiles` avec `{"name": "client-b"}` |
| Changer les notifications | `POST /api/settings/notifications` |

Après l'une des deux premières, rechargez l'application : l'étape « Configuration » reste ouverte.

> `disconnect` efface les accès du profil pour **tous** les opérateurs qui l'utilisent. Les
> migrations déjà lancées gardent les accès avec lesquels elles ont démarré.

## Étape 2 : Upload disque

![Étape Upload disque : zone de dépôt du fichier](images/etape-2-upload.png)

1. Glissez l'image dans la zone, ou cliquez pour la choisir.
2. Cliquez sur **Uploader vers OVH Object Storage**.
3. Attendez la fin de l'envoi. L'application passe seule à l'étape « Conversion ».

Le fichier va directement de votre navigateur à l'Object Storage. **Laissez l'onglet ouvert**, sur
cette étape, et empêchez la mise en veille de l'ordinateur. **Annuler** arrête l'envoi.

> **Fichier de même nom.** L'image est rangée dans `vmdk-uploads/<nom du fichier>`. Un nouvel envoi
> sous le même nom prend la place du précédent. Utilisez un nom par VM et par client.

**Image déjà dans l'Object Storage ?** Passez directement à l'étape « Conversion ». Utilisez
**Explorer les buckets** si l'image n'est pas dans le dossier `vmdk-uploads/`.

## Étape 3 : Conversion

![Étape Conversion : disque de conversion et formulaire de migration](images/etape-3-conversion.png)

### Vérifier l'espace disponible

La carte **Disque de conversion** compare la place libre sur le serveur au besoin de la migration.
Comptez au moins **2,5 fois la taille du fichier source**, davantage pour une archive OVA ou
vzdump.

- **Assez d'espace** : vous pouvez lancer.
- **Espace insuffisant** : le bouton est désactivé. Attendez la fin des autres conversions ou
  demandez de la place à l'administrateur.
- **Taille inconnue** : le serveur vérifiera au lancement.

### Remplir le formulaire

Dans **Migration unitaire** :

| Champ | Que choisir |
|---|---|
| **Source** | Cliquez sur le nom de l'image. Après un envoi, elle est déjà choisie. |
| **Nom de l'image dans Glance** | Le nom que vous retrouverez dans OVHcloud |
| **Type d'OS** | Linux ou Windows. **À vérifier à chaque fois** : Linux est choisi par défaut. |
| **Bus disque** | SCSI virtio (recommandé). IDE est un repli plus lent pour un Windows sans pilotes VirtIO. |
| **Firmware de démarrage** | Automatique. Ne forcez BIOS ou UEFI que si la détection se trompe. |
| **Préparation de l'invité** | Automatique : installe les pilotes VirtIO dans les VM Windows, si le serveur le permet |
| **Flavor OVHcloud cible** | Facultatif. Remplit le disque et la RAM d'après le modèle d'instance choisi. |
| **Disque cible (Go)** | Voir ci-dessous |
| **RAM min (Mo)** | RAM minimale exigée des instances. `0` : aucune exigence. |

**Disque cible.** La valeur par défaut est de 50 Go et agit sur l'image :

- **`0`** garde la taille d'origine. C'est le choix le plus simple si vous hésitez.
- **Plus grand que le disque d'origine** : le disque n'est pas modifié, mais l'instance devra avoir
  au moins cette taille de disque.
- **Plus petit que le disque d'origine** : le disque est réduit, seulement si toutes les partitions
  y tiennent. Sinon, la taille d'origine est conservée et un avertissement l'indique.

Le coût mensuel affiché est un ordre de grandeur, pas un devis.

Cliquez sur **Convertir & Importer vers OVH**. Une tâche doit apparaître sous le formulaire. Si
rien n'apparaît, voir [Résoudre un problème](#résoudre-un-problème).

## Suivre une migration

Chaque tâche passe par trois phases : **Téléchargement OVH**, **Conversion QCOW2**, **Import
Glance**.

| État | Signification |
|---|---|
| En attente | D'autres conversions occupent le serveur, qui en traite 2 à la fois par défaut |
| En cours | La phase active est mise en avant |
| Terminé | L'image est dans Glance ; son identifiant est affiché |
| Échec | Le motif est affiché en rouge |

Une migration lancée **ne peut pas être annulée** depuis l'application.

### Lire les contrôles de compatibilité

Dépliez **Contrôles de compatibilité** dans la carte de la tâche.

| Niveau | Que faire |
|---|---|
| **Bloquant** | La migration s'arrête. Corrigez l'image source et recommencez. |
| **Attention** | La migration continue. Lisez le message avant de créer l'instance. |
| **Info** / **OK** | Rien à faire |

### Télécharger le rapport

Quand la tâche est terminée, cliquez sur **Rapport de migration**. Le rapport reprend les tailles,
les contrôles et les empreintes SHA-256. Pour un PDF, imprimez la page depuis le navigateur.

**Enregistrez-le tout de suite** : il est supprimé avec la tâche, 24 heures après la fin par
défaut, ou au redémarrage du serveur.

### Retrouver une tâche disparue de l'écran

Après un changement d'étape ou un rechargement, la liste est vide, mais les migrations continuent.
Dans le même navigateur :

1. Ouvrez `<adresse de l'application>/api/conversion/tasks`. La page liste les tâches en texte
   brut : repérez le nom de l'image (`image_name`), l'état (`status`) et le numéro (`task_id`).
2. Pour le rapport, ouvrez `<adresse de l'application>/api/conversion/tasks/<task_id>/report`.

Ne relancez pas la migration avant cette vérification : vous créeriez une deuxième image.

## Migrer plusieurs images

Ces deux modes appliquent les **mêmes options à toutes les images**. Faites un lot pour Linux et un
autre pour Windows. La taille des disques est conservée, et le nom de chaque image est celui du
fichier suivi du **suffixe** choisi (`-migrated` par défaut).

### Migration par lot

Pour les images déjà envoyées dans `vmdk-uploads/` : cochez-les, réglez les options, puis cliquez
sur **Lancer … migrations**.

### Explorer les buckets

Pour des images rangées ailleurs, dans les buckets du même compte et de la même région :

1. Choisissez un bucket et ouvrez les dossiers, ou activez la recherche dans toute l'arborescence.
2. Filtrez au besoin par VMware, Proxmox ou KVM.
3. Cochez les images. La sélection peut couvrir plusieurs buckets.
4. Lancez la **pré-vérification** (icône de bouclier). Elle lit seulement le début du fichier et
   signale les formats incompatibles sans rien télécharger.
5. Réglez les options, puis cliquez sur **Migrer … images vers OVHcloud**.

## Migrer une VM Windows

Sans pilotes VirtIO, un Windows venu de VMware ne trouve pas son disque au démarrage et affiche
l'erreur `INACCESSIBLE_BOOT_DEVICE` ou `0xc0000225`.

Choisissez **Windows** comme type d'OS : une fiche apparaît. **Ouvrir l'assistant Windows** affiche
une liste à cocher, gardée dans votre navigateur pour chaque image. **Imprimer la fiche** en donne
une version papier.

### Avant l'export, sur la VM

- **Bloquant.** Désactivez le démarrage rapide avec `powercfg /h off`, puis arrêtez complètement
  la VM.
- **Bloquant.** Suspendez BitLocker : `manage-bde -protectors -disable C:`. Suspendre laisse le
  volume chiffré : si la conversion échoue parce que le disque est illisible, déchiffrez-le
  entièrement, puis refaites l'export.
- Notez la configuration réseau : une IP fixe est perdue au changement de carte.
- Vérifiez qu'un compte administrateur local fonctionne.
- Consolidez les snapshots.

### Réglages

Dans l'assistant, cliquez sur **Appliquer les réglages recommandés**. Regardez ensuite le texte
sous **Préparation de l'invité** :

- « virt-v2v … injectera les pilotes VirtIO » : tout est prêt.
- « Non disponible sur ce serveur » : les pilotes ne seront pas installés. Demandez à
  l'administrateur d'installer les outils manquants. À défaut, installez les pilotes `virtio-win`
  dans la VM avant l'export, ou choisissez le bus **IDE**.

### Premier démarrage

- Suivez le démarrage dans la console de l'instance. Il est plus long, et Windows peut redémarrer
  une ou deux fois.
- Remettez l'IP fixe sur la nouvelle carte réseau, si besoin.
- Vérifiez l'activation avec `slmgr /dlv`, puis l'heure et le lien avec le domaine.
- Réactivez BitLocker : `manage-bde -protectors -enable C:`.

## Après la migration

1. Dans OVHcloud Public Cloud, retrouvez l'image par son nom, dans la région configurée.
2. Créez une instance avec un disque au moins égal au disque minimal indiqué dans le rapport.
3. Ouvrez la console et vérifiez le démarrage, le réseau, les disques et les services.
4. Pour une OVA ou un vzdump à plusieurs disques, migrez les **autres disques** séparément. Le
   rapport les signale.
5. Gardez la VM d'origine arrêtée, sans la supprimer, jusqu'à la validation complète.
6. Supprimez ensuite l'image source du bucket depuis l'espace client OVHcloud. L'application ne la
   supprime pas et son stockage reste facturé.

## Travailler pour plusieurs clients

Un **profil client** garde un jeu d'accès Object Storage et OpenStack séparé.

- Le point à côté du nom est vert quand les deux accès du profil sont enregistrés.
- Le profil actif est propre à votre navigateur. Vos collègues gardent le leur.
- Vous voyez les tâches des profils que vous avez créés ou sélectionnés, et celles de `default`.
- La corbeille supprime un profil et ses accès, pour tous les opérateurs. `default` ne peut pas être
  supprimé.

> **Les profils ne sont pas une protection entre opérateurs** : toute personne connectée peut
> sélectionner n'importe quel profil.

Avant chaque envoi, vérifiez le profil actif dans l'étape « Configuration ». Si elle n'est plus
accessible, ouvrez `<adresse de l'application>/api/settings/status` : la page indique le profil
actif et son bucket.

## Résoudre un problème

| Ce que vous voyez | Que faire |
|---|---|
| « Configuration » renvoie à « Upload disque » | Voir [Modifier la configuration](#modifier-la-configuration-après-validation) |
| Les accès ou les profils ont disparu | Le serveur a redémarré. Ressaisissez-les et relancez les migrations inachevées. |
| Échec du test Object Storage | Vérifiez les clés, la région et le nom exact du bucket |
| Échec du test OpenStack | Vérifiez le Project ID, la région (`GRA11` et non `GRA`), l'utilisateur et le mot de passe |
| « Erreur réseau » pendant l'envoi | Vérifiez votre connexion. Sinon, le bucket refuse l'adresse de l'application : l'administrateur doit l'ajouter à `CORS_ORIGINS`, puis il faut refaire « Sauvegarder & Tester ». |
| « Accès refusé (403) » pendant l'envoi | La clé n'a pas le droit d'écrire dans le bucket |
| « Format non supporté » ou « Nom de fichier invalide » | Voir [Formats acceptés](#formats-acceptés) |
| Le bouton de lancement est grisé | Choisissez une source et un nom d'image, puis regardez la carte « Disque de conversion » |
| Rien ne se passe après le lancement | L'application n'affiche pas les refus du serveur. Si **Toujours virt-v2v** est choisi avec la mention « Impossible sur ce serveur », revenez à **Automatique**. Sinon, vérifiez vos accès. |
| La tâche reste « En attente » | D'autres migrations sont en cours : elle démarrera ensuite |
| Contrôle bloquant : snapshot, backing file ou VMDK en plusieurs fichiers | Refaites un export autonome (voir [Préparer la VM source](#préparer-la-vm-source)) |
| Windows : `INACCESSIBLE_BOOT_DEVICE` ou `0xc0000225` | Refaites la migration avec la préparation de l'invité, ou avec le bus IDE |
| L'instance démarre sans réseau | Reconfigurez la carte réseau depuis la console |
| Aucun modèle d'instance ne convient | Choisissez un modèle avec plus de disque, ou refaites la migration avec un disque cible à `0` |

Pour demander de l'aide, transmettez le numéro de la tâche, son message d'erreur, le nom du fichier
et l'heure. N'envoyez jamais vos clés ni vos mots de passe.

## Glossaire

| Terme | Sens |
|---|---|
| **Bucket** | Espace de rangement de fichiers dans l'Object Storage |
| **CORS** | Règles du bucket qui autorisent un site à y envoyer des fichiers depuis un navigateur |
| **Flavor** | Modèle d'instance OVHcloud : processeurs, RAM et disque |
| **Glance** | Catalogue d'images d'OpenStack |
| **QCOW2** | Format de disque utilisé par OpenStack |
| **virt-v2v** | Outil qui adapte une VM à son nouvel environnement |
| **VirtIO** | Pilotes de disque et de réseau utilisés par OVHcloud |
