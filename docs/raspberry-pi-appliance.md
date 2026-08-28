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
- `network-manager` et `bluez` pour le Centre réseau interactif ;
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
cd ~/OSYN-MODULE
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
python3 scripts/provision_raspberry_pi.py plan --user osyn --home /home/osyn --project-dir /home/osyn/OSYN-MODULE --venv-dir /home/osyn/OSYN-MODULE/.venv
sudo python3 scripts/provision_raspberry_pi.py install --user osyn --home /home/osyn --project-dir /home/osyn/OSYN-MODULE --venv-dir /home/osyn/OSYN-MODULE/.venv
```

Après succès seulement, déclencher manuellement le premier redémarrage :

```console
sudo reboot
```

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
