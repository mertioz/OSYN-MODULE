# OSYN MODULE

Lecture RFID : [présence de la carte, reprise et analyse hors ligne](docs/presence-aware-reading.md).

Interaction et firmware 1.6.0 : [saisie, sons et actualisation réactive](docs/interaction-responsiveness.md).
Évolution 1.5.0 : RFID unifié, historique automatique et observateurs passifs. Voir [le guide](docs/passive-observation-sprint.md).
Socle applicatif modulaire de la mallette OSYN. La cible principale est un Raspberry Pi 3 Model A+ sous Raspberry Pi OS Lite 32 bits / Debian 13 (`armv7l`) avec Python 3.13+. Le développement et les tests sans matériel fonctionnent aussi sous Windows.

La découverte série/USB reste passive. Une politique appliance séparée reconnecte le Pico connu après handshake. Il fournit une console série générique explicite, un registre partagé d'appareils/capacités, un adaptateur de fichiers MicroPython via `mpremote` après validation explicite, le protocole JSONL Pico et un runtime léger. Outils unifie désormais les captures RFID/NFC, LF 125 kHz, iButton, infrarouges et Sub-GHz ; voir [le guide du workspace](docs/tools-workspace.md). Les déclarations Pico 2 W, Proxmark3, Sub-GHz, infrarouge et iButton n'exécutent aucune commande à la découverte.

## Architecture

```text
app/
  application.py          agrégation des diagnostics et des modules
  cli.py                  analyse des commandes et rendus humain/JSON
  configuration.py        lecture et validation de config/osyn.toml
  errors.py               erreurs OSYN normalisées
  core/
    logging_setup.py      console et fichiers rotatifs
    system_info.py        informations système portables
    system_health.py      santé Raspberry avec fallback hors Raspberry
  hardware/
    discovery.py          inventaire passif via pyserial
    inventory.py          modèle série/USB sérialisable
    matching.py           profils de reconnaissance configurables
  devices/
    models.py             identité, état, capacités et actions partagés
    registry.py           cycle de vie unique pour USB/Files/Pico/Outils
    hotplug.py            écoute udev Linux, debounce et arrêt borné
    filesystems.py        routage stockage monté/mpremote et commandes argv bornées
    service.py            opérations de fichiers distants via jobs
    controller.py         actions explicites consommables par l'UI
  filesystem/
    explorer.py           navigation locale bornée au home utilisateur
  python_runner/
    document.py           document .py, état modifié et erreurs de permissions
    runner.py             subprocess isolé, flux bornés, arrêt et historique
    child_bootstrap.py    limites POSIX appliquées au seul script enfant
  power/
    battery.py            lecture passive des batteries Linux supportées
  usb/
    discovery.py          inventaire USB sysfs passif et borné
    handlers.py           registre extensible des capacités USB supportées
    serial_session.py     console série explicite, asynchrone et bornée
    service.py            hotplug, cycle de vie et jobs USB
  transports/
    base.py               contrat de transport synchrone
    serial.py             transport série pyserial
    fake.py               transport mémoire pour les tests
  protocols/
    pico_v1.py            enveloppes et codec JSON Lines V1
    pico_commands.py      commandes/capacités contrôleur v1 synchronisées
  microcontrol/
    models.py             états et commandes structurées du futur protocole Pico
    service.py            validation MicroPython explicite et diagnostics
    controller.py         actions Microcontrol consommables par l'UI
    protocol_client.py    handshake et requêtes corrélées osyn-pico
    ownership.py          propriété exclusive controller/maintenance/console
  captures/               format commun, analyse, bibliothèque et import/export
  tools/                  services de capture, adaptateurs Pico et Proxmark
  network/
    command.py            subprocess bornés, environnement propre et secrets stdin
    networkmanager.py     Wi-Fi/LAN via l'API NetworkManager exposée par nmcli
    bluez.py              contrôleur, découverte et appareils via BlueZ/bluetoothctl
    service.py            jobs réseau, état mémoire et isolation des backends
    controller.py         actions explicites consommables par l'UI
  runtime/
    models.py             états, horodatages, résultats, erreurs et événements
    jobs.py               workers bornés, annulation et verrous logiques
    events.py             bus thread-safe et abonnements bornés
    storage.py            historique SQLite et store mémoire de test
    simulation.py         jobs de démonstration sans matériel
    service.py            assemblage, historique et santé du runtime
  ui/
    appliance_screens.py  Home, Files et Settings
    python_screen.py      éditeur Python tactile, console et historique
    virtual_keyboard.py   clavier tactile auto, texte/code, secrets et numérique
    design.py             couleurs, tailles et styles d'état OSYN
    preferences.py        apparence utilisateur persistée avec fallbacks sûrs
    viewmodels.py         adaptation testable des données applicatives
    controller.py         rafraîchissement mono-worker non bloquant
    components.py         cartes, badges, métriques et listes tactiles
    screens.py            composants des anciens écrans de diagnostic
    network_screen.py     Centre réseau tactile Wi-Fi, Bluetooth et LAN
    network_viewmodels.py adaptation testable des états réseau
    rounded.py            éléments ttk arrondis légers et réutilisables
    usb_screen.py         diagnostic USB et console série avancée
    usb_viewmodels.py     adaptation testable des détails USB
    device_screens.py     modules Pico et navigation Plus
    tools_screen.py       outils de capture et bibliothèque
    device_viewmodels.py  projections du registre partagé
    toasts.py             notifications appareil bornées et sans focus
    window.py             fenêtre, navigation et boucle Tk
    launcher.py           démarrage et erreurs graphiques contrôlées
provisioning/
  raspberry_pi.py         plan, installation sûre, état et rollback appliance
scripts/
  provision_raspberry_pi.py  point d'entrée du provisioning Raspberry Pi
modules/
  base.py                 contrat OSYNModule, états et rapports
  registry.py             enregistrement et isolation des erreurs
  placeholders.py         déclarations des cinq futurs sous-systèmes
tests/                    tests unitaires sans matériel réel
firmware/pico_controller/ firmware MicroPython OSYN Pico Controller v1
```

Une exception levée par un module devient un rapport `ERROR`; elle n'interrompt pas le diagnostic des autres modules. Un futur pilote peut remplacer un placeholder en implémentant `OSYNModule.diagnose()` et en retournant un `ModuleReport`.

Les états communs sont :

| État | Signification |
| --- | --- |
| `AVAILABLE` | Le module est utilisable. |
| `UNAVAILABLE` | Le module est activé logiquement mais son pilote ou son matériel n'est pas disponible. |
| `DISABLED` | Le module est désactivé par la configuration. |
| `ERROR` | Le diagnostic du module a échoué. |
| `UNKNOWN` | L'état n'a pas encore pu être déterminé. |

Les cinq placeholders sont désactivés par défaut. Pico et Proxmark suivent une distinction stricte :

```text
port découvert -> profil correspondant -> candidat UNKNOWN -> futur handshake -> AVAILABLE
```

Les placeholders de diagnostic restent à l’étape candidat. Les services Pico et Outils exigent une validation explicite avant toute opération. Sans candidat, un module activé reste `UNAVAILABLE`. Sub-GHz, infrarouge et iButton conservent leur comportement précédent.

## Découverte matérielle

La découverte appelle passivement `serial.tools.list_ports.comports()`. Elle n'ouvre aucun port, ne transmet rien et ne suppose aucun nom comme `/dev/ttyACM0`. L'inventaire normalise le port, la description, le HWID, VID/PID, le numéro de série, le fabricant, le produit, l'emplacement et l'interface. Toutes ces valeurs peuvent être absentes.

Les ports sont triés de façon déterministe. Une absence de pyserial, une erreur backend ou zéro port produit toujours un inventaire exploitable; les éventuelles erreurs sont non fatales et le reste d'OSYN continue de fonctionner.

## Commandes

L'affichage historique reste la commande par défaut :

```console
python -m app.main
```

La CLI structurée propose :

```console
python -m app.main status
python -m app.main modules
python -m app.main hardware
python -m app.main config
python -m app.main doctor
python -m app.main jobs
python -m app.main events
python -m app.main runtime
python -m app.main network
python -m app.main ui
```

`hardware` affiche l'inventaire série/USB, les profils reconnus et les erreurs non fatales. `status` regroupe le système, la santé et un résumé des modules. `runtime` expose la santé des workers, du bus, du stockage et le statut de simulation. `jobs` et `events` lisent l'historique borné; `--limit` limite le rendu et `--purge` supprime explicitement uniquement la catégorie demandée. `doctor` ajoute l'inventaire matériel, la configuration effective, le runtime et le diagnostic détaillé de tous les modules.

## Interface tactile

L'interface 1024x600 utilise Tkinter/ttk et un thème OSYN sur mesure, sans moteur web, Qt, animation ni dépendance graphique Python supplémentaire. Le Home sombre est l'écran par défaut. Pour préserver de grandes cibles tactiles, le dock principal contient **Fichiers**, **Python**, **Réseau**, **Outils** et **Plus** ; Plus ouvre **Contrôleur Pico**, **USB** et **Réglages**. Le logo OSYN ramène toujours au Home.

La surface par défaut suit un principe débutant d'abord : une action principale claire, des états lisibles et peu de contrôles. Les identifiants USB, paramètres série, limites de processus, détails de protocole et diagnostics restent accessibles dans **Détails**, **Avancé** ou **Diagnostics**. Ils ne sont pas supprimés.

Files démarre dans le home mais peut parcourir toute la racine `/` avec les permissions normales du compte `osyn`. Une ligne **Sources** relie le stockage local, les volumes amovibles montés et les systèmes de fichiers distants explicitement validés. Back, Up, Home et Root restent disponibles; seuls le dossier ouvert et un nombre borné d'entrées sont lus sur un worker/job dédié. Les fichiers masqués, liens symboliques ou cassés, points de montage, taille, type, date, mode, propriétaire et groupe sont présentés sans exécuter ni modifier un fichier. Un dossier protégé produit `Permission refusée` sans élévation ni contournement.

Un fichier `.py` lisible sélectionné dans Files propose **Ouvrir dans Python**. Cette action charge uniquement son texte et ne l'exécute jamais. L'écran Python offre Nouveau, Ouvrir, Enregistrer, Enregistrer sous, Exécuter, Stop et Effacer console, avec chemin courant, marqueur de modifications, numéros de ligne visibles, indentation par quatre espaces, annulation Tk et police monospace. Un fichier existant n'est remplacé depuis Enregistrer sous qu'après confirmation explicite; les droits Linux normaux restent l'unique autorité.

Le clavier virtuel OSYN apparaît automatiquement lorsqu'un champ Tk modifiable reçoit le focus tactile et disparaît lors d'un changement vers un contrôle non éditable ou avec **Masquer**. Il agit directement sur le curseur et la sélection du widget réel, sans tampon de texte parallèle. Le mode complet propose lettres, chiffres, Shift, Caps, Tab, Entrée, Espace, flèches et une couche de symboles Python; le pavé numérique compact n'affiche le point, le signe ou les caractères réseau que lorsqu'ils sont autorisés pour le champ. Les consoles et vues en lecture seule ne l'ouvrent jamais.

Dans la fenêtre principale, l'en-tête et le dock cèdent temporairement leur place au clavier : le contenu actif est redimensionné au lieu d'être recouvert. L'éditeur, les commandes Run/Stop et les actions fichier restent donc accessibles à 1024×600. Le même composant alimente les arguments et chemins Python, la saisie USB série, les chemins Ouvrir/Enregistrer sous, les mots de passe Wi-Fi/PIN Bluetooth masqués et les champs IP statiques. Aucun historique, aperçu ou log de frappe n'est créé.

Network réutilise intégralement les backends NetworkManager/BlueZ validés. L'état de la radio Wi-Fi vient de `nmcli radio wifi`; les points d'accès et profils actifs sont réconciliés avec l'état courant. Les états Bluetooth soft-block, hard-block, éteint, alimenté, pairé, fiable et connecté sont relus via les propriétés filtrées BlueZ. Après une action, seule l'activité légère des jobs est relue rapidement; les commandes système sont invalidées puis relues après le résultat au lieu d'être relancées à chaque tic. Les vues **Détails** Wi-Fi, Bluetooth et LAN n'affichent aucun secret.

Settings conserve le thème, le fond et les préférences d'horloge dans `~/.config/osyn/ui-settings.json` sous Linux. Le défaut reste noir/graphite avec accent cyan. Les fonds procéduraux n'ajoutent aucun asset; un PNG, GIF, PGM ou PPM local peut être chargé directement par Tk, sans Pillow. Une préférence corrompue, un thème inconnu ou une image supprimée retombe proprement sur les valeurs OSYN. La zone batterie affiche un pourcentage uniquement lorsqu'un périphérique Linux `power_supply` de type `Battery` fournit une capacité valide; sinon elle affiche `BAT —`.

```console
python -m app.main ui
python -m app.main ui --fullscreen
python -m app.main ui --simulation
python -m app.main ui --fullscreen --hide-cursor
```

Le mode normal est fenêtré pour le développement Windows; `--fullscreen` active le mode embarqué et `--hide-cursor` masque le pointeur dans l'appliance tactile. `--simulation` est une activation explicite et affiche en permanence `SIMULATION · AUCUN MATÉRIEL`. Les données sont chargées par un contrôleur mono-worker; la boucle Tk ne lance aucun diagnostic et n'accède jamais directement au matériel. Sans Tk ou environnement graphique, la commande retourne une erreur contrôlée.

## Centre réseau interactif

L'écran Réseau utilise les clients système `nmcli` (NetworkManager), `bluetoothctl` (BlueZ) et `rfkill` pour l'état radio Linux. Ils restent derrière le backend borné; les services système, polkit et les permissions de `/dev/rfkill` décident des autorisations. Tk reste exécuté par l'utilisateur appliance et jamais par `root`. Toutes les commandes ont un timeout fini, un environnement non localisé et des erreurs structurées. Les scans et modifications sont soumis au runtime OSY-M-42 avec des verrous distincts `wifi`, `bluetooth` et `lan`, donc la boucle Tk ne bloque jamais.

Le Centre réseau fournit :

- scan Wi-Fi avec SSID/BSSID, signal, fréquence, canal/bande et sécurité ;
- connexion ouverte/WPA, changement et déconnexion avec avertissement SSH/IP ;
- profils Wi-Fi enregistrés, activation et oubli explicite ;
- contrôleur BlueZ avec états alimenté, éteint, soft-block, hard-block et indisponible ;
- déblocage logiciel `rfkill` uniquement après action utilisateur explicite, sans jamais tenter de contourner un blocage matériel ;
- découverte Classic + BLE bornée, RSSI et métadonnées annoncées ;
- pairing Just Works, confirmation ou PIN/passkey, confiance, connexion et suppression ;
- découverte dynamique des interfaces Ethernet, notamment USB, sans supposer `eth0` ;
- IPv4/IPv6, MAC, DHCP/statique, passerelles, DNS, routes et profils LAN.

Les mots de passe Wi-Fi et PIN Bluetooth sont masqués dans l'UI, envoyés uniquement sur le flux standard du client système et effacés après l'action. Ils ne figurent jamais dans les argv, logs, événements, résultats de jobs ou SQLite OSYN. NetworkManager reste seul responsable de son stockage système de profils.

La commande de diagnostic est également disponible en JSON :

```console
python -m app.main network --json
```

Cette commande est un instantané rapide et n'initie jamais de scan. La liste des points d'accès est volontairement conservée en mémoire par l'instance du Centre réseau après le job explicite **Scanner**; une nouvelle invocation CLI démarre donc avec une liste vide. Cela évite qu'un diagnostic ou un rafraîchissement UI déclenche implicitement une opération radio.

Les réseaux 802.1X nécessitant certificats/identité et WEP sont refusés clairement dans cette première version plutôt que d'être configurés partiellement.

## USB et registre partagé

**Plus → USB** conserve les fonctions de diagnostic, console et transfert de l’ancien écran Appareils. **Outils** devient la destination principale de lecture et d’analyse. La couche Linux continue de lire passivement `/sys/bus/usb/devices`, `/sys/class/tty`, `/sys/class/block` et `/proc/self/mountinfo`. Après l'inventaire initial, un unique `udevadm monitor --udev --property` écoute USB, TTY et block; les rafales sont débouncées avant une nouvelle lecture sysfs. Il n'y a ni `lsusb` périodique, ni ouverture automatique de port, ni scan récursif.

Le registre partagé donne à chaque appareil une identité stable fondée d'abord sur le numéro de série, sinon sur VID/PID et la topologie physique. Un changement de `/dev/ttyACM0` vers `/dev/ttyACM1` ne crée donc pas un nouveau contrôleur. USB, Files, Contrôleur Pico et Outils lisent le même objet et sa même révision. Les anciennes métadonnées expertes — VID/PID, fabricant, produit, série, classes, interfaces, drivers, sysfs, nœuds, stockage et montages — restent sous **Détails**.

Les actions viennent exclusivement des capacités détectées. Un volume monté reçoit **Ouvrir**; un appareil série reçoit **Console série**; un Pico validé peut recevoir fichiers, Python et exécution explicite; un matériel non pris en charge conserve **Détails** seulement. La console série existante reste disponible comme outil avancé et conserve ses limites de 256 enregistrements/64 Kio.

Les connexions/déconnexions publient un événement mémoire non persistant. Une file de toasts bornée, débouncée et auto-expirante l'affiche en bas à droite sans prendre le focus. Toucher un toast de connexion ouvre l'appareil correspondant.

## Fichiers d'appareils et transferts

Le routeur distingue strictement deux familles :

- un montage local, ouvert par Files avec les permissions normales de `osyn` ;
- un système de fichiers distant MicroPython, disponible seulement après handshake explicite réussi.

L'adaptateur distant lance `mpremote` avec un argv structuré, `shell=False`, environnement borné, timeout fini, sorties bornées et annulation coopérative. Il ne considère jamais `/dev/ttyACM*` comme un système de fichiers. La navigation distante est limitée à 300 entrées; upload, download et exécution Python sont des jobs explicites. Un upload n'est jamais exécuté automatiquement et un débranchement devient une erreur `DEVICE_DISCONNECTED` exploitable.

Linux CDC ACM peut retourner `EPROTO` lorsque `mpremote` a fini l'opération puis tente seulement de désactiver RTS/DTR pendant `transport_serial.close()`. OSYN ne normalise que cette signature de traceback précise et uniquement avec une preuve d'opération propre à la commande. Les listes/probes/exécutions utilisent un marqueur corrélé; une exécution avec traceback reste un échec; un upload anomal est relu sur le Pico et vérifié par taille + CRC32. L'anomalie normalisée reste visible comme warning `MPREMOTE_CLEANUP_EPROTO`. Timeout, permission, disparition, commande distante et transfert non vérifié restent des échecs.

## Contrôleur Pico et Outils

La consolidation du mode appliance (reconnexion automatique, profils sonores,
LED allumée au démarrage et préflight) est décrite dans
[docs/appliance-consolidation.md](docs/appliance-consolidation.md), avec ses
résultats de validation et les points matériels encore à confirmer.

La page Pico expose les modules V1 configurés sous forme de lignes tactiles avec Détails : LED, buzzer GP22, IR RX GP13, IR TX GP14, iButton GP15 et CC1101 SPI0 GP16–21. La configuration, le support du firmware et la santé mesurée sont distincts. Les modules passifs ne sont jamais déclarés physiquement détectés par leur seule configuration.

Le firmware 1.4.0 conserve système, LED, buzzer et captures V1, et ajoute la mémoire des familles iButton DS1992/DS1993. Les opérations sont exécutées par des jobs avec propriété exclusive du transport. Un firmware plus ancien ou du matériel manquant produit un état indisponible sans bloquer la navigation.

Outils contient RFID/NFC, LF 125 kHz, iButton, Infrarouge, Sub-GHz et Captures enregistrées. Les captures utilisent un schéma commun, une bibliothèque SQLite locale, l’import/export, la comparaison et des analyses propres à chaque technologie. Les dictionnaires MIFARE et les restaurations compatibles utilisent des plans confirmés avec relecture. Les données techniques restent dans Détails. Toutes les surfaces, y compris les sélecteurs de fichiers et les plans, fonctionnent sans barre de défilement visible. Le Proxmark est distinct du Pico. Aucun outil n’écrit automatiquement une carte ou un token ; tout envoi pris en charge est explicitement confirmé.

Les commandes, limites, dépendances facultatives, formats et étapes de validation physique sont décrits dans [docs/tools-workspace.md](docs/tools-workspace.md). La page Signaux radio et ses routes sont supprimées ; les diagnostics utiles sont accessibles dans les outils et les modules Pico.

## Python Runner local

La page Python par défaut montre l'éditeur, **Enregistrer**, **Run**, **Stop** et **Output**. **Fichiers…** révèle Nouveau/Ouvrir/Enregistrer sous; **Avancé** révèle arguments, dossier de travail, timeout, limites CPU/RAM/processus/descripteurs, commande et historique. Cette divulgation progressive ne modifie pas le backend décrit ci-dessous.

Chaque action **Exécuter** démarre un subprocess distinct avec un argv structuré et `shell=False`. L'interpréteur courant (`sys.executable`) est utilisé par défaut : dans l'appliance, il s'agit donc du Python du venv OSYN. Le processus hérite de l'utilisateur normal `osyn`; ni `sudo`, ni shell, ni élévation ne sont utilisés. Le dossier de travail est le dossier du script par défaut et peut être remplacé par la configuration ou par le champ tactile dédié. Les arguments sont analysés avec `shlex` puis transmis directement; les valeurs des options usuelles de mot de passe, token, secret et clé sont masquées dans la commande affichée.

Stdout et stderr sont drainés simultanément par deux lecteurs légers afin qu'un flux rempli ne bloque jamais l'autre. Chaque flux conserve au plus 256 Kio par défaut, la file d'événements UI et la console sont également bornées, et le contenu complet n'est jamais écrit dans SQLite. Les états visibles sont `READY`, `RUNNING`, `STOPPING`, `SUCCEEDED`, `FAILED`, `CANCELLED` et `TIMED OUT`, avec code de sortie, durée, horodatages et raison terminale. Un historique mémoire borné conserve seulement les métadonnées des dernières exécutions. Les transitions importantes sont publiées sur le bus d'événements OSY-M-42; les sorties du script ne le sont pas.

Sur Linux, le runner crée une nouvelle session de processus. Stop et timeout envoient d'abord `SIGTERM` au groupe, attendent un délai borné, puis utilisent `SIGKILL` si des descendants subsistent. Un petit bootstrap remplacé par le script applique uniquement à cet enfant les limites POSIX configurées de CPU, espace d'adressage, processus et descripteurs. Sur une plateforme qui ne fournit pas ces limites, l'exécution reste fonctionnelle avec le timeout, les buffers et l'arrêt du processus disponibles. Une erreur de syntaxe, une exception, un code non nul, une boucle infinie ou un crash restent confinés au subprocess.

## Appliance Raspberry Pi OS Lite

Le provisioning OSY-M-44 prépare une session Wayland/labwc sans bureau complet : autologin console officiel via `raspi-config`, démarrage de labwc uniquement sur `tty1`, service utilisateur systemd pour l'UI plein écran, reprise bornée après crash, journaux consultables en SSH et rollback conservateur. Il n'exécute aucun reboot, ne touche pas au firmware d'affichage et refuse une installation hors Raspberry Pi OS.

Inspecter le plan avant toute exécution :

```console
python3 scripts/provision_raspberry_pi.py plan
```

Les commandes d'installation, de validation physique 1024x600, de diagnostic et de rollback sont détaillées dans [docs/raspberry-pi-appliance.md](docs/raspberry-pi-appliance.md). OSY-M-44 doit rester `in progress` tant que ce parcours n'a pas été exécuté sur le Raspberry Pi réel.

Une appliance déjà provisionnée se met à jour sans perdre son état de rollback :

```console
sudo python3 scripts/provision_raspberry_pi.py repair
systemd-analyze --user verify ~/.config/systemd/user/osyn-ui.service
```

Chaque sous-commande de diagnostic accepte `--json`. La sortie standard contient alors uniquement un document JSON exploitable :

```console
python -m app.main status --json
python -m app.main modules --json
python -m app.main hardware --json
python -m app.main config --json
python -m app.main doctor --json
python -m app.main jobs --json
python -m app.main events --json
python -m app.main runtime --json
```

## Runtime et persistance

Le gestionnaire utilise par défaut deux threads workers et une file bornée. Un job traverse uniquement les états `QUEUED`, `RUNNING`, puis `SUCCEEDED`, `FAILED` ou `CANCELLED`. Il conserve ses horodatages, sa dernière progression, son résultat JSON ou une erreur structurée. L'annulation est coopérative : le code du job utilise son contexte pour vérifier la demande ou attendre de façon interruptible.

Les ressources logiques `pico`, `proxmark`, `subghz`, `infrared` et `ibutton` sont réservées atomiquement et exclusivement pendant un job. Il s'agit uniquement de verrous logiciels : ce sprint ne contient ni handshake ni commande matérielle.

Le bus d'événements et ses abonnements sont thread-safe et bornés. SQLite conserve par défaut l'historique dans `data/osyn.db`, avec un schéma versionné et des rétentions configurables. Les jobs ne sont écrits qu'à leur état terminal; les événements de progression restent en mémoire afin d'éviter des écritures répétées sur la microSD. `MemoryStore` fournit le même contrat sans fichier pour les tests.

Pour l'interface, l'activité récente des jobs/événements vient directement des buffers mémoire : le rafraîchissement rapide n'interroge plus SQLite. Les métadonnées stables sont mises en cache, la santé système et le réseau ont des TTL lents distincts, et une invalidation immédiate n'a lieu qu'après action utilisateur. Un diff de snapshot limite le rendu à la section modifiée; Home met à jour ses textes dynamiques sans reconstruire son fond, et Network/USB ne recréent pas leurs cartes sur une simple progression.

## Budget Raspberry Pi 3 A+

Le sprint n'ajoute aucun framework graphique, navigateur, daemon permanent ou pool massif. En régime UI, les ajouts permanents sont un processus léger `udevadm monitor`, son thread lecteur et un worker unique d'inventaire appareil. Les deux workers runtime existants sont conservés. Les deux lecteurs temporaires de sortie `mpremote` n'existent que pendant une opération explicite. Files conserve son worker unique et le runner Python ses lecteurs uniquement durant une exécution.

Les nouvelles bornes principales sont : 64 appareils USB, 32 tombstones déconnectés, 128 clés de debounce, 4 toasts, 16 événements UI de notification, 300 entrées distantes, 64 Kio par flux `mpremote` et 20 s par commande appareil. La photographie UI réutilise des caches bornés et ne déclenche aucune énumération USB. L'arrêt du monitor udev ferme explicitement ses pipes, attend de façon bornée, ne tue le processus qu'après expiration puis rejoint le lecteur; l'opération est idempotente.

Les fichiers `.db`, WAL et SHM sont ignorés par Git. Les purges sont ciblées :

```console
python -m app.main jobs --purge
python -m app.main events --purge
```

## Simulation explicite

La simulation est désactivée par défaut et ne représente jamais un périphérique réel. La commande `simulate` constitue une activation explicite limitée à son exécution; chaque résultat et événement porte le label `SIMULATION - AUCUN MATERIEL` ou le marqueur `simulation=true`.

```console
python -m app.main simulate success
python -m app.main simulate progress --json
python -m app.main simulate failure --json
python -m app.main simulate cancellation --json
```

Ces quatre scénarios couvrent le succès, la progression, l'échec structuré et l'annulation coopérative. Ils n'acquièrent aucune ressource matérielle et n'ouvrent aucun transport.

## Configuration

OSYN utilise TOML, lu avec `tomllib` de la bibliothèque standard. Copier `config/osyn.toml.example` vers `config/osyn.toml`, puis adapter les valeurs. Le fichier local `config/osyn.toml` est ignoré par Git.

Les sections disponibles couvrent le nom de l'appareil, la langue, les logs, le runtime, les rétentions SQLite, la simulation, le Python Runner, la découverte matérielle, le timeout et le baudrate série, les profils Pico/Proxmark et l'activation logique des cinq modules. Aucun secret n'est attendu ni stocké. Un fichier absent ou partiel est complété par des valeurs sûres; une valeur ou une clé invalide produit une erreur contrôlée.

`[python_runner]` permet notamment de régler `timeout_seconds`, `termination_grace_seconds`, la taille des buffers, la rétention mémoire et les limites CPU/RAM/processus/descripteurs. Une valeur `0` désactive la limite POSIX correspondante. `python_executable` et `working_directory` restent optionnels afin de conserver respectivement le venv courant et le dossier du script.

Les profils acceptent `vid`, `pid`, `serial_number`, `manufacturer`, `product`, `description` et une regex `pattern`. Tous les critères renseignés doivent correspondre. Le numéro de série est comparé exactement sans tenir compte de la casse; fabricant, produit et description utilisent une sous-chaîne insensible à la casse. Un profil vide ne correspond à rien. Aucun VID/PID Pico ou Proxmark arbitraire n'est fourni dans l'exemple.

Un fichier alternatif peut être sélectionné avant la sous-commande :

```console
python -m app.main --config config/lab.toml doctor --json
```

## Logs

Le logger `osyn` écrit par défaut sur la console et dans `logs/osyn.log`. Le fichier tourne à 1 Mio avec trois archives, soit une empreinte par défaut d'environ 4 Mio au maximum. Les limites configurables sont volontairement bornées pour protéger la microSD. Tous les fichiers de `logs/`, y compris les archives rotatives, sont ignorés par Git.

Si le dossier de logs n'est pas accessible, OSYN reste fonctionnel et signale le problème sur la console. Les tests utilisent des dossiers temporaires ou désactivent l'écriture fichier.

Un lancement normal écrit désormais des événements INFO utiles : démarrage, source de configuration, fin de découverte et nombre de ports. Le runtime journalise aussi son démarrage/arrêt, les transitions terminales des jobs, les purges et les erreurs de persistance sans enregistrer les résultats ni les payloads. Les erreurs de découverte et les futures ouvertures/fermetures de transport sont journalisées sans enregistrer les payloads.

## Transports et protocole Pico V1

`Transport` expose ouverture, fermeture, état, lecture, écriture, lignes, timeout fini et context manager. `SerialTransport` utilise pyserial uniquement lors de `open()` et normalise les erreurs de connexion et de timeout. `MemoryTransport` simule RX, TX, timeout et erreurs sans matériel.

Le protocole logiciel Pico V1 encode un objet JSON UTF-8 par ligne. L'enveloppe versionnée contient `protocol`, `version`, `id`, `type`, `command`, `payload`, `ok` et `error`. Les types disponibles sont `request`, `response` et `event`. La taille maximale est de 16 Kio et les réponses sont corrélées par identifiant et commande. Aucune commande GPIO, radio, IR, iButton ou autre n'est implémentée.

## Tests et contrôles locaux

Aucun matériel OSYN n'est nécessaire :

```console
python -m unittest discover -v
python -m compileall app tests modules provisioning scripts
git diff --check
```

La suite simule notamment l'absence de `vcgencmd`, `/proc/meminfo`, batterie et pyserial, les inventaires et hotplug USB, udev/debounce, la file de toasts, l'identité partagée malgré un changement de port, les actions capability-gated, les routes de fichiers locales/distantes, le débranchement en opération, Microcontrol, Wireless, les capacités/handlers, la console série, les transports, le protocole JSONL, les jobs et leurs verrous, le bus concurrent, SQLite, la rétention, la simulation explicite, la configuration invalide, la rotation des logs, le Home/dock 1024x600, les diffs/TTL UI, les styles sombres/focus, les états Wi-Fi/Bluetooth, Files, Settings et les sorties CLI/JSON. Le runner est couvert avec de vrais subprocess non destructifs pour succès, stdout/stderr, erreurs, arrêt, timeout, sorties bruyantes, arguments, dossier de travail et historique; les groupes de processus et `RLIMIT_CPU` sont vérifiés sur POSIX. Le clavier virtuel est vérifié avec de vrais widgets Tk lorsque l'affichage est disponible. La suite ne dépend pas du hostname ni d'un périphérique connecté.

Le parcours de validation physique OSY-M-47 est détaillé dans [docs/python-runner-validation.md](docs/python-runner-validation.md). La tâche reste `in progress` tant que ce parcours n'a pas été confirmé sur le Raspberry Pi réel.

Le parcours OSY-M-48 pour udev, toasts, Appareils, sources Files, Pico/MicroPython, performances et écran tactile est détaillé dans [docs/device-integration-validation.md](docs/device-integration-validation.md). OSY-M-48 doit rester `in progress` jusqu'à cette validation physique.

## Workflow Codex vers Raspberry Pi

```text
Codex sur PC Windows
    -> tests et smoke tests locaux
    -> commit puis push sur main
    -> GitHub
    -> git pull --ff-only sur le Raspberry Pi
    -> tests logiciels puis validations physiques
```

Sur le Raspberry réel, vérifier ensuite la température, le statut de throttling, le disque, la RAM et `hardware --json`. Quand un câble DATA Pico sera disponible, relever les métadonnées réellement exposées avant de renseigner le profil, confirmer que le port devient seulement candidat `UNKNOWN`, puis vérifier qu'aucun octet n'est envoyé par la découverte. L'absence de Pico, Proxmark3, radio, interface IR ou iButton doit rester sans effet sur le démarrage du socle.

## Interaction appliance

Le firmware Pico v1.1.0 ajoute un buzzer borné à GP22. Après connexion explicite du Pico, les boutons tactiles produisent un bip bref, désactivable dans Réglages. Le mode `ui --appliance` utilise une identité de fenêtre stable, avec plein écran et curseur masqué. Les écrans gardent leurs fonctions avec des libellés français et une aide courte. Voir [architecture, diagnostic fullscreen et validation](docs/appliance-interaction-validation.md).
