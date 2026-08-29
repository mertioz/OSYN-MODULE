# OSYN MODULE

Socle applicatif modulaire de la mallette OSYN. La cible principale est un Raspberry Pi 3 Model A+ sous Raspberry Pi OS Lite 32 bits / Debian 13 (`armv7l`) avec Python 3.13+. Le développement et les tests sans matériel fonctionnent aussi sous Windows.

Ce socle ne contient encore aucun protocole matériel actif. Il fournit une découverte série/USB passive, des transports réutilisables, le codec logiciel JSONL du futur protocole Pico et un runtime léger pour les futurs traitements longs. Les déclarations Pico 2 W, Proxmark3, Sub-GHz, infrarouge et iButton n'exécutent aucune commande sur un périphérique.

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
  filesystem/
    explorer.py           navigation locale bornée au home utilisateur
  power/
    battery.py            lecture passive des batteries Linux supportées
  transports/
    base.py               contrat de transport synchrone
    serial.py             transport série pyserial
    fake.py               transport mémoire pour les tests
  protocols/
    pico_v1.py            enveloppes et codec JSON Lines V1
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
    appliance_screens.py  Home, Files, shells Python/USB, Wireless et Settings
    design.py             couleurs, tailles et styles d'état OSYN
    preferences.py        apparence utilisateur persistée avec fallbacks sûrs
    viewmodels.py         adaptation testable des données applicatives
    controller.py         rafraîchissement mono-worker non bloquant
    components.py         cartes, badges, métriques et listes tactiles
    screens.py            composants des anciens écrans de diagnostic
    network_screen.py     Centre réseau tactile Wi-Fi, Bluetooth et LAN
    network_viewmodels.py adaptation testable des états réseau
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

Ce sprint s'arrête à l'étape candidat. Un port correspondant ne devient donc jamais `AVAILABLE`. Sans candidat, un module activé reste `UNAVAILABLE`. Sub-GHz, infrarouge et iButton conservent leur comportement précédent.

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

L'interface 1024x600 utilise Tkinter/ttk et un thème OSYN sur mesure, sans moteur web, Qt, animation ni dépendance graphique Python supplémentaire. Le Home appliance sombre est l'écran par défaut. Son dock tactile donne accès à **Files**, **Python**, **Network**, **Wireless**, **USB** et **Settings**; le logo OSYN ramène toujours au Home. Python et USB sont des shells légers : le runner complet reste réservé à OSY-M-47 et aucun périphérique USB n'est ouvert automatiquement.

Files parcourt le home du compte appliance avec ses permissions normales. La navigation ne peut pas remonter au-dessus de cette racine; dossiers, taille, type, date de modification et droits disponibles sont présentés sans lancer d'application externe. Network réutilise intégralement le Centre réseau validé et Wireless en présente des raccourcis, sans backend concurrent.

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

Les sections disponibles couvrent le nom de l'appareil, la langue, les logs, le runtime, les rétentions SQLite, la simulation, la découverte matérielle, le timeout et le baudrate série, les profils Pico/Proxmark et l'activation logique des cinq modules. Aucun secret n'est attendu ni stocké. Un fichier absent ou partiel est complété par des valeurs sûres; une valeur ou une clé invalide produit une erreur contrôlée.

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

La suite simule notamment l'absence de `vcgencmd`, `/proc/meminfo`, batterie et pyserial, les inventaires USB, les erreurs de pilotes, les matchers, les transports, le protocole JSONL, les jobs et leurs verrous, le bus concurrent, SQLite, la rétention, la simulation explicite, la configuration invalide, la rotation des logs, le Home/dock 1024x600, Files, Settings et les sorties CLI/JSON. Elle ne dépend pas du hostname ni d'un périphérique connecté.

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
