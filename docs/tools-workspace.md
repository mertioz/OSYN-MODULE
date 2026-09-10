# Outils : captures, dictionnaires et restauration

Évolution 1.5.0 : RFID unifié, historique automatique et observateurs passifs. Voir [le guide](passive-observation-sprint.md).
Le workspace réutilise Capture, CaptureStore, ToolsService, les jobs runtime
et le propriétaire de transport existants. La découverte reste passive ; la
politique appliance reconnecte séparément le Pico connu. Le Proxmark reste un
périphérique USB du Pi. DWC2, les profils sonores et les préférences ne changent pas.

## Parcours

RFID, iButton, Infrarouge, Sub-GHz et Captures enregistrées forment les cinq
entrées. RFID regroupe HF/NFC et LF. Détection → historique automatique → analyse
contextuelle est le parcours commun ; l’export complet et les écritures restent
explicites. L’IR observe en continu en mode appliance ; la radio attend une
validation SPI réelle. Ouvrir ou inspecter une capture ne déclenche aucun envoi.


Capture conserve le format `osyn.capture` version 1, UUID, date avec fuseau,
protocole, brut, décodage, origine, notes et analyse, avec une limite totale de
128 Kio. Les anciens fichiers restent lisibles ; les captures LF autrefois classées RFID
avec `band=lf` sont normalisées sans perdre leurs données. La catégorie `lf` distingue
les identifiants basse fréquence des secteurs MIFARE. Les états sont calculés
depuis les données : COMPLETE, PARTIAL, RAW_ONLY, IDENTIFIER_ONLY,
AUTHENTICATION_REQUIRED ou INCOMPATIBLE. Une affirmation importée ne débloque
jamais un pilote. Les formats non pris en charge échouent explicitement.

La bibliothèque SQLite privée, paginée, permet renommer, modifier les notes,
importer/exporter et comparer. Les différences de blocs/pages, les données
absentes et les géométries incompatibles sont distinguées. `.osyn` préserve les
captures partielles ; `.bin`/`.eml` nécessitent tous les blocs et les clés nécessaires
à la reconstruction des trailers. Aucune clé inconnue n’est remplacée par une
valeur prétendument récupérée.

## MIFARE Classic

HF utilise le chemin natif historique du Proxmark 2016 présent, ou le client RRG
compatible lorsque ce dernier est confirmé. Mini, 1K et 4K sont reconnus par le
chemin historique ; les dumps 2K restent représentables sans prétendre identifier
une variante que le lecteur n’a pas confirmée. La lecture est limitée à 32 clés,
120 s plus la commande courante, annulable entre les opérations. L’UID est revérifié
et les secteurs complètement acquis sont conservés après Stop.

Les dictionnaires ont un nom, un protocole, une validation/déduplication et un
stockage SQLite privé. Six clés communes sont intégrées ; imports depuis Fichiers
et saisie manuelle sont disponibles. Maximum 32 dictionnaires personnels,
32 entrées/4 Kio par dictionnaire. Le gestionnaire connaît aussi le format de mot
de passe T55xx, mais l’UI ne propose pas d’essai sur les identifiants LF, IR ou
DS1990A. Aucun moteur exhaustif universel n’est fourni.

Les associations A/B récupérées sont conservées dans la capture privée et ne
figurent pas dans les jobs/logs. Les trailers bruts restent masqués ; l’export
complet peut les reconstituer seulement avec des clés connues. Les droits d’accès
et leurs bits complémentaires sont décodés ; une clé B lisible dans le trailer
n’est pas présentée comme une authentification B réussie. Afficher les valeurs
récupérées exige une action dans Détails.

La restauration livrée copie les **blocs de données** accessibles vers une carte
de même capacité. Le lecteur historique et la cible sont revérifiés ; les clés
et permissions de la cible sont testées sans écriture. Bloc fabricant 0, UID,
clés A/B et paramètres d’accès sont préservés. Aucun pilote de carte « magic »
positivement identifiable n’est livré : l’UI ne propose donc pas d’écriture UID.
Une restauration de données ne constitue pas un clone universel.

## LF 125 kHz

L’environnement réel possède le client Proxmark historique construit depuis
`d1057e7a2105d5e2696df185482176f22a5bd669`, installé sous
`~/.local/share/osyn-proxmark3-legacy/client/proxmark3`. Il est utilisé pour les
démodulateurs LF, sans modifier le firmware. Les commandes constantes passent
par argv et un fichier privé temporaire ; sorties limitées à 64 Kio, délai de
20 s, arrêt du champ et fermeture. Le même lease USB protège HF et LF.

Le passage entre client LF et protocole natif tient compte du firmware observé :
FPGA_OFF impose 200 ms et ce Proxmark émet une notification de commande nulle.
Le nettoyage attend 250 ms, consomme cette notification, puis demande une
version sur la même connexion avant fermeture. Les probes attendent aussi
un intervalle calme de 250 ms (synchronisation bornée à 800 ms). Une commande
nulle reste une erreur dans une réponse de lecture mémoire ; elle n’est pas
acceptée comme un bloc vide. Ce comportement a été isolé sur le matériel,
sans attribuer cette désynchronisation au pilote DWC2.

`lf search` identifie automatiquement les familles ; OSYN interprète les
résultats confirmés EM410x, HID Prox et Indala. Les autres formats sont annoncés
non pris en charge, sans inventer d’identifiant ou de secteurs. Une action
Mémoire T55xx permet la lecture des huit blocs d’une cible non protégée dont
configuration et traçabilité ont été relues. Les mots de passe protégés,
T5555/Q5 et configurations ambiguës ne disposent pas ici d’un parcours d’écriture.

La copie EM410x prépare les blocs 1/2 et la configuration RF/64 Manchester d’une
cible T55x7 compatible. La traçabilité de page 1 et le bloc de mot de passe sont
préservés. Les données précèdent la configuration. La vérification compare les
blocs puis relit l’identifiant par le démodulateur EM410x. HID/Indala restent en
lecture : aucun bouton ne promet leur restauration.

Un dump mémoire T55x7 peut aussi restaurer les blocs 1 à 6 sur une cible dont
la configuration est identique. La configuration, le bloc 7 réservé et la
traçabilité usine sont conservés. Les zones source non lues ou réservées qui
diffèrent sont explicitement exclues et produisent un résultat partiel ; aucun
changement implicite de protocole ou de mot de passe n’est proposé.

## iButton et firmware Pico 1.4.0

Le ROM de huit octets et son CRC restent la base. DS1990A/TM1990 est un identifiant
seul, sans secteurs ni dictionnaire ; aucun clone de ROM inscriptible n’est supposé.
La capacité supplémentaire `ibutton_memory` enrichit la sonde GP15 existante,
sans inventer un nouveau module physique.

Les DS1992 (famille 08, quatre pages) et DS1993 (06, seize pages) disposent d’un
pilote mémoire spécifique. Chaque page fait 32 octets. `ibutton.read_page` relit
les octets deux fois et vérifie le ROM. `ibutton.write_page` exige confirmation,
vérifie adresse, flags et données du scratchpad avant copie, puis relit la page.
Leur SRAM est alimentée par leur batterie interne ; ce pilote n’est pas appliqué
aux familles EEPROM nécessitant d’autres conditions électriques. La restauration
mémoire conserve le ROM. Les autres familles restent identifiables, sans faux
pilote universel de mémoire, authentification ou écriture.

## IR et Sub-GHz

IR conserve NEC/NEC extended, adresse/commande et timings bruts. Une trame brute
valide reste rejouable à 38 kHz, même sans décodage ; aucune porteuse n’est mesurée
par le récepteur démodulé. RX utilise un anneau IRQ continu et une file bornée ; les fenêtres de 700 ms
restent disponibles pour les diagnostics. TX est limité à 200 ms, avec PWM arrêté,
sortie basse et suppression de sa propre réception pendant 150 ms. La bibliothèque ne déclenche pas le TX. L’envoi utilise la même revue
source/cible/compatibilité/vérification que les restaurations ; la confirmation
est liée à l’identifiant et à l’empreinte de la capture affichée, pour refuser
un résultat remplacé pendant la revue.

Sub-GHz conserve le profil 433,92 MHz OOK. Des trames tri-state PT2262 compatibles,
répétées à l’identique avec synchronisation, permettent une classification de
format à code fixe probable. Cette reconnaissance est une inférence depuis les
timings, pas une identification du circuit physique. Les signaux inconnus,
roulants/stateful ou authentifiés ne sont pas proposés comme clones réutilisables.
L’émission exige aussi une communication CC1101 vérifiée, la politique TX activée,
une confirmation, au plus 100 ms et dix secondes entre envois. TX reste désactivé
par défaut. Le défaut SPI réel CHANNR attendu 85/observé 239 reste visible et
bloque la radio (la dernière reprise après reset a lu 0, également invalide) ; ce sprint ne change ni le GPIO ni l’alimentation.

## Plan d’écriture commun

Le plan en mémoire porte un identifiant aléatoire, l’empreinte de la source,
l’identité de la cible, chaque avant/après, les zones exclues, les éléments
préservés et la méthode de vérification. Il expire en cinq minutes et sa
confirmation est consommée une seule fois. Changer la source impose un nouveau
plan. La cible et les octets avant écriture sont revérifiés avant chaque zone.

L’UI montre le plan puis exige **Confirmer l’écriture**. Exécution sur les workers,
limite 120 s avec fin de relecture immédiate bornée à dix secondes. Stop termine
la vérification de la zone déjà tentée puis arrête les suivantes. Les résultats
VERIFIED/PARTIAL/FAILED distinguent zones vérifiées, échouées, non écrites et
exclues. Les clés privées des plans ne sont pas incluses dans leur aperçu.

## Interface sans barres de défilement

Aucun widget Scrollbar ni style de barre OSYN ne subsiste. Canvas, Text et Treeview
conservent molette Windows/trackpad, événements Linux Button-4/5 et glissement.
Un glissement consomme le relâchement et ne déclenche pas le bouton survolé.
Shift-glisser conserve la sélection native du texte. Le code Python revient
à la ligne visuellement sans modifier le fichier ni supprimer les numéros.

Les sélecteurs de fichiers natifs sont remplacés par un sélecteur OSYN à six
entrées par page, avec filtre/type, chemin direct et clavier tactile existant.
Il réutilise FileExplorer sur un worker, avec sa limite de liste ; un chemin
précis reste accessible lorsque la liste est tronquée. Aucun espace de barre
n’est réservé. Détails, dictionnaires et plans restent défilables et copiables.
En plein écran appliance, les dialogues gèrent leur position sans décoration
système ; leurs dimensions et leurs coordonnées sont contrôlées sur 1024×600
pour garder toutes les commandes accessibles.

## Validation reproductible

```console
python -m unittest discover -s tests -q
python -m compileall -q app tests modules provisioning scripts firmware
git diff --check
python scripts/smoke_appliance_ui.py --details
```

Le smoke parcourt 31 étapes et 13 dialogues et recherche les Scrollbar dans
l’arbre des widgets. Les nouveaux tests couvrent états/imports, accès MIFARE,
dictionnaires, plans sans écriture, cible remplacée, confirmation unique,
annulation avec relecture, vérification échouée, LF/EM410x, pages iButton et
accessibilité des contenus sans barre. Les fixtures ne sont jamais enregistrées
dans la bibliothèque réelle et ne constituent pas une validation physique.

Après push Windows et pull fast-forward sur le Pi, arrêter l’UI, utiliser
`scripts/deploy_pico_controller.py --apply`, puis `scripts/preflight_appliance.py`.
Le déploiement sauvegarde les fichiers gérés, relit taille/CRC/octets et compile
chaque fichier avec MicroPython avant le handshake final. Relancer ensuite le
service et vérifier la reconnexion automatique ; aucune connexion manuelle n’est
requise dans l’usage appliance normal. Le préflight n’écrit aucun token/badge.
Les cibles de lecture/écriture, la télécommande et le toucher restent des essais
physiques distincts des preuves de transport. Voir aussi la
[validation DWC2](usb-host-validation.md).

## Carte V1 conservée

| Fonction | GPIO Pico 2 W (broche physique) |
| --- | --- |
| IR RX / TX | GP13 (17) / GP14 (19), modules 5 V, RX via 1 kΩ |
| iButton | GP15 (20), pull-up 4,7 kΩ vers 3,3 V |
| CC1101 SPI0 | MISO GP16 (21), CS GP17 (22), SCK GP18 (24), MOSI GP19 (25) |
| CC1101 signaux | GDO0 GP20 (26), GDO2 GP21 (27), alimentation 3,3 V uniquement |
| Buzzer | GP22 (29), étage 2N2222 validé, alimentation 3,3 V |

## Références

- [NXP MIFARE Classic EV1, accès et mémoire](https://cache.nxp.com/docs/en/data-sheet/MF1S50YYX_V1.pdf).
- [DS1992/DS1993, ROM, mémoire et scratchpad](https://www.analog.com/media/en/technical-documentation/data-sheets/ds1992-ds1993.pdf).
- [Proxmark historique : commandes](https://github.com/Proxmark/proxmark3/blob/d1057e7a2105d5e2696df185482176f22a5bd669/include/usb_cmd.h), [MIFARE](https://github.com/Proxmark/proxmark3/blob/d1057e7a2105d5e2696df185482176f22a5bd669/client/cmdhfmf.c), [LF et EM410x](https://github.com/Proxmark/proxmark3/blob/d1057e7a2105d5e2696df185482176f22a5bd669/armsrc/lfops.c).
- [PT2262 et formes tri-state, rc-switch](https://github.com/sui77/rc-switch/blob/master/RCSwitch.cpp).
- [TI CC1101](https://www.ti.com/lit/ds/symlink/cc1101.pdf).
