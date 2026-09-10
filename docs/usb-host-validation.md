# Validation USB du 10 septembre 2026

Le Raspberry Pi 3 A+ fonctionne avec le noyau `6.18.39+rpt-rpi-v7`, le pilote
`dwc_otg`, un hub USB Genesys et deux périphériques ACM (Pico et Proxmark).
Les droits du compte `osyn` permettent l’ouverture des deux ports via le groupe
`dialout`. Aucun ModemManager actif n’a été trouvé.

Pendant les diagnostics, le noyau a signalé à répétition :

```text
dwc_otg_hcd_urb_dequeue: Timed out waiting for FSM NP transfer to complete
```

Le Pico a alors cessé de répondre même au REPL ; les commandes de contrôle
USB ont retourné EPIPE/EPROTO. Le même type de blocage avec des périphériques
ACM et redémarrage par watchdog est documenté dans le
[suivi officiel du noyau Raspberry Pi, numéro 6172](https://github.com/raspberrypi/linux/issues/6172).
Cette correspondance justifie un essai contrôlé du pilote `dwc2` ; elle ne
constitue pas à elle seule la preuve que tous les redémarrages observés ont
la même cause. Le compte rendu de l’utilisateur et les nouvelles mesures sont
à rapprocher des journaux. Les mesures récentes de throttling étaient `0x0`.

## Changement proposé et récupération

`scripts/configure_usb_host.py plan` présente le changement. `apply`, réservé
au compte root et à la famille Pi 3, ajoute uniquement un bloc final dans
`/boot/firmware/config.txt` :

```ini
[all]
# >>> OSYN USB HOST (managed) >>>
dtoverlay=dwc2,dr_mode=host
# <<< OSYN USB HOST (managed) <<<
```

Les réglages d’affichage, l’autologin, SSH et les paramètres réseau ne sont
pas modifiés. Le script sauvegarde préalablement les octets originaux et leurs
empreintes sous `/var/lib/osyn-usb-host/state.json`. Il vérifie les modifications
et refuse de remplacer une configuration modifiée par l’utilisateur après son
application. `restore` rétablit les octets d’origine sans perdre la sauvegarde.
Aucun reboot n’est lancé automatiquement.

```console
cd /home/osyn/osyn
git pull --ff-only origin main
python3 scripts/configure_usb_host.py plan
sudo python3 scripts/configure_usb_host.py apply
sudo reboot
```

Si la validation n’est pas satisfaisante, par SSH :

```console
sudo python3 /home/osyn/osyn/scripts/configure_usb_host.py restore
sudo reboot
```

Après reboot, vérifier le pilote réellement actif, l’inventaire USB, le tactile,
la liaison Pico et le Proxmark, puis refaire le préflight et les tests graphiques.
Le coût CPU du pilote doit être mesuré. Tant que cela n’est pas fait, ne pas
présenter le réglage comme validé sur cet appareil.
