# OSYN Pico Controller Firmware v1

Version 1.6.0 : profil clavier 1600 Hz / 12 ms ; [validation des interactions](../../docs/interaction-responsiveness.md).
Évolution 1.5.0 : RFID unifié, historique automatique et observateurs passifs. Voir [le guide](../../docs/passive-observation-sprint.md).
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
- `buzzer.tone` (1400–5000 Hz, 10–100 ms)

Les capacités déclarées sont `system`, `status_led` et `buzzer`. Aucun backend CC1101, Proxmark, RFID/NFC, IR ou iButton n'est inclus.

`main.py` est volontairement court. `Ctrl-C` rend la main au REPL; une exception est imprimée puis le firmware s'arrête au lieu d'entrer dans une boucle de reboot. Avant déploiement, inspecter le Pico et refuser de remplacer un `main.py` qui ne porte pas le marqueur `OSYN PICO CONTROLLER`.

Le retour tactile et la validation appliance sont décrits dans [docs/appliance-interaction-validation.md](../../docs/appliance-interaction-validation.md).
