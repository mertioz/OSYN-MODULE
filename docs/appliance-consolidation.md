# Consolidation appliance : état de préparation

Base inspectée : `8aa243d` après le sprint Outils / Pico 1.2.0.
Les nouvelles modifications ci-dessous sont préparées sur Windows. Leur
validation physique sur le Pi est bloquée tant que SSH `osyn-pi` ne répond pas.
Ne pas interpréter les résultats des fixtures comme une réparation matérielle.

## Connexion Pico et persistance

La découverte USB reste passive. En mode appliance, une politique distincte
autorise un job de handshake pour l’identité Pico mémorisée, ou pour un unique
candidat Pico avant son premier handshake OSYN. La réussite conserve l’identité
USB stable et l’identifiant du contrôleur dans `~/.config/osyn/pico-controller.json`.
Aucun identifiant propre à l’appareil n’est versionné.

Le worker de données UI existant appelle le gestionnaire ; aucun thread de
reconnexion ni propriétaire série parallèle n’est créé. Un seul job peut être
en attente. Échecs : délais 2, 5, 15, 30 puis 60 s. Un ping toutes les 30 s
vérifie une liaison considérée prête, sans lancer de capture. Disparition,
changement de port ou erreur de liaison invalident les capacités acquises.
Une reconnexion doit confirmer l’identité précédemment enregistrée.

Maintenance et Déconnecter mettent la politique en pause persistante. Connecter
ou Relancer reprend la connexion. Le lease de la console USB est respecté,
ainsi que les jobs Pico/USB déjà actifs. `mpremote` reste réservé à la maintenance.
Les modes développement et simulation ne lancent pas de connexion automatique.

## Son et LED

`NORMAL_TOUCH` : 4000 Hz / 25 ms. `TOOLS_TOUCH` : 2000 Hz / 35 ms. Les valeurs
sont centralisées dans `app/ui/sound.py`. Le dock Outils et les boutons de ses
surfaces héritent du profil grave. Les appels programmatiques, rafraîchissements
et résultats de jobs restent silencieux. Un seul son peut être en cours ; aucun
backlog, retry sonore ou blocage de l’action. La préférence `ui_sounds` existante
reste l’autorité globale et n’est pas modifiée par une disparition du Pico.

Le firmware 1.3.0 initialise la LED via `Pin("LED")` à 1. Le diagnostic blink
la remet à 1 dans un finally, y compris après une interruption. Aucun chemin
de fermeture de transport hôte ne commande son extinction.

## Diagnostic Proxmark et CC1101

Le préflight et la capture RFID partagent désormais le même probe. Les erreurs
de permissions, client absent, timeout, incompatibilité et port indisponible
sont distinguées. Les détails de transport conservent opération, délai, nombre
de paquets et cause système, sans enregistrer les clés ou les dumps. Les échecs
du protocole historique ne sont plus perdus derrière l’échec du client externe.

La cause précise de l’échec RFID signalé par l’utilisateur reste à établir sur
le Pi. La session précédente avait observé un firmware Proxmark modifié de 2016
et un client RRG incompatible ; le protocole historique avait répondu à la
requête de version. Aucun firmware Proxmark n’a été changé.

Le diagnostic CC1101 conserve les lectures PARTNUM/VERSION avant et après une
réinitialisation TI lorsque la première identité est invalide. Il exige des
lectures stables, un état IDLE et un aller-retour de registre CHANNR, restauré
ensuite. Une réponse nulle, une identité non prise en charge, une instabilité
SPI ou une incohérence des registres restent des erreurs ; aucun RX/TX n’est
activé par ce test. Il faut encore relever ces valeurs sur le CC1101 réel pour
conclure à une cause logicielle ou matérielle.

`system.get_health` expose les états des pilotes déjà initialisés : IRQ de
réception, PWM IR, niveau de sortie, sonde et état radio. Les modules optionnels
restent initialisés seulement par une opération explicite. Leurs exceptions
conservent des détails structurés sans interrompre le contrôleur complet.

## Préflight reproductible

Après push et pull fast-forward, arrêter l’UI pendant le préflight :

```console
cd /home/osyn/osyn
git pull --ff-only origin main
systemctl --user stop osyn-ui.service
.venv/bin/python scripts/deploy_pico_controller.py --apply
.venv/bin/python scripts/preflight_appliance.py
systemctl --user start osyn-ui.service
```

Le préflight refuse root et une UI encore active. Il vérifie connexion Pico,
LED, acquittement des deux tons, initialisation/arrêt IR RX et TX, sonde iButton,
identité et arrêt radio, communication Proxmark, commande HF sans écriture,
bibliothèque temporaire et libération des leases. Le diagnostic IR TX émet
seulement trois impulsions totalisant 0,6 ms ; ce signal n’est jamais enregistré
comme une réception. `--no-sound` et `--no-ir-tx` permettent de ne pas exercer
ces sorties. Aucun Sub-GHz TX, écriture de carte, clonage ou flash Proxmark.

Les résultats séparent `PASS`, `FAIL` et `NEEDS PHYSICAL STIMULUS`. Une erreur
de communication n’est jamais reclassée comme simple absence de carte ou de
télécommande. Le contenu synthétique du test de stockage reste dans une base
temporaire, supprimée avant le retour du diagnostic.

La validation humaine finale n’est à demander qu’après réparation, préflight
réel sans FAIL, tests Windows/Pi, contrôle graphique et synchronisation Git.

## État des vérifications de cette préparation

- Windows : suite complète et compilation réussies ; contrôle du diff sans
  erreur ; smoke 1024×600 de 16 étapes sans exception. Le preflight Windows
  distingue correctement les matériels absents (FAIL) du stockage fonctionnel
  et des essais nécessitant un stimulus ; aucun résultat matériel positif n’est
  déduit de ce passage sans matériel.
- Pi : connexion SSH expirée à plusieurs reprises vers l’adresse configurée
  `192.168.1.124`, aucune réponse ICMP, nom `OSYN.local` non résolu. Le PC conserve
  son accès au réseau local. Aucun journal, port, registre ou firmware du Pi n’a
  pu être relu dans cette consolidation.
- Les résultats Pi du sprint précédent (Pico 1.2.0, buzzer acquitté, CC1101_ID,
  Proxmark historique 2016) sont des éléments de départ, pas une validation des
  nouvelles modifications. Le défaut RFID signalé et la cause matérielle exacte
  du CC1101 restent ouverts jusqu’au rétablissement de SSH.
- Aucune mise à jour de firmware Proxmark n’a été tentée. Le firmware Pico 1.3.0
  est préparé dans les sources mais n’a pas été déployé durant cette consolidation.
