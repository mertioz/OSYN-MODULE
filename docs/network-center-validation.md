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
id
test ! -e /dev/rfkill || test -r /dev/rfkill
test ! -e /dev/rfkill || test -w /dev/rfkill
.venv/bin/python -m app.main network --json
systemctl --user restart osyn-ui.service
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

Le dernier `test` doit réussir dans la session appliance locale qui exécute
`osyn-ui.service`. Un échec n'autorise pas à lancer l'UI en root : reproduire
l'action depuis l'écran, relever l'erreur structurée `PRIVILEGE_DENIED` et
conserver OSY-M-45 `in progress` jusqu'à correction de la politique système.

## Wi-Fi : bascule contrôlée

Préparer un téléphone ou un second point d'accès avec un SSID unique, par
exemple `OSYN-M45-TEST`, en WPA2-Personal, WPA3-Personal ou mode transition.
Ne jamais passer son mot de passe dans une commande, un argument de processus
ou une variable d'environnement. Garder l'écran tactile accessible et noter le
SSID/IP de maintenance avant l'essai :

```console
nmcli -t -e yes -f DEVICE,TYPE,STATE,CONNECTION device status
hostname -I
```

Dans **Réseau → Wi-Fi** :

1. activer le hotspot secondaire, toucher **Scanner**, puis vérifier le SSID,
   BSSID, signal, canal/bande et la sécurité de `OSYN-M45-TEST` ;
2. toucher **Connecter**, lire et accepter l'avertissement SSH/IP, puis saisir
   le secret uniquement avec le clavier tactile masqué et valider ;
3. attendre le job `SUCCEEDED`; confirmer dans l'en-tête que le SSID actif et
   l'adresse IP ont changé. Une session SSH de maintenance peut se terminer ;
4. dans la liste **Réseaux enregistrés**, toucher **Activer** sur le profil de
   maintenance, accepter à nouveau l'avertissement, puis vérifier le retour du
   SSID/IP d'origine ;
5. réactiver le hotspot de test depuis son profil enregistré, toucher
   **Déconnecter**, accepter l'avertissement et vérifier l'état déconnecté ;
6. réactiver le profil de maintenance ; lorsque le hotspot n'est plus actif,
   toucher **Oublier** sur son profil de test et confirmer sa disparition. Le
   bouton **Oublier** doit rester désactivé sur le profil actif afin d'empêcher
   la suppression accidentelle du réseau de maintenance.

Ne pas oublier le profil de maintenance. Après le retour sur ce réseau,
vérifier :

```console
nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status
nmcli -t -e yes -f NAME,UUID,TYPE,DEVICE,AUTOCONNECT connection show
journalctl --user -u osyn-ui.service -b --no-pager -n 200
tail -n 200 logs/osyn.log
```

Aucun mot de passe en clair ne doit apparaître dans les logs ou l'historique
des jobs/événements OSYN. Examiner ces sorties sans rechercher le secret en le
plaçant lui-même dans `grep`, l'historique du shell ou un argument de commande.

## Bluetooth : parcours physique exact

Mettre à portée un périphérique Classic pairable (par exemple un casque) et,
si possible, un périphérique BLE connectable. Pour créer de façon contrôlée le
soft-block initial, l'administrateur peut exécuter une fois depuis SSH :

```console
sudo rfkill block bluetooth
rfkill list bluetooth
systemctl --user restart osyn-ui.service
```

La commande de préparation est privilégiée, mais toutes les actions OSYN qui
suivent doivent être effectuées par l'UI non-root de l'utilisateur appliance.

Dans **Réseau → Bluetooth** :

1. vérifier le badge **BLOCAGE LOGICIEL**, toucher **Débloquer**, lire la
   garantie d'absence de contournement hard-rfkill, puis confirmer ;
2. attendre `network.bluetooth.rfkill_unblock` en `SUCCEEDED`, vérifier le badge
   **ÉTEINT**, toucher **Allumer**, puis vérifier **ACTIF** ;
3. toucher **Scanner** et attendre la fin de la découverte bornée Classic +
   BLE ; vérifier nom, adresse, RSSI et type, puis ouvrir **Détails** pour les
   états, UUID, données fabricant et données de service ;
4. mettre le périphérique cible en mode pairing, toucher **Pairer**, choisir le
   mode réellement demandé : **Just Works**, **Confirmation**, **PIN** ou
   **Passkey**. Pour PIN/passkey, utiliser uniquement l'entrée tactile masquée ;
   pour Confirmation, attendre que le vrai code BlueZ apparaisse dans le
   dialogue OSYN, le comparer à celui du périphérique, puis confirmer ou
   refuser ;
5. attendre `network.bluetooth.pair` en `SUCCEEDED` et vérifier que la carte se
   rafraîchit comme pairée ; toucher **Faire confiance** ou **Retirer
   confiance** et vérifier le nouvel état dans **Détails** ;
6. toucher **Connecter**, vérifier **CONNECTÉ** et le fonctionnement du profil
   distant, puis **Déconnecter** et vérifier le retour à l'état déconnecté ;
7. toucher **Retirer**, confirmer et vérifier la disparition du périphérique ;
   il ne doit pas réapparaître à cause d'un état BlueZ obsolète. Un nouveau
   scan explicite doit le retrouver non pairé s'il reste découvrable ;
8. toucher **Éteindre**, puis **Allumer**, et vérifier les deux changements
   d'état.

Le code de comparaison transite uniquement dans le canal mémoire éphémère du
job. Les PIN, passkeys et codes BlueZ sont expurgés des sorties avant qu'une
erreur puisse atteindre les logs, événements, résultats ou SQLite.

Si l'étape de déblocage échoue, le job doit afficher
`PRIVILEGE_DENIED · BlueZ · controller.rfkill_unblock` (ou un code BlueZ plus
précis), et l'UI doit rester utilisable et non-root. Si un hard-block est
présent, l'UI doit afficher **BLOCAGE MATÉRIEL** sans proposer de contournement.

Diagnostic SSH :

```console
bluetoothctl show
rfkill list bluetooth
bluetoothctl devices
test ! -e /dev/rfkill || test -w /dev/rfkill
systemctl status bluetooth.service --no-pager
journalctl -u bluetooth.service -b --no-pager -n 200
journalctl --user -u osyn-ui.service -b --no-pager -n 200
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
