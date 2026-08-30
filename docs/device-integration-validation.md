# OSY-M-48 — architecture appareils et validation Raspberry Pi

Ce document décrit la validation physique restant à effectuer sur le Raspberry Pi 3 Model A+. Les tests Windows valident l'architecture et les fallbacks, pas le comportement réel d'un câble, du noyau, de `udev`, de `mpremote`, du Pico ni de l'écran 1024×600.

## Architecture de cycle de vie

```text
sysfs USB initial
        │
        ├── inventaire passif borné ──> registre partagé (identité stable)
        │                                  ├── Appareils
udevadm monitor ── debounce 250 ms ────────├── Files / Sources
                                           ├── Microcontrol
                                           └── Wireless

candidat Pico --[Maintenance + validation mpremote]--> MicroPython maintenance
                                                     ├── fichiers distants
                                                     ├── transfert fichier/.py
                                                     └── exécution .py explicite

MicroPython --[futur handshake osyn-pico validé]--> contrôleur OSYN prêt
```

La découverte ne construit pas de transport série, ne lance pas `mpremote` et n'envoie aucun octet. L'identité préfère le numéro de série USB; le port TTY actuel n'est qu'un endpoint. Les capacités validées survivent donc à un changement de numéro de port tant que la même identité physique est retrouvée.

Les suppressions sont conservées brièvement comme tombstones bornés pour produire un événement humain, puis évincées. Les événements de connexion ne sont pas persistés en SQLite; ils alimentent une file de quatre toasts au maximum.

## Préparation logicielle sur le Pi

Depuis SSH :

```console
cd /home/osyn/osyn
git pull --ff-only origin main
source .venv/bin/activate
python -m pip install -r requirements.txt
python -W error::ResourceWarning -m unittest discover -v
python -m compileall app tests modules provisioning scripts
git diff --check
command -v udevadm
command -v mpremote
python -m mpremote --help
systemd-analyze --user verify ~/.config/systemd/user/osyn-ui.service
systemctl --user restart osyn-ui.service
systemctl --user --no-pager --full status osyn-ui.service
journalctl --user -u osyn-ui.service -n 100 --no-pager
```

Ne pas lancer l'UI avec `sudo`. Si `mpremote` n'est pas présent après l'installation du venv, conserver Microcontrol en candidat et corriger l'environnement du service avant tout test de contrôleur.

## Vérification udev et consommation

Sans appareil puis pendant un branchement/retrait autorisé :

```console
timeout 20 udevadm monitor --udev --property --subsystem-match=usb --subsystem-match=tty --subsystem-match=block
journalctl --user -u osyn-ui.service -f
```

Vérifier qu'une insertion produit rapidement un toast et une seule actualisation logique malgré plusieurs événements USB/TTY/block. Vérifier l'absence de boucle `lsusb` :

```console
pgrep -af 'udevadm monitor'
pgrep -af 'lsusb'
ps -eo pid,ppid,rss,%cpu,etimes,cmd --sort=-rss | head -n 20
free -m
vcgencmd measure_temp
vcgencmd get_throttled
df -h /
```

Attendu au repos : un seul `udevadm monitor` appartenant à l'UI, aucun `lsusb` périodique, aucun `mpremote`, CPU revenant près de l'inactivité entre les rafraîchissements et RSS proche de l'appliance précédente. Relever les valeurs réelles avant/après 10 minutes; ne pas conclure à un budget validé sans ces mesures physiques.

## Parcours tactile 1024×600

1. Redémarrer l'appliance et confirmer que Home est le premier écran.
2. Vérifier les cinq grandes cibles du dock : Files, Python, Network, Appareils et Plus.
3. Ouvrir Plus puis Wireless, Microcontrol et Settings; vérifier que chaque cible est utilisable au doigt sans défilement horizontal.
4. Dans Python, confirmer que les arguments, le dossier et les limites sont masqués au départ. Ouvrir Fichiers…, puis Avancé; vérifier que les deux panneaux ne se superposent pas.
5. Saisir un script avec le clavier virtuel, enregistrer, Run, vérifier stdout/stderr dans Output, puis Stop sur une boucle. Confirmer les focus cyan et l'absence de traits blancs natifs autour de l'éditeur, Output, champs, onglets et scrollbars.
6. Dans Files, parcourir Home puis `/`; ouvrir un dossier sans droit et vérifier `Permission refusée`, sans élévation.
7. Dans Network, lancer manuellement un scan Wi-Fi; changer d'écran pendant le job et vérifier l'absence de gel. Aucun scan ne doit repartir sans action.

## Stockage USB monté

1. Brancher une clé autorisée et noter le délai du toast **Appareil connecté**.
2. Toucher le toast; Appareils doit s'ouvrir sur le bon nom humain, pas sur `/dev/sdX`.
3. Vérifier que **Ouvrir** et **Détails** sont présents, mais pas Console série, Microcontrol ou Exécuter si la clé ne les supporte pas.
4. Ouvrir la clé depuis Appareils puis depuis Files / Sources.
5. Vérifier lecture, symlinks, erreurs de permissions et maintien des droits du compte `osyn`.
6. Retirer la clé; vérifier un seul toast de déconnexion et une disparition rapide de la source.

## Pico 2 W / MicroPython

Utiliser un câble DATA connu et un Pico possédé/autorisé.

1. Brancher le Pico et relever dans Détails : nom, VID/PID, fabricant, produit, numéro de série, interfaces, driver et port actuel.
2. Confirmer qu'avant toute action aucun `mpremote` n'est lancé et que le Pico est seulement **détecté** ou **candidat**.
3. Si seul **détecté** apparaît, configurer un profil Pico avec les métadonnées réellement relevées; ne pas ajouter un VID/PID supposé.
4. Ouvrir **Maintenance**, puis **Valider MicroPython**. Vérifier que MicroPython devient disponible sans prétendre qu'un firmware contrôleur OSYN est déjà installé.
5. Depuis Maintenance, ouvrir `/` du Pico puis Files. Parcourir un sous-dossier; vérifier la limite et le retour parent.
6. Envoyer un fichier ordinaire et confirmer qu'il n'est pas exécuté. Envoyer un `.py`, puis utiliser séparément Exécuter; vérifier résultat/progression.
7. Débrancher pendant une liste puis pendant un transfert non critique. Attendu : job en échec `DEVICE_DISCONNECTED`, UI réactive, aucune boucle ni ressource permanente.
8. Rebrancher de façon à obtenir un autre `/dev/ttyACM*` si possible. L'identité OSYN, le contrôleur et ses surfaces doivent rester les mêmes; seul le port courant change.
9. Ouvrir la console série depuis Appareils et confirmer que connexion/envoi/déconnexion restent manuels.
10. Reproduire les opérations qui provoquaient le traceback RTS/DTR. Une opération prouvée réussie doit terminer avec un warning `MPREMOTE_CLEANUP_EPROTO`, pas un faux échec. Une erreur distante volontaire doit rester en échec.

## Wireless et capacités différées

Sans Proxmark3, CC1101 ou IR validé, chaque backend doit afficher indisponible et aucune action active. Un candidat Proxmark dans Appareils ne suffit pas à activer Capture/Replay/Émulation/Écriture. Lors de futurs tests, vérifier chaque backend séparément et ne rendre visible une action de transmission que si le pilote et le protocole la supportent explicitement. Les signaux protégés, rolling codes et mécanismes d'accès ne doivent jamais recevoir de parcours de contournement.

## Éléments volontairement différés

- validation réelle de `udevadm monitor` sous Raspberry Pi OS/labwc ;
- handshake `mpremote` et format exact du listing sur le firmware Pico installé ;
- mesures RSS/CPU/température/throttling sur 512 Mio ;
- métadonnées santé détaillées du futur firmware OSYN Pico ;
- pilotes actifs Proxmark3, CC1101 et IR ;
- actions Wireless de replay, émulation ou écriture, toutes capability-gated ;
- confirmation visuelle complète sur l'écran tactile physique.
