# Appliance OSYN sur Raspberry Pi OS Lite

Ce guide prépare un Raspberry Pi 3 Model A+ à démarrer une session graphique
minimale pour l'interface OSYN sur l'écran tactile 1024x600. Le provisioning
n'installe ni bureau complet, ni navigateur, ni gestionnaire de fichiers, ni
barre de tâches. Il ne modifie pas les réglages firmware de l'écran et ne
redémarre jamais la machine.

La validation physique reste obligatoire avant de considérer OSY-M-44 comme
terminé.

## Architecture de démarrage

```text
Raspberry Pi OS Lite
  -> multi-user.target
  -> autologin console tty1 (raspi-config B2)
  -> ~/.profile, uniquement sur /dev/tty1 et jamais dans une session SSH
  -> dbus-run-session + labwc sans panel ni bureau
  -> ~/.config/labwc/autostart
  -> service utilisateur systemd osyn-ui.service
  -> .venv/bin/python -m app.main ui --fullscreen --hide-cursor
```

Le service utilisateur redémarre l'UI uniquement après un échec, avec un délai
de 10 secondes. systemd limite la récupération à quatre démarrages sur 120
secondes. Une sortie normale n'est pas redémarrée. Le compositeur reste actif
sur un fond neutre si l'UI atteint cette limite; SSH reste disponible pour le
diagnostic et le redémarrage manuel.

Le mode simulation n'est jamais ajouté à la commande de production.

## Paquets

Le plan installe avec `--no-install-recommends` :

- `python3-tk` et `python3-venv` pour Tk et le venv du projet ;
- `labwc` et `xwayland` pour le compositeur Wayland et l'application Tk/X11 ;
- `dbus-user-session` et `dbus-daemon` pour la session utilisateur ;
- `network-manager`, `bluez` et `rfkill` pour le Centre réseau interactif ;
- `wlr-randr` pour diagnostiquer le mode réel de l'écran ;
- `fonts-dejavu-core` pour un rendu de texte prévisible ;
- `git` pour le workflow de mise à jour du checkout.

Raspberry Pi documente `rpd-wayland-core` pour convertir Lite en bureau
complet. OSYN installe volontairement le sous-ensemble direct ci-dessus afin
de ne pas tirer LightDM, PCManFM, le panel, PipeWire et les composants de bureau
qui ne sont pas nécessaires à l'appliance.

Références officielles :

- [Raspberry Pi OS Lite et installation Wayland](https://www.raspberrypi.com/documentation/computers/os.html#convert-raspberry-pi-os-lite-into-raspberry-pi-os-desktop)
- [Démarrage, autologin, labwc et SSH](https://www.raspberrypi.com/documentation/computers/configuration.html)
- [Autostart kiosk labwc](https://www.raspberrypi.com/tutorials/how-to-use-a-raspberry-pi-in-kiosk-mode/)
- [Configuration labwc](https://github.com/raspberrypi-ui/labwc-latest/blob/master/docs/labwc-config.5.scd)

## Inspection puis installation

Depuis une session SSH sur le Raspberry Pi, dans le checkout OSYN :

```console
cd /home/osyn/osyn
git pull --ff-only origin main
sudo systemctl enable --now ssh.service
python3 scripts/provision_raspberry_pi.py plan
sudo python3 scripts/provision_raspberry_pi.py install
systemd-analyze --user verify ~/.config/systemd/user/osyn-ui.service
```

`plan` est sans effet de bord et affiche chaque commande, chemin, mode et
contenu géré; le contenu préexistant du profil reste masqué. `install` répète
le plan puis demande une confirmation. Il
refuse de s'exécuter hors Raspberry Pi OS `armv7l`/`aarch64`, sous `root` comme
utilisateur d'appliance, si SSH n'est pas activé, ou si le checkout est
incomplet.

Le script détecte l'utilisateur via `SUDO_USER`, son home, le checkout depuis
son propre emplacement et le venv `.venv`. Pour une installation placée
ailleurs, inspecter puis reprendre les mêmes options pour l'installation :

```console
python3 scripts/provision_raspberry_pi.py plan --user osyn --home /home/osyn --project-dir /home/osyn/osyn --venv-dir /home/osyn/osyn/.venv
sudo python3 scripts/provision_raspberry_pi.py install --user osyn --home /home/osyn --project-dir /home/osyn/osyn --venv-dir /home/osyn/osyn/.venv
```

Après succès seulement, déclencher manuellement le premier redémarrage :

```console
sudo reboot
```

## Arrêt depuis l’écran

**Éteindre** demande une confirmation et propose d’enregistrer le script Python
ouvert s’il a été modifié. Après confirmation, l’interface demande un arrêt
normal via logind et affiche un message si le système le refuse.

Pour vérifier l’autorisation depuis le même gestionnaire utilisateur qu’OSYN,
interrogez logind sous le compte de l’appareil. La réponse `s "yes"` indique
que l’arrêt est autorisé dans ce contexte.

```console
systemd-run --user --wait --pipe -- /usr/bin/busctl --system --timeout=5s call org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager CanPowerOff
```

Si la politique locale exige une authentification, l’administrateur peut
autoriser l’action `org.freedesktop.login1.power-off` pour le compte dédié OSYN
dans polkit. La variante `org.freedesktop.login1.power-off-multiple-sessions`
s’applique quand d’autres utilisateurs sont connectés. Voir la [documentation
de logind](https://github.com/systemd/systemd/blob/main/man/org.freedesktop.login1.xml).

## Réparer ou mettre à jour un provisioning existant

`repair` met à jour uniquement les fichiers OSYN encore identiques à la
version gérée enregistrée. Il ne réinstalle aucun paquet, ne change pas le mode
de boot et ne remplace jamais les snapshots d'origine : un futur `uninstall`
restaure donc toujours l'état antérieur au tout premier provisioning. Une
modification utilisateur d'un fichier géré fait échouer la réparation avant
toute écriture; aucun `--force` n'est accepté pour `repair`.

Cette commande corrige notamment une installation créée par `3a250eb`, dont le
service contenait un `WorkingDirectory` entre guillemets :

```console
cd /home/osyn/osyn
git pull --ff-only origin main
sudo python3 scripts/provision_raspberry_pi.py repair
systemd-analyze --user verify ~/.config/systemd/user/osyn-ui.service
systemctl --user reset-failed osyn-ui.service
systemctl --user start osyn-ui.service
systemctl --user status osyn-ui.service --no-pager
```

La réparation valide elle-même l'unité avec `systemd-analyze --user verify` et
recharge le gestionnaire systemd utilisateur. Lancée avec `sudo`, elle résout
l'UID du compte cible puis construit un environnement isolé avec son `HOME`,
`XDG_CONFIG_HOME`, `XDG_RUNTIME_DIR=/run/user/<uid>` et l'adresse de son bus
D-Bus utilisateur; elle ne réutilise pas les variables de la session sudo ou
SSH. Les commandes explicites ci-dessus permettent de confirmer le résultat
puis de sortir l'ancien service de l'état `bad-setting`.

## Validation physique 1024x600

Après le redémarrage, vérifier visuellement : écran entièrement couvert par
OSYN, absence de bureau et de barre système, toucher, navigation, curseur
invisible, absence de clipping et récupération après un arrêt forcé de l'UI.

Depuis SSH :

```console
cd ~/OSYN-MODULE
.venv/bin/python -m app.main doctor --json
XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-0 wlr-randr
systemd-analyze --user verify ~/.config/systemd/user/osyn-ui.service
systemctl --user status osyn-ui.service --no-pager
journalctl --user -u osyn-ui.service -b --no-pager -n 200
tail -n 200 logs/osyn.log
```

### Validation OSY-M-46 — New OSYN Home

Mettre à jour le checkout validé, exécuter les contrôles logiciels sous le
compte `osyn`, puis redémarrer uniquement le service utilisateur :

```console
cd /home/osyn/osyn
git pull --ff-only origin main
.venv/bin/python -m unittest discover -s tests -q
.venv/bin/python -m compileall app tests modules provisioning scripts
git diff --check
systemctl --user restart osyn-ui.service
systemctl --user status osyn-ui.service --no-pager
```

Effectuer ensuite ce parcours tactile, dans l'ordre :

1. confirmer que **Home** apparaît directement, sans bureau Linux, panel ou
   curseur, et que l'écran couvre exactement 1024×600 sans clipping ;
2. toucher successivement **Files**, **Python**, **Network**, **Appareils** et
   **Plus**, puis ouvrir **Wireless**, **Microcontrol** et **Settings** depuis
   Plus; toucher le logo **OSYN** pour revenir au Home ;
3. confirmer visuellement les coins arrondis et les états pressé, sélectionné et
   désactivé sur Home, Files, Network, Appareils et Settings ;
4. dans **Files**, toucher **Root**, ouvrir `/etc` puis `/proc`, tester **Back**,
   **Up** et **Home**, afficher les détails d'un fichier et d'un lien symbolique,
   puis ouvrir `/root` et confirmer l'état propre `Permission refusée` ;
5. dans **Settings**, changer le thème, le fond et l'horloge, ouvrir les réglages
   Wi-Fi, puis redémarrer le service et confirmer que l'apparence est conservée ;
6. dans **Network**, confirmer que la radio Wi-Fi active affiche `ACTIVÉ` ou
   `CONNECTÉ`, que l'AP et le profil actifs affichent `Connecté`, puis ouvrir
   **Détails** et vérifier SSID/BSSID/signal/fréquence/canal/IP/DNS. Ne tester
   Désactiver/Activer ou un changement de réseau qu'avec une seconde voie SSH ;
7. dans **Bluetooth**, vérifier successivement les états réels applicables :
   `BLOCAGE LOGICIEL` avec Débloquer, `BLOCAGE MATÉRIEL` sans contournement,
   `DÉSACTIVÉ` avec Allumer et `ACTIVÉ`. Pour un appareil pairé, confirmer
   `Connecter` lorsqu'il est déconnecté et `Connecté`/Déconnecter lorsqu'il est
   connecté, puis contrôler la vue **Détails** ;
8. brancher un périphérique USB connu et confirmer son apparition automatique
   avec un toast. Toucher le toast, ouvrir **Détails** dans Appareils et relever VID/PID, numéro de série,
   classes, interfaces, driver, nœuds `/dev` et badges de capacité ;
9. pour un périphérique CDC/TTY documenté, ouvrir **Console série**, choisir son
   TTY, son baudrate et son format, toucher **Connecter**, envoyer uniquement une
   commande de test inoffensive documentée par le périphérique, vérifier TX/RX,
   puis Déconnecter. Refaire le test en retirant le câble pendant la connexion :
   l'UI doit signaler la disparition sans crash ;
10. pour un stockage USB déjà monté par le système, vérifier `STORAGE`, toucher
    **Ouvrir dans Fichiers** et confirmer qu'aucun contenu n'est exécuté ;
11. confirmer que `BAT —` est affiché sans batterie compatible, ou que le
   pourcentage correspond à une vraie source `power_supply` de type `Battery` ;
12. laisser l'interface ouverte dix minutes et confirmer que le toucher reste
   fluide et que la mémoire et la température se stabilisent.

Relever les ressources et les journaux depuis une seconde session SSH :

```console
systemctl --user show osyn-ui.service -p ActiveState -p SubState -p MainPID -p MemoryCurrent -p NRestarts
ps -o pid,rss,%mem,%cpu,etime,cmd -p "$(systemctl --user show osyn-ui.service -p MainPID --value)"
free -m
if command -v vcgencmd >/dev/null 2>&1; then vcgencmd measure_temp; vcgencmd get_throttled; else echo "vcgencmd indisponible"; fi
journalctl --user -u osyn-ui.service -b --no-pager -n 200
```

Enfin, valider la récupération bornée après crash, sans toucher à SSH :

```console
systemctl --user kill --signal=SIGABRT osyn-ui.service
sleep 12
systemctl --user status osyn-ui.service --no-pager
systemctl --user show osyn-ui.service -p ActiveState -p SubState -p NRestarts
```

Le Home doit réapparaître automatiquement. OSY-M-46 reste `in progress` tant
que ce parcours n'a pas été confirmé sur le Raspberry Pi réel, avec une mémoire
et une température jugées acceptables pour l'appliance.

Le résultat de `wlr-randr` doit annoncer `1024x600` sur la sortie de l'écran.
Si l'écran ne publie pas ce mode, arrêter la validation et traiter sa
configuration selon sa documentation matérielle; ce provisioning ne devine et
n'écrit aucun paramètre dans `/boot/firmware/config.txt` ou `cmdline.txt`.

Commandes de récupération via SSH :

```console
systemctl --user restart osyn-ui.service
systemctl --user reset-failed osyn-ui.service
journalctl --user -u osyn-ui.service -f
```

## État et rollback

L'état racine `/var/lib/osyn-appliance/state.json` mémorise le mode de boot
précédent et une copie des petits fichiers remplacés afin de permettre leur
restauration exacte. Il reste en mode `0600` et ne doit pas être partagé.

```console
sudo python3 scripts/provision_raspberry_pi.py status
sudo python3 scripts/provision_raspberry_pi.py uninstall
sudo reboot
```

Le rollback arrête l'UI si la session existe, restaure exactement les fichiers
utilisateur remplacés et réapplique l'ancien mode de boot avec `raspi-config`.
Il ne supprime ni paquets, ni venv, ni checkout et ne redémarre pas le Pi. Cette
politique évite toute suppression destructive; les paquets devenus inutiles
peuvent être examinés et retirés manuellement après validation du rollback.
Si un fichier géré a été modifié après l'installation, le rollback refuse de
l'écraser. Le sauvegarder d'abord, puis utiliser explicitement
`uninstall --force` uniquement si sa restauration est bien voulue.

Le provisioning ne modifie, désactive ou redémarre jamais `ssh.service`.
