# Outils et captures OSYN V1

Les changements de reconnexion, de son et de LED du firmware 1.3.0 sont décrits
dans [la consolidation appliance](appliance-consolidation.md). Ce document
conserve la description du protocole et des outils introduits en 1.2.0.

## Architecture et navigation

`Outils` remplace intégralement la destination `Appareils` dans le dock.
Les routes `devices` et `wireless` sont supprimées, sans alias. `Plus` contient
Contrôleur Pico, USB et Réglages. USB conserve inventaire passif, détails,
console série, fichiers et transferts MicroPython ; les notifications ouvrent
cette destination. Files, Python, Network et les réglages sonores sont conservés.

Le parcours commun est **Lire / écouter → analyse → enregistrer → rouvrir**.
La bibliothèque ajoute import, export, notes, pagination et comparaison de deux
captures. Les secteurs MIFARE et les timings se trouvent dans Détails. Aucun
écran ne lance automatiquement une lecture, une écriture ou une émission.
Le bip tactile existant reste un retour de bouton explicite.

```text
Tk ToolsScreen → ToolsService → jobs runtime existants
                       ├── PicoToolAdapter → lease exclusif → osyn-pico JSONL
                       ├── ProxmarkAdapter → protocole historique / client RRG
                       └── Capture / analyse → CaptureStore SQLite local
```

Les anciens backends Wireless déclaratifs ont été retirés. Les capacités et
diagnostics radio ont leur place dans le module Pico et l’outil Sub-GHz.
Un Proxmark est un périphérique USB du Pi, jamais un module du Pico.

## Carte matérielle validée par l’utilisateur le 9 septembre 2026

Cette carte remplace les anciennes hypothèses de câblage. Les numéros entre
parenthèses sont les broches physiques du Pico 2 W.

| Module configuré | Connexion |
| --- | --- |
| IR RX, récepteur 38 kHz HALJIA | VCC 5 V, GND commun, OUT → 1 kΩ → GP13 (17), sans diviseur |
| IR TX, module 3 broches | VCC 5 V, GND commun, DAT → GP14 (19), sans diviseur |
| iButton DS1990A/TM1990, sonde 2 fils | DATA GP15 (20), pull-up 4,7 kΩ vers 3,3 V, GND commun |
| CC1101 433, SPI0, cristal 26 MHz | 3,3 V uniquement ; MISO GP16 (21), CS GP17 (22), SCK GP18 (24), MOSI GP19 (25), GDO0 GP20 (26), GDO2 GP21 (27) |
| Buzzer | GP22 (29) → 1 kΩ → base 2N2222 ; émetteur GND ; collecteur buzzer − ; 3,3 V → 100 Ω → buzzer + |

L’UI sépare **configuré**, **support du firmware** et **mesure effectuée**.
IR, buzzer, LED et sonde ne s’auto-identifient pas. Un signal reçu ou un ROM à
CRC valide constitue une observation, pas une détection physique permanente.
Le CC1101 expose une vérification SPI explicite de PARTNUM/VERSION. Un firmware
ancien continue de fonctionner pour système, LED et buzzer ; les outils absents
restent indisponibles jusqu’à une mise à jour puis un handshake explicite.
Le futur 868/915 MHz n’est pas déclaré comme module installé ou utilisable.

## Firmware Pico 1.2.0

L’enveloppe `osyn-pico` reste en version 1, limitée à 16 384 octets. Les commandes
1.1.0 ne changent pas. Les pilotes optionnels sont importés lors de leur première
opération, isolant leurs erreurs des commandes système et du buzzer GP22.

| Commande | Comportement et bornes |
| --- | --- |
| `ir.capture` | GP13, IRQ dure, tampon préalloué 1024 durées ; fenêtre 50–700 ms, fin de trame après 20 ms inactifs |
| `ir.transmit` | GP14 PWM 38 kHz, rapport 1/3, un seul signal ≤200 ms ; PWM détruit et sortie basse dans finally |
| `ibutton.read` | READ ROM 0x33, un token sur la sonde ; 8 octets, CRC Dallas ; aucune écriture mémoire |
| `subghz.check` | PARTNUM/VERSION SPI, CS libéré, attente CHIP_RDYn ≤10 ms ; aucune émission |
| `subghz.capture` | Profil 433,92 MHz OOK asynchrone, fenêtre ≤700 ms, RSSI ponctuel, retour IDLE dans finally |
| `subghz.transmit` | Profil fixe, −10 dBm nominal, un signal ≤100 ms, intervalle ≥10 s ; données basses et retour IDLE |
| `tools.stop` | Arrêt des instances déjà ouvertes ; n’initialise pas les modules |

La réception est synchrone seulement sur le Pico : l’hôte exécute les fenêtres
sur les workers existants et vérifie Stop entre les requêtes. Écoute totale
10 s / 16 tentatives maximum ; une requête en cours reste bornée par le transport.
Perdre le client ne prolonge donc jamais l’écoute ou l’émission. Un signal tronqué
ou trop volumineux ne devient pas une capture rejouable.

L’analyse IR reconnaît NEC / NEC extended avec contrôle des octets inverses ;
les autres signaux gardent leurs timings bruts. Sub-GHz conserve les impulsions
OOK, sans prétendre identifier un protocole, un code tournant ou un chiffrement.
La lecture iButton identifie certaines familles mais ne lit pas leur mémoire.
Aucun pilote de token réinscriptible ou d’écriture de carte n’est livré.

L’envoi Sub-GHz est désactivé par défaut dans `[tools]`. Il doit être activé
explicitement pour une installation autorisée et conforme à la réglementation
locale. Le seul profil livré est 433,92 MHz OOK ; la limite logicielle ne constitue
pas une certification radio. L’IR et la radio exigent une confirmation présentant
le signal, sa durée et sa porteuse/fréquence. Aucun envoi continu n’est proposé.

## Proxmark

Le client officiel [RRG/Iceman](https://github.com/RfidResearchGroup/proxmark3)
est optionnel et s’exécute uniquement après une action. Le chemin peut être
défini par `tools.proxmark_executable`, résolu dans PATH ou trouvé dans
`~/.local/share/osyn-proxmark3/client/proxmark3`. Son absence n’empêche pas OSYN
de démarrer. Le candidat USB ne devient pas une carte détectée sans réponse
valide ; le firmware RRG compatible est vérifié par `hw version`.

L’inspection réelle a révélé un firmware modifié de novembre 2016, incompatible
avec le protocole NG du client RRG. OSYN utilise aussi le protocole historique de
cet appareil, sans modifier son firmware : paquets fixes 544 octets, version,
sélection ISO 14443-A et lecture MIFARE de bloc uniquement. Transport OSYN
remplaçable par un fake, réinitialisation explicite du tampon, 2,5 s et 16 paquets
maximum par requête, fermeture dans finally. Aucun port n’est ouvert pour choisir
le backend avant une action utilisateur. Une version 2016 est exigée. Ce chemin
ne nécessite aucun exécutable supplémentaire. LF/EM410x reste réservé au chemin
RRG, car son analyse historique n’est pas intégrée.

Commandes internes autorisées : `hw version`, `hf 14a reader`,
`lf em 410x reader`, `hf mf chk` avec taille et clé validées, `hf mf rdbl` avec
bloc/type/clé validés. Aucun champ ne reçoit du shell ou une commande libre.
`--incognito` empêche historique, préférences et logs du client ; les commandes
avec clés passent par stdin, jamais dans argv. Sorties ≤64 Kio, commande ≤20 s,
arrêt/kill borné et répertoire temporaire isolé. La console USB partage le même
lease d’identité pour empêcher deux propriétaires du port.

HF identifie ISO 14443-A et les SAK usuels Classic Mini/1K/4K ; SAK n’est qu’une
indication de technologie. LF lit l’identifiant EM410x. La mémoire n’est lue
activement que pour Classic. Le test explicite emploie six clés communes ou une
liste utilisateur de 32 clés maximum / 4 Kio. Budget 120 s plus la commande
courante (≤20 s). L’UID est revérifié avant et après chaque secteur. Stop conserve
les secteurs complètement vérifiés ; une nouvelle lecture peut compléter les
blocs restés non lus. Aucun moteur exhaustif, autopwn, écriture ou clonage.

Le chemin historique vérifie les clés par des lectures authentifiées bornées.
Une absence de succès ne distingue pas une mauvaise clé d’un droit de lecture
refusé ; l’UI dit donc « non confirmée ». Les clés restent en mémoire seulement.

## Format et stockage

`app/captures` fournit `osyn.capture` version 1 : outil, date avec fuseau, protocole,
données brutes, décodage, matériel utilisé, nom, notes et analyse. L’identifiant
est un UUID hexadécimal. Validation du schéma, des types et des tailles à l’import.
La taille totale est limitée à 128 Kio. Les captures ne sont jamais sérialisées
dans les événements ou résultats des jobs ; ces derniers conservent seulement
le nom de l’opération.

SQLite, transactions et index local ; fichier à permissions 0600 sous Linux,
créé à la première opération de bibliothèque sur un worker. Les pages ont 30
entrées, sans lecture disque périodique. Par défaut :
`~/.local/share/osyn/captures.sqlite`, configurable avec `tools.library_path`.

Export/import `.osyn` JSON pour les quatre outils ; `.bin` et `.eml` pour des
dumps Classic complets. Un bloc non lu vaut `null`, pas une fausse suite de zéros.
Les clés des trailers lus par OSYN sont masquées et le champ `keys_redacted`
l’indique : ces captures doivent rester en `.osyn`, car un export brut perdrait
cette distinction. Les dumps complets importés sont conservés comme fournis.
Une nouvelle importation reçoit un nouvel UUID et ne remplace pas une capture.
Un export refuse d’écraser un fichier existant sans autorisation explicite.

## Validation et déploiement

```console
python -m unittest discover -q
python -m compileall -q app tests modules provisioning scripts firmware
git diff --check
python -m app.main doctor --json
python -m app.main hardware --json
python scripts/smoke_appliance_ui.py
```

Les fixtures de tests sont synthétiques et ne constituent pas une preuve de
réception réelle. Elles couvrent formats, CRC, NEC, secteurs, clés, sorties
Proxmark, propriété du transport, timeout/Stop et nettoyage des IRQ/PWM/radios.
Le smoke parcourt le dock, Plus, six surfaces Outils et les trois onglets réseau.

Après commit/push depuis Windows, sur le Pi :

```console
cd /home/osyn/osyn
git pull --ff-only origin main
systemctl --user stop osyn-ui.service
.venv/bin/python scripts/deploy_pico_controller.py --apply
.venv/bin/python scripts/smoke_tools_hardware.py --buzzer
DISPLAY=:0 .venv/bin/python scripts/smoke_appliance_ui.py --appliance
systemctl --user start osyn-ui.service
```

Le déploiement refuse un `main.py` étranger, sauvegarde les fichiers gérés sous
`data/pico-backup-*`, relit chaque copie et conserve `boot.py` et les fichiers
inconnus. Ne pas exécuter la maintenance en parallèle de l’UI. La validation
humaine nécessite une télécommande 38 kHz, un iButton et une carte autorisée.
Le feedback tactile demande à nouveau « Connecter le Pico » dans l’instance UI
après son redémarrage, conformément à la découverte passive existante.

Références d’implémentation : [TI CC1101 SWRS061I](https://www.ti.com/lit/ds/symlink/cc1101.pdf),
[IRQ MicroPython](https://docs.micropython.org/en/latest/reference/isr_rules.html),
[RP2 MicroPython](https://docs.micropython.org/en/latest/rp2/quickref.html),
[commandes Classic du client RRG](https://github.com/RfidResearchGroup/proxmark3/blob/v4.21611/client/src/cmdhfmf.c).

Le protocole historique suit les [définitions de novembre 2016](https://github.com/Proxmark/proxmark3/blob/d1057e7a2105d5e2696df185482176f22a5bd669/include/usb_cmd.h)
et la [structure de sélection HF](https://github.com/Proxmark/proxmark3/blob/d1057e7a2105d5e2696df185482176f22a5bd669/include/mifare.h).
