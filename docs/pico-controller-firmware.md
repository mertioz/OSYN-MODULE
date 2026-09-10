# OSY-M-49 — OSYN Pico Controller Firmware v1

Ce document conserve le jalon initial. La version actuelle 1.5.0 et sa validation sont décrites dans [le guide des observateurs](passive-observation-sprint.md).
## Rôle

Le Pico 2 W devient un contrôleur d'appliance sous l'autorité du Raspberry Pi. L'utilisateur normal ne lui envoie pas de source Python arbitraire. Le firmware v1 déclare uniquement les composants physiquement intégrés et validables sans module externe :

- `system` ;
- `status_led` ;
- `buzzer` sur GP22, ajouté en v1.1.0.

CC1101 433, CC1101 868/915, Proxmark3, RFID/NFC, IR et iButton ne sont ni implémentés ni déclarés.

## Protocole

Le firmware réutilise l'enveloppe JSONL `osyn-pico` version 1 de `app/protocols/pico_v1.py` : nom/version, identifiant de requête, type, commande, payload objet, résultat `ok` et erreur structurée. La limite reste 16 384 octets. Les champs inconnus, versions/types incorrects, JSON malformés, payloads non objets et lignes surdimensionnées sont refusés.

Commandes v1 :

- `system.ping` ;
- `system.get_info` ;
- `system.get_health` ;
- `system.get_capabilities` ;
- `system.reboot` ;
- `led.get` ;
- `led.set` ;
- `led.blink` ;
- `buzzer.tone` (2000–5000 Hz, 10–100 ms).

Il n'existe aucune commande `eval`, `exec`, shell ou Python arbitraire. Le diagnostic LED borne nombre, intervalle et durée totale à cinq secondes.

## Arborescence Pico

```text
/
  main.py
  osyn_controller/
    __init__.py
    constants.py
    protocol.py
    hardware.py
    controller.py
    server.py
```

La source correspondante est sous `firmware/pico_controller/`. `main.py` est volontairement minimal. Ctrl-C rend la main au REPL; une exception est imprimée et arrête le serveur, sans boucle de reboot. `boot.py` n'est pas modifié.

## États hôte

```text
OFFLINE
  -> DETECTED / CANDIDATE
  -> MICROPYTHON (maintenance validée)
  -> OSYN_CONTROLLER_READY (handshake osyn-pico réel)

handshake invalide -> ERROR ou INCOMPATIBLE
```

VID/PID ou nom de produit ne suffisent jamais à produire `OSYN_CONTROLLER_READY`. Le client ouvre le port résolu depuis l'identité partagée, envoie des requêtes corrélées et exige `controller=osyn-pico`, version 1 et capacité `system`.

## Propriété du transport

`PicoTransportCoordinator` autorise un seul mode par identité :

- `controller` pour les requêtes structurées ;
- `maintenance` pour mpremote, fichiers et mise à jour ;
- `serial_console` pour la console experte Appareils.

Les jobs runtime réservent en plus `pico` et `usb`. La console conserve son lease après le job de connexion et le libère seulement à la déconnexion/disparition. Une maintenance ne force jamais silencieusement la fermeture d'un autre propriétaire; elle retourne `PICO_TRANSPORT_BUSY`.

## Déploiement physique différé

Le déploiement doit passer par le Raspberry Pi après accès SSH et inspection du Pico. Avant toute écriture :

1. résoudre le port actuel sans le coder en dur ;
2. lister la racine distante ;
3. lire tout `main.py` existant ;
4. arrêter si `main.py` ne porte pas le marqueur `OSYN PICO CONTROLLER` ;
5. préserver chaque fichier inconnu ;
6. entrer explicitement en mode maintenance et vérifier les copies ;
7. redémarrer le Pico puis exécuter le handshake contrôleur.

La présente session n'a pas déployé le firmware, car SSH non interactif vers le Pi a échoué. Aucun fichier Pico n'a donc été inspecté ou remplacé.

Le retour tactile et la validation appliance sont décrits dans [appliance-interaction-validation.md](appliance-interaction-validation.md).
