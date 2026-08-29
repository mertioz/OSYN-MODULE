# Validation Raspberry Pi du Centre réseau OSYN

OSY-M-45 reste `in progress` tant que les actions Wi-Fi et Bluetooth n'ont pas
été validées sur le Raspberry Pi réel. Les tests Windows utilisent uniquement
des backends simulés et ne modifient aucun réseau.

## Préparation

```console
cd /home/osyn/osyn
git pull --ff-only origin main
sudo apt-get update
sudo apt-get install --yes --no-install-recommends network-manager bluez rfkill
sudo systemctl enable --now NetworkManager.service bluetooth.service
command -v nmcli bluetoothctl rfkill busctl
systemctl is-active NetworkManager.service bluetooth.service
.venv/bin/python -m app.main network --json
```

La commande JSON doit rester valide même si un adaptateur ou un service est
absent. L'UI OSYN continue de tourner sans privilèges root; NetworkManager,
BlueZ et polkit décident des autorisations système.

`network --json` est un instantané sans effet de bord : il ne lance pas de scan
et une nouvelle instance ne reprend pas le cache mémoire de l'UI. Le bouton
**Scanner** soumet le job explicite qui remplit ce cache. Pour valider exactement
ce contrat dans une seule instance depuis SSH :

```console
.venv/bin/python - <<'PY'
import json
from app.configuration import load_config
from app.network.service import NetworkService
from app.runtime.service import RuntimeService

config = load_config()
runtime = RuntimeService(config.runtime)
try:
    network = NetworkService(runtime)
    before = network.snapshot()["wifi"]["access_points"]
    submitted = network.submit_wifi_scan()
    job = runtime.jobs_manager.wait(submitted.id, timeout=90)
    after = network.snapshot()["wifi"]["access_points"]
    print(json.dumps({
        "before": before,
        "job": job.to_dict(),
        "access_point_count": len(after),
        "access_points": after,
    }, ensure_ascii=False, indent=2))
finally:
    runtime.close()
PY
```

`before` doit être vide, le job `SUCCEEDED` avec un `count` non nul dans un
environnement radio réel, et `access_points` doit contenir les SSID/BSSID vus
par NetworkManager. Chaque point d'accès doit aussi conserver `frequency_mhz`
comme entier (par exemple `2437` ou `5200`), le canal NetworkManager et une
bande `2.4 GHz` ou `5 GHz`. Le backend demande le scan, attend une progression
bornée de `Device.Wireless.LastScan`, puis lit le cache avec `--rescan no`.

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
nmcli -t -e yes -f NAME,UUID,TYPE,DEVICE,AUTOCONNECT connection show
journalctl --user -u osyn-ui.service -b --no-pager -n 200
tail -n 200 logs/osyn.log
```

Aucun mot de passe en clair ne doit apparaître dans les logs ou l'historique
des jobs/événements OSYN.

## Bluetooth

Dans **Réseau → Bluetooth** :

1. vérifier que l'UI distingue alimenté, éteint, soft-block, hard-block et
   indisponible ;
2. avec un soft-block, toucher **Débloquer**, confirmer l'action puis allumer le
   contrôleur; si le système refuse l'accès à `/dev/rfkill`, l'UI doit afficher
   une erreur de privilège structurée et rester non-root ;
3. vérifier qu'un hard-block ne présente aucune action de contournement ;
4. lancer la découverte bornée et confirmer la présence d'appareils Classic et
   BLE avec adresse, RSSI, type et métadonnées ;
5. tester un pairing Just Works/confirmation ;
6. si disponible, tester un périphérique demandant PIN ou passkey ;
7. tester confiance/non-confiance, connexion/déconnexion et suppression.

Diagnostic SSH :

```console
bluetoothctl show
rfkill list bluetooth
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
