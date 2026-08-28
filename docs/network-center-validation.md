# Validation Raspberry Pi du Centre réseau OSYN

OSY-M-45 reste `in progress` tant que les actions Wi-Fi et Bluetooth n'ont pas
été validées sur le Raspberry Pi réel. Les tests Windows utilisent uniquement
des backends simulés et ne modifient aucun réseau.

## Préparation

```console
cd /home/osyn/osyn
git pull --ff-only origin main
sudo apt-get update
sudo apt-get install --yes --no-install-recommends network-manager bluez
sudo systemctl enable --now NetworkManager.service bluetooth.service
command -v nmcli bluetoothctl
systemctl is-active NetworkManager.service bluetooth.service
.venv/bin/python -m app.main network --json
```

La commande JSON doit rester valide même si un adaptateur ou un service est
absent. L'UI OSYN continue de tourner sans privilèges root; NetworkManager,
BlueZ et polkit décident des autorisations système.

## Wi-Fi

Dans **Réseau → Wi-Fi** :

1. lancer Scanner et vérifier SSID, BSSID, signal, canal/bande et sécurité ;
2. connecter un réseau de test ouvert, puis un réseau WPA avec le clavier
   tactile masqué ;
3. accepter l'avertissement indiquant que SSH/IP peuvent être coupés ;
4. vérifier les détails de la connexion active et changer de réseau ;
5. déconnecter explicitement ;
6. réactiver un profil enregistré, puis oublier explicitement un profil de
   test.

Ne pas utiliser le réseau SSH de maintenance pour le premier essai. Vérifier
après l'action :

```console
nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status
nmcli -t -f NAME,UUID,TYPE,DEVICE connection show
journalctl --user -u osyn-ui.service -b --no-pager -n 200
tail -n 200 logs/osyn.log
```

Aucun mot de passe en clair ne doit apparaître dans les logs ou l'historique
des jobs/événements OSYN.

## Bluetooth

Dans **Réseau → Bluetooth** :

1. vérifier l'état du contrôleur et son activation/désactivation ;
2. lancer la découverte bornée et confirmer la présence d'appareils Classic et
   BLE avec adresse, RSSI, type et métadonnées ;
3. tester un pairing Just Works/confirmation ;
4. si disponible, tester un périphérique demandant PIN ou passkey ;
5. tester confiance/non-confiance, connexion/déconnexion et suppression.

Diagnostic SSH :

```console
bluetoothctl show
bluetoothctl devices
systemctl status bluetooth.service --no-pager
journalctl -u bluetooth.service -b --no-pager -n 200
```

## LAN / USB-Ethernet

Sans adaptateur, l'écran doit afficher un état vide explicite. Avec un
adaptateur USB-Ethernet, son nom réel (`enx…`, `enp…` ou autre) doit apparaître
automatiquement avec lien, MAC, IPv4/IPv6, méthode IP, passerelle, DNS et routes.

Tester ensuite la création d'un profil DHCP. Ne tester le profil statique que
sur un sous-réseau de laboratoire connu, puis activer et oublier le profil via
l'UI. OSYN ne suppose jamais le nom `eth0`.

## Critères de clôture

- UI 1024x600 sans clipping sur les trois onglets réseau ;
- scans et actions ne bloquent jamais la navigation ;
- avertissements SSH/IP visibles avant les actions disruptives ;
- erreurs polkit/service/timeout compréhensibles ;
- aucun secret dans les logs, jobs, événements ou base OSYN ;
- crash recovery de l'UI toujours fonctionnel.
