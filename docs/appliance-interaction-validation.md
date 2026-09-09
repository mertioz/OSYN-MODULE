# Interaction appliance — septembre 2026

## Changements

Le firmware `osyn-pico` v1.1.0 ajoute `buzzer.tone` et la capacité `buzzer`
au protocole JSONL v1 existant. Seul GP22 est utilisé (montage passif validé
avec transistor 2N2222). Fréquence entière 2000–5000 Hz, durée entière
10–100 ms, rapport cyclique 50 %. Les booléens, champs supplémentaires et
valeurs hors limites sont rejetés. Le PWM est créé inactif, puis détruit et
GP22 remis à zéro dans un `finally`. Le GPIO démarre à zéro et est arrêté
avant reboot. L'exécution synchrone bornée sur le Pico finit avant la réponse :
une perte du client ou une entrée malformée ultérieure ne prolonge pas le son.
Ni commande GPIO libre, ni exécution Python distante n'est ajoutée.

Le réglage utilisateur `ui_sounds` est activé par défaut et persiste avec
l'apparence. `app/ui/sound.py` centralise 4000 Hz, 25 ms et l'intervalle minimal
de 100 ms. Les activations natives des boutons ttk, cases et options déclenchent
un worker unique sans backlog ni retry. Les appels programmatiques, rafraîchissements,
sélections, scans et notifications automatiques sont silencieux. Le bouton
« Tester le son » remplace son retour tactile par son unique commande de test.
Le dispatch à idle donne la priorité à l'action réelle. Les erreurs sonores
restent sans effet sur l'action et sont journalisées seulement en DEBUG.

Les bips ne créent pas de jobs/historique SQLite à chaque touche. Le service
Microcontrol réutilise le client corrélé et le même lease exclusif contrôleur;
il cède aux jobs Pico/USB actifs. Maintenance et console série gardent leur
propriété. Une connexion explicite avec handshake est requise dans « Contrôleur
Pico » après lancement/rebranchement : aucune ouverture à la découverte.
Une ancienne version de firmware sans `buzzer` reste compatible et silencieuse.

Les neuf destinations conservent leur identité interne et leurs fonctions.
Libellés français cohérents, aide courte dans l'en-tête, états Pico « à connecter »
et « prêt » distincts, connexion Pico en action principale, modules absents et
détails techniques dans Détails, permissions fichiers accessibles dans Détails,
et maintenance défilable. Le champ Files `_pending_device_id`, initialisé par
erreur sur Home uniquement, est maintenant initialisé sur Files.

## Cause du plein écran établie sur le Pi

Avant correction, le service transmet déjà `--fullscreen --hide-cursor`, labwc
0.9.8 lance Tk via Xwayland sur HDMI-A-1 en 1024×600, mais la fenêtre OSYN a
une géométrie `1024x600+1+27` et aucun état `_NET_WM_STATE_FULLSCREEN`.
La règle gérée vise aussi l'ancien titre « OSYN · Control Surface » au lieu
de « OSYN · Appliance ».

Reproduction isolée sur le même affichage : Tk avec thème seul reste fullscreen;
l'ajout d'un `Toplevel` indépendant, même retiré de l'écran, fait perdre le plein
écran initial. Déclarer la notification transitoire de la fenêtre principale
avec `transient(root)` résout la reproduction. Cette relation est maintenant
appliquée à `ToastOverlay`; aucun sleep, polling de fullscreen ou touche simulée
n'est utilisé dans le démarrage.

Le nouveau `ui --appliance` impose plein écran et curseur masqué, sans raccourci
Escape de sortie, et fournit une classe stable `OSYNAppliance`. La règle labwc
de décoration est limitée à cette classe et aux fenêtres normales; les dialogues
et lancements de développement ne sont pas concernés. Le service généré ajoute
ce mode. Le chemin autologin/labwc/systemd, les timeouts, la récupération et SSH
sont conservés. La signification du sélecteur est documentée par
[labwc](https://labwc.github.io/labwc-config.5.html#window_rules).

## Validation reproductible

```console
python -m unittest discover -q
python -m compileall -q app tests modules provisioning scripts firmware
git diff --check
python -m app.main doctor --json
python -m app.main hardware --json
python scripts/smoke_appliance_ui.py
```

Le smoke parcourt les neuf écrans et les trois onglets Réseau sans ouvrir de
matériel. `--screenshots <dossier>` est une option QA utilisant Pillow, déjà
fourni par l'environnement Codex; aucune dépendance applicative n'est ajoutée.
Sur le Pi, employer `DISPLAY=:0` et éventuellement `--appliance`.
Les tests graphiques sont sautés si Tk n'a pas d'affichage; les autres tests
fonctionnent sans matériel. Pour le test de régression labwc réel, utiliser
`DISPLAY=:0 .venv/bin/python -m unittest tests.test_ui_interaction -q`.

Après commit/push Windows et pull fast-forward Pi, le firmware doit être
inspecté et sauvegardé en maintenance, copié depuis les sources versionnées,
relu et comparé, puis redémarré et testé par `MicrocontrolService`.
L'UI doit être arrêtée pendant cette maintenance. Ne pas toucher aux fichiers
inconnus ni à `boot.py`. Une réparation des fichiers gérés s'effectue avec :

```console
sudo python3 scripts/provision_raspberry_pi.py repair --yes
LABWC_PID=$(pgrep -u "$(id -u)" -x labwc) labwc --reconfigure
systemctl --user restart osyn-ui.service
```

Le rollback reste celui de `provisioning/raspberry_pi.py` et conserve les
sauvegardes initiales. Ne pas modifier manuellement les fichiers gérés : leur
empreinte de suivi doit rester cohérente.

La perception du son, le toucher physique, le retrait du câble et la stabilité
thermique prolongée doivent être confirmés sur l'appareil; les événements UI
synthétiques ne constituent pas une confirmation humaine de ces points.

## Résultats de la session du 9 septembre 2026

- Sources applicatives déployées depuis Windows : `6fc6461`, puis libellés Home
  finalisés dans `8ead4a2`, puis états sonores précisés dans `fe1c09d`. Chaque version a été poussée puis récupérée par
  `git pull --ff-only origin main`; aucun fichier source n'a été édité sur le Pi.
- Suite Windows : 517 tests, deux exclusions de plateforme. Compilation de `app tests modules provisioning scripts firmware`,
  vérification du diff et commandes doctor/hardware/UI/provisioning plan : succès.
  Smoke graphique Windows : neuf destinations plus les trois onglets Réseau,
  1024×600, aucune exception. Captures relues, contrôles bas de Settings ajustés.
- Suite Pi sans DISPLAY : 510 tests, huit exclusions sans affichage. Avec `DISPLAY=:0`, les huit tests
  `tests.test_ui_interaction` passent. Smoke Pi : onze étapes 1024×600, toutes
  réellement fullscreen, contenu de 425 px de haut, aucune exception.
- Firmware distant inspecté avant écriture : marqueur OSYN confirmé, fichiers
  connus sauvegardés dans `data/pico-backup-20260909-150830` sur le Pi. Les sept
  fichiers versionnés ont été copiés puis téléchargés et comparés octet pour
  octet. `boot.py` et les autres fichiers n'ont pas été modifiés. Un premier
  accès de maintenance a rencontré le défaut RTS/DTR EPROTO déjà connu;
  l'adaptateur existant et ses vérifications ont ensuite été utilisés.
- Handshake réel via `MicrocontrolService` : firmware 1.1.0, capacités `system`,
  `status_led`, `buzzer`. Job `buzzer_test(4000,25)` réussi, réponse corrélée
  `{active: false, duration_ms: 25, frequency_hz: 4000}`. `play_feedback(4000,25)`
  réussi sur le même chemin client; refus en maintenance et libération des leases
  confirmés. Aucun `mpremote` n'intervient dans le chemin des bips.
- Réparation privilégiée effectuée par l'utilisateur : rc.xml et unité mis à
  jour, snapshots originaux préservés, aucun reboot. Configuration labwc
  rechargée avec son PID de session; unité vérifiée et service redémarré.
- Fenêtre du service : classe appliance, `_NET_WM_STATE_FULLSCREEN`, position
  `(0,0)`, taille exacte 1024×600, capture sans cadre. Après SIGABRT contrôlé,
  systemd relance le service automatiquement (`NRestarts=1`) et le même état
  fullscreen est confirmé. Le dernier redémarrage normal reste stable.
- SSH actif et activé. RSS observée environ 31 Mio; température 39–40 °C.
  `get_throttled=0x50000` était déjà présent avant modifications : bits historiques,
  aucun bit de throttling courant. Mesure brève, pas une certification thermique
  prolongée du boîtier.
- Le contrôle final a relevé des épisodes brefs de sous-tension (`0x50005`),
  revenus à `0x50000` au repos. Le journal noyau confirme des épisodes identiques
  le 7 septembre et à 14:45 le 9 septembre, avant tout déploiement du sprint.
  Ce point d'alimentation préexistant reste à examiner physiquement; il ne faut
  pas présenter la validation logicielle comme une résolution de cette anomalie.
- ClickUp : lecture OSY-M-44 refusée avec `Team not authorized`, même avec le
  workspace authentifié explicite. Aucun commentaire, doublon ou changement
  de statut n'a été envoyé.

L'utilisateur a confirmé physiquement : plein écran sans cadre, disposition
1024×600, navigation, bip de test et des boutons, silence après désactivation,
retour du son après réactivation, aucune tonalité continue ni backlog lors de
taps rapides, navigation intacte Pico débranché, retour du son après reconnexion.
Aucune anomalie observée lors du dernier parcours.

Le premier essai sonore humain était silencieux car l'instance UI, redémarrée,
était restée candidate : aucun handshake n'y avait encore été lancé. Le firmware
1.1.0 était bien déployé. Une activation de « Connecter le Pico » dans l'UI réelle
a produit un job réussi; « Tester le son » a ensuite envoyé `buzzer.tone` et reçu
sa réponse de succès sans erreur. Après cette connexion, le parcours humain
complet ci-dessus a réussi. Aucun changement de câblage, GP22 ou fréquence n'a
été nécessaire. Réglages distingue désormais son activé et Pico réellement prêt;
le résultat terminal du test sonore est affiché même si le registre ne change
pas, pour ne pas masquer une éventuelle erreur asynchrone.
