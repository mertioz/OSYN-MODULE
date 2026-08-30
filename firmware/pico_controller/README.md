# OSYN Pico Controller Firmware v1

Firmware MicroPython minimal pour Raspberry Pi Pico 2 W. Il réutilise l'enveloppe JSONL `osyn-pico` version 1 du client Raspberry.

Commandes v1 :

- `system.ping`
- `system.get_info`
- `system.get_health`
- `system.get_capabilities`
- `system.reboot`
- `led.get`
- `led.set`
- `led.blink`

Les seules capacités déclarées sont `system` et `status_led`. Aucun backend CC1101, Proxmark, RFID/NFC, IR ou iButton n'est inclus.

`main.py` est volontairement court. `Ctrl-C` rend la main au REPL; une exception est imprimée puis le firmware s'arrête au lieu d'entrer dans une boucle de reboot. Avant déploiement, inspecter le Pico et refuser de remplacer un `main.py` qui ne porte pas le marqueur `OSYN PICO CONTROLLER`.
