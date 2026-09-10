# Validation USB du 10 septembre 2026

Le Raspberry Pi 3 A+ fonctionnait avec le noyau `6.18.39+rpt-rpi-v7`, le pilote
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
Le coût CPU du pilote doit être mesuré. La validation effective est consignée
ci-dessous ; le toucher réel de l’écran reste un stimulus humain.

## Résultat après application et reboot par l’utilisateur

Le 10 septembre, `/sys/bus/platform/devices/3f980000.usb/driver` pointe vers
`dwc2`. Le bloc géré est présent dans la configuration de boot. Le Pico,
le Proxmark et le tactile sont énumérés avec ce pilote. La sauvegarde root
reste protégée ; le compte appliance n’a pas accès à son contenu.

Le préflight retrouve le Pico 1.3.0 et le protocole Proxmark historique. Une
séquence de 30 pings Pico, dix probes Proxmark et dix sélections HF ne produit
aucune erreur de transport. Le client Proxmark de référence 2016, dont les
essais précédents coïncidaient avec une perte du Pi, termine maintenant les
commandes de version/sélection HF/arrêt FPGA en 0,34 s, code retour 0. Aucune
carte n’est sélectionnée ; cela ne vaut pas validation d’une carte réelle.

Aucun nouveau blocage FSM NP ou contrôle USB EPIPE/EPROTO n’a été relevé durant
ces vérifications. Le boot contient des reconnexions Proxmark et deux alertes
de sous-tension antérieures à la reprise. Un troisième épisode apparaît
pendant les validations graphiques (uptime 907,9 à 912,1 s), sans interruption
du service ou des contrôles Pico. Chaque épisode est suivi de « Voltage
normalised ». Le registre de throttling garde leur historique (`0x50000`) ;
les bits d’état actuel sont nuls à la dernière mesure. Ces événements ne
prouvent pas la cause de l’échec CC1101.

La reconnexion automatique Pico est réactivée. Le service démarre sur Home,
effectue son handshake puis son contrôle périodique avec succès. Le CC1101
conserve son erreur CHANNR (écriture 85, lecture 239) après correction USB ;
le préflight reste donc FAIL pour la radio, dont RX/TX restent désactivés.

Après les 594 tests Pi, 17 tests graphiques et le parcours de 26 étapes/dix
dialogues, le service reste actif sur Home en 1024×600, sans redémarrage
automatique. Mesure au repos sur 30 s : UI 4,3 % d’un cœur, RSS 31 668 Kio,
activité système 3,54 % sur les quatre cœurs, température 35,9 °C. Les journaux
du service ne montrent pas de nouvelle erreur de transport. Cette observation
confirme le fonctionnement de DWC2 pendant cette session ; elle ne constitue
pas un essai d’endurance prolongé ni une validation physique du toucher.
