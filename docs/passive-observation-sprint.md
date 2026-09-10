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
récentes. Les données mémoire contradictoires, y compris une clé récupérée différente,
créent une version distincte ;
une simple redétection ne remplace pas un ancien dump par un identifiant vide.
Un dump Classic incomplet ne peut pas être exporté depuis le service ni l’UI.
Un dump complet propose nom et Exporter (.osyn, .bin, .eml). Toucher le nom ouvre
le clavier tactile ; le nouveau nom est conservé même sans export. Fermer ne crée aucun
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
La compilation réutilise les bibliothèques SONAME déjà présentes, sans ajout de
dépendance applicative ni privilèges root. Le drain HF 14B `{0,0,0}` reste distinct
d’un timeout de lecture : le firmware historique ne produit aucun ACK pour cet
arrêt de champ, ce que confirme `SendRawCommand14443B`.
OSYN exige `OSYN_HF_SEARCH_OK` ; un timeout émet `OSYN_HF_SEARCH_TIMEOUT` et est
refusé. L’arrêt du champ puis la version sur la même connexion restent vérifiés.

## Pico Controller 1.5.0

IR RX démarre avec le firmware. Les interruptions GPIO écrivent seulement des
durées et niveaux dans un anneau préalloué de 2 048 entrées. La boucle USB traite
les frames hors interruption, avec attente `select.poll(10)` ; aucune boucle
de capture bloquante ne monopolise le Pico. La file regroupe les répétitions avant le transfert USB (y compris le maintien
d’une touche NEC), conserve la commande complète et un compteur. Elle garde
huit entrées et expose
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

Validation finale du code, 10 septembre 2026 :

- Windows Python 3.12 : 674 tests, PASS, deux ignorés pour la plateforme.
- Pi Linux armv7l / Python 3.13 : 674 tests avec affichage, PASS sans tests ignorés.
  La suite sans affichage a également passé ; ses tests graphiques sont ignorés.
- `compileall`, `git diff --check`, CLI doctor et préflight : exécutés. Windows
  signale proprement le matériel absent ; ce n’est pas une preuve matérielle.
- Traversée 1024×600 : 53 étapes/surfaces, dont 18 fenêtres, zéro erreur de
  parcours ni barre de défilement. Vérification visuelle Windows et Pi ; clavier,
  renommage, export, détails imbriqués et restauration des grabs sont couverts.
- Proxmark : firmware 2016 conservé, recherches génériques HF et LF réellement
  exécutées, résultat sans cible reconnu. Le Scan de l’interface de service a
  parcouru HF puis LF jusqu’à NO_CARD, sans masquer une erreur de transport.
- Pico : MicroPython 1.29.0, Controller 1.5.0, treize fichiers relus/compilés et
  handshake final vérifié. Le déploiement utilise `resume reset` pour éviter un
  soft reset implicite avant le reset matériel. LED, deux profils buzzer et
  pilote iButton : PASS ; lecture du contact/token à confirmer physiquement.
- IR : réception continue et TX bas confirmés. Deux essais réels de 180 s ont
  validé pause/reprise et reconnexion automatique après reset du Pico. Dernier
  essai : 3,75 % d’un cœur côté hôte, RSS 19 524–19 652 Kio, mémoire Pico stable
  entre les étapes de reset/initialisation, aucun événement inventé ni écriture
  de capture en l’absence de signal.
- Soak synthétique final : 100 000 frames, 3,166 h virtuelles, 271,22 s réelles.
  Croissance Python après chauffe 4 280 octets, pic 107 473 octets ; SQLite
  28 672 octets et 376 écritures. Zéro perte ; une entrée contenant les dix
  dernières répétitions reste en file à l’arrêt simulé de l’hôte.
- Soak sur le vrai MicroPython Pico avec GPIO synthétiques : 5 000 frames,
  5 000 observations comptées en une entrée ; mémoire libre identique après
  chauffe et à la fin : 404 272 octets. Aucune émission ni fixture en bibliothèque.
- Mesure du service sur Home pendant 120 s : 8,12 % d’un cœur (environ 2 % des
  quatre cœurs), RSS 40 427 520 → 40 480 768 octets, logs +1 224 octets, base
  captures stable à 28 672 octets. Les descripteurs observés varient de 8 à 10
  avec les échanges temporaires. Aucune preuve H24 réelle n’est revendiquée.
- Journaux de service et logs applicatifs inspectés ; pas de redémarrage
  inattendu. NO_CARD lors du scan sans cible est attendu et reste distinct
  d’un défaut de communication. Les erreurs du CC1101 restent visibles.

| Matériel / fonction | État réel |
| --- | --- |
| Proxmark USB, commandes HF/LF, protocole historique | PASS |
| Pico, IR RX continu, LED/buzzer, pilote iButton | PASS |
| Carte HF/MIFARE, badge LF, télécommande et effet du replay | NEEDS PHYSICAL TARGET |
| CC1101 433 | FAIL — registre attendu 85, lu 0 ; pas de surveillance RF opérationnelle |
| E07 / second module | NOT INSTALLED — architecture préparée, aucun pilote actif |

Les lectures/dumps complets, la copie vérifiée sur cible, le replay et le reboot
complet du Pi avec télécommande restent la séance physique finale. Les GPIO
synthétiques et fixtures ne valident jamais électriquement le CC1101. Les essais
ont préservé les captures réelles existantes ; les écritures de test utilisent
uniquement des répertoires temporaires.

ClickUp : commentaires factuels ajoutés aux tâches existantes de la mallette,
sans création de doublon ni validation physique revendiquée.

Références techniques : [IRQ MicroPython](https://docs.micropython.org/en/latest/library/machine.Pin.html),
[attente select](https://www.micropython.org/resources/docs/en/latest/library/select.html),
[RSSI CC1101, TI](https://www.ti.com/lit/ds/swrs061f/swrs061f.pdf).
