# Observation passive et historique automatique

## Parcours

Outils contient RFID, iButton, Infrarouge, Sub-GHz et la bibliothèque. La route
ancienne `lf` est un alias de RFID ; le format des captures LF reste distinct
pour préserver ses règles de décodage/restauration. RFID affiche Scan et les
observations récentes. Le scan automatique essaie HF, puis LF uniquement après
une absence HF explicitement confirmée. Une erreur, un timeout ou une sortie
incomplète interrompt le scan. Les jobs et l’annulation restent hors Tk.

La détection ouvre une fenêtre contextuelle. MIFARE Classic propose Analyser et
Sources de clés ; les clés communes, la sélection personnelle et les anciennes
clés réussies sont des candidats à réauthentifier, limités à 32. Une nouvelle
analyse relit les blocs et n’utilise pas un ancien dump comme preuve de lecture.
Les secteurs acquis sont conservés pendant la progression et après Stop.

Les captures sont enregistrées automatiquement dans la bibliothèque privée.
Chaque identité possède compte, première/dernière observation et 32 dates
récentes. Les données mémoire contradictoires créent une version distincte ;
une simple redétection ne remplace pas un ancien dump par un identifiant vide.
Un dump Classic incomplet ne peut pas être exporté depuis le service ni l’UI.
Un dump complet propose nom et Exporter (.osyn, .bin, .eml). Fermer ne crée aucun
fichier externe. L’export utilise la création exclusive existante. La copie et
les restrictions de secteurs, UID, clés/trailers, confirmation du plan et
relecture restent dans Détails.

## Client Proxmark historique

Le Pi utilise toujours le protocole et le firmware 2016. L’inspection réelle du
client `d1057e7a2105d5e2696df185482176f22a5bd669` a confirmé `hf search`, `lf search`,
`hf mf chk` et `hf mf rdbl`. Le code de recherche HF masquait certains timeouts
quand `verbose=false`. Un diagnostic de fin de recherche est donc nécessaire
pour distinguer absence et timeout, même si le client termine avec code 0.

`scripts/prepare_legacy_hf_client.py` copie cette installation vers
`~/.local/share/osyn-proxmark3-observer`, instrumente seulement le retour timeout
et l’enveloppe HF, puis compile le client. L’installation originale reste intacte.
Aucun firmware/bootrom, nouveau protocole ou commande d’attaque n’est installé.
OSYN exige `OSYN_HF_SEARCH_OK` ; un timeout émet `OSYN_HF_SEARCH_TIMEOUT` et est
refusé. L’arrêt du champ puis la version sur la même connexion restent vérifiés.

## Pico Controller 1.5.0

IR RX démarre avec le firmware. Les interruptions GPIO écrivent seulement des
durées et niveaux dans un anneau préalloué de 2 048 entrées. La boucle USB traite
les frames hors interruption, avec attente `select.poll(10)` ; aucune boucle
de capture bloquante ne monopolise le Pico. La file garde huit frames et expose
les pertes. Chaque réponse contient au plus quatre frames et 1 600 durées au
total, sous la limite JSONL de 16 Kio. Un hôte absent ne bloque ni la réception
ni la rotation. Ctrl-C et l’arrêt du serveur détachent les interruptions.

`ir.observe` lit la file. Les événements valides conservent timings, date,
NEC/NEC extended, adresse et commande ; un signal inconnu reste brut. Les
répétitions NEC courtes sont reliées à une commande récente, sans inventer une
commande quand la frame précédente manque. 38 kHz est une hypothèse de replay,
pas une mesure de porteuse. IR TX demeure bas hors action Envoyer et reprend
RX après une exclusion de 150 ms suivant son propre envoi.

`subghz.observe` configure le profil 433,92 MHz OOK seulement après identité,
aller-retour des registres et confirmation MARCSTATE RX. Le défaut matériel
CC1101 connu demeure visible et interdit RX/TX. La radio collecte les timings
et des événements RSSI : seuil −75 dBm, maintien jusqu’à −82 dBm, trois mesures
consécutives, agrégats bornés à dix secondes. Ce sont des indices d’activité,
pas une identification certaine de modulation ou de protocole. Le mode livré
est Watch, sur un seul profil fixe ; aucun balayage multibande simultané n’est
annoncé. WatchProfile et les backends indépendants préparent un second module.
E07 reste non installé, sans pilote ni événement simulé en production.

## Cycle de vie et stockage

Le service hôte démarre en mode appliance après les backends ; la découverte
USB reste passive et le Pico doit avoir réussi son handshake. Un seul worker
attend entre les lectures des files, environ une requête par seconde et par
récepteur sain. Les verrous sont partagés avec les jobs manuels, prioritaires.
Un backend en erreur a son propre backoff 2–60 s. Maintenance suspend le service,
la reconnexion le rétablit et la fermeture termine le worker. Les transmissions
restent exclusivement des actions manuelles, indépendantes du worker passif.

Le premier événement valide est conservé immédiatement ; les répétitions sont
agrégées pendant 30 s, avec 64 entrées mémoire maximum. RF conserve des agrégats
par minute. Chaque type conserve au plus 500 captures automatiques ; les imports
manuels ne sont pas supprimés par cette rotation. SQLite réutilise ses pages
libérées. Les polls vides ne créent aucun job, événement historique ou log série
INFO. Les résultats des jobs ne contiennent ni UID ni clés ni octets de dump.

## Python

Nouveau, Ouvrir, Exécuter, Stop, Enregistrer, Plus. Code et Résultat restent
visibles, avec exemple indicatif dans l’éditeur vide et états en français.
Le navigateur de fichiers OSYN remplace la saisie obligatoire d’un chemin.
Plus conserve Enregistrer sous, Effacer résultat et Options avancées. Timeout,
stdout/stderr, permissions et arrêt des descendants restent ceux du Runner.
Aucune barre de défilement visible n’est ajoutée.

## Validation

Windows : suite complète et traversée graphique 1024×600 ; tests ciblés pour
HF/LF, historique, fenêtres, export, reprises, priorités matérielles, NEC,
tampon/rotation, bruit et RSSI. `scripts/soak_passive_observers.py --frames 100000`
a traité 3,166 heures virtuelles en 278,86 s : croissance mémoire après chauffe
21 971 octets, pic Python 134 502 octets, SQLite 28 672 octets, 376 écritures.
1 499 pertes attendues pendant les absences synthétiques d’hôte restent comptées.
Les fixtures n’ouvrent aucun port et n’alimentent pas la bibliothèque réelle.

Les résultats de déploiement et préflight réels sont consignés après validation.
Les cartes, badges, télécommandes et effets de replay nécessitent une cible
physique ; aucun résultat sur fixture ne valide électriquement le CC1101.

Références techniques : [IRQ MicroPython](https://docs.micropython.org/en/latest/library/machine.Pin.html),
[attente select](https://www.micropython.org/resources/docs/en/latest/library/select.html),
[RSSI CC1101, TI](https://www.ti.com/lit/ds/swrs061f/swrs061f.pdf).
