# Validation physique OSY-M-47 — Python Runner

Ce parcours cible le Raspberry Pi 3 Model A+ réel, l'écran tactile 1024×600 et la session normale `osyn`. Il ne nécessite aucun accès root dans OSYN. Conserver une session SSH ouverte pendant toute la validation afin de confirmer que l'appliance et l'accès distant survivent aux scripts fautifs.

## 1. Préparer et relever la référence

Depuis SSH, sans modifier le provisioning :

```console
cd /home/osyn/osyn
git pull --ff-only origin main
source .venv/bin/activate
python -m unittest discover -s tests -q
python -m compileall app tests modules provisioning scripts
git diff --check
systemctl --user restart osyn-ui.service
systemctl --user --no-pager status osyn-ui.service
free -m
ps -o pid,ppid,%cpu,rss,etime,cmd -u osyn
vcgencmd measure_temp || true
vcgencmd get_throttled || true
```

Attendus : service `active`, SSH toujours utilisable, écran Home revenu en 1024×600 et aucune exécution root. Si `vcgencmd` est absent, noter simplement « indisponible »; ce n'est pas un échec du runner.

Créer le dossier de test avec les droits normaux de `osyn` :

```console
mkdir -p /home/osyn/python-tests
```

## 2. Valider le clavier tactile sans clavier matériel

1. Débrancher tout clavier matériel et toucher **Python**, puis la zone de code.
2. Vérifier que le clavier OSYN apparaît automatiquement en bas, que l'en-tête et le dock se masquent, et que la zone de code ainsi que Nouveau/Ouvrir/Enregistrer/Exécuter/Stop restent visibles.
3. Avec les seules touches virtuelles, saisir `if True:`, utiliser **Entrée**, puis vérifier l'indentation automatique de quatre espaces.
4. Saisir `print("touch #1")` en utilisant **Shift** et **123#**. Vérifier au passage `() [] {} : ; = + - * / % < > _ . , ' " # \\ | & ! ? @` dans un brouillon, puis les supprimer avec sélection et **⌫**.
5. Utiliser **Tab**, **←**, **→**, **↑** et **↓**; confirmer que l'insertion et la suppression suivent le curseur Tk visible et remplacent la sélection réelle.
6. Toucher **Masquer**, puis retoucher le code : le clavier doit disparaître et réapparaître proprement.
7. Toucher successivement **Arguments** et **Dossier** : le clavier complet doit suivre le champ actif sans conserver le texte de l'autre champ.
8. Toucher la console de sortie en lecture seule : aucun clavier ne doit s'ouvrir.
9. Ouvrir **Enregistrer sous**, saisir entièrement au toucher `/home/osyn/python-tests/touch.py`, valider, puis rouvrir ce fichier depuis Files.
10. Dans Network, ouvrir la saisie d'un mot de passe Wi-Fi protégé sans confirmer la connexion. Vérifier le clavier complet, le masquage permanent du secret et l'absence d'historique/autocomplétion, puis annuler.
11. Ouvrir le dialogue IP statique sans appliquer les changements. Chaque champ doit afficher le pavé numérique compact avec chiffres et uniquement les séparateurs IP autorisés (`.`, `/`, `:`, `,`), puis annuler afin de préserver SSH.
12. Si une console USB série est disponible, toucher son champ d'émission et vérifier le même clavier complet; la console de réception ne doit jamais l'ouvrir.

Depuis SSH, pendant l'ouverture/fermeture répétée du clavier, vérifier que la RSS et le CPU de l'UI restent stables :

```console
ps -o pid,ppid,%cpu,rss,etime,cmd -u osyn
```

## 3. Créer, modifier, enregistrer et rouvrir

1. Toucher **Python**, puis **Nouveau**.
2. Saisir :

   ```python
   import sys

   print("stdout OSYN", flush=True)
   print("stderr OSYN", file=sys.stderr, flush=True)
   print("arguments:", sys.argv[1:], flush=True)
   ```

3. Vérifier les numéros de ligne, Tab à quatre espaces, Retour après `if True:` et l'indicateur `MODIFIÉ`.
4. Toucher **Enregistrer**, choisir `/home/osyn/python-tests/io_ok.py`, puis vérifier que `MODIFIÉ` disparaît.
5. Modifier une ligne, toucher **Nouveau**, puis vérifier que la confirmation de sauvegarde/abandon/annulation empêche toute perte silencieuse.
6. Ouvrir **Files**, aller dans `/home/osyn/python-tests`, sélectionner `io_ok.py`, puis **Ouvrir dans Python**.
7. Confirmer que le texte est chargé mais qu'aucune sortie n'apparaît et qu'aucun processus n'est lancé automatiquement.
8. Tester **Enregistrer sous** sur un nom existant et vérifier que le remplacement exige une confirmation explicite.

Depuis SSH, confirmer propriétaire et droits :

```console
ls -l /home/osyn/python-tests/io_ok.py
```

## 4. Succès, stdout, stderr et arguments

1. Dans le champ **Arguments**, saisir `alpha "deux mots"`.
2. Laisser **Dossier** vide pour utiliser le dossier du script.
3. Toucher **Exécuter** une seule fois.
4. Vérifier `RUNNING`, puis `SUCCEEDED`, le code `0`, la durée et l'horodatage.
5. Vérifier que stdout et stderr sont tous deux visibles, ainsi que `['alpha', 'deux mots']`.
6. Ouvrir l'onglet **Historique** et vérifier chemin/script, état, durée et code, sans copie de toute la console.
7. Vérifier qu'un second toucher **Exécuter** est désactivé pendant une exécution active.

## 5. Erreur de syntaxe, exception et code non nul

Exécuter successivement trois fichiers créés dans l'éditeur :

```python
if True print("syntaxe")
```

```python
raise RuntimeError("exception OSYN")
```

```python
raise SystemExit(7)
```

Pour chacun, vérifier `FAILED`, stderr/traceback lisible et code non nul. Après chaque échec, naviguer vers Home, Files, Network et USB, puis revenir à Python. Le dock, l'horloge et SSH doivent rester réactifs; `systemctl --user is-active osyn-ui.service` doit toujours répondre `active`.

## 6. Stop, délai et nettoyage des descendants

Pour Stop, enregistrer puis exécuter :

```python
import time

while True:
    print("vivant", flush=True)
    time.sleep(0.2)
```

Toucher **Stop**. Vérifier `STOPPING`, puis `CANCELLED` en moins de quelques secondes, sans gel de l'écran.

Pour le timeout, régler temporairement `timeout_seconds = 3.0` dans `[python_runner]` de `config/osyn.toml`, redémarrer `osyn-ui.service`, relancer le même script sans toucher Stop et vérifier `STOPPING`, puis `TIMED OUT` avec une raison explicite.

Pour les descendants, exécuter :

```python
import subprocess
import sys
import time

child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
print("PID enfant", child.pid, flush=True)
while True:
    time.sleep(0.2)
```

Noter le PID, toucher Stop, puis vérifier depuis SSH :

```console
ps -p PID_NOTÉ -o pid,ppid,state,cmd
```

Attendu : aucun processus restant après le délai de grâce borné.

## 7. Sortie bruyante et limites

Exécuter :

```python
import sys

for index in range(200_000):
    print("OUT", index)
    print("ERR", index, file=sys.stderr)
```

Pendant l'exécution, naviguer dans la console et utiliser **Effacer console**. Attendus : écran toujours réactif, mémoire bornée, fin normale ou arrêt manuel propre, et indication que l'ancienne sortie a été tronquée si la limite est atteinte. L'onglet Historique ne doit pas contenir les 400 000 lignes.

Pendant la boucle CPU et la sortie bruyante, relever depuis SSH :

```console
free -m
ps -o pid,ppid,%cpu,rss,etime,cmd -u osyn
vcgencmd measure_temp || true
vcgencmd get_throttled || true
```

Vérifier que seul le subprocess consomme fortement le CPU, que la RSS de l'UI reste stable après la fin, que la machine ne swap/throttle pas anormalement et que la température reste acceptable pour le boîtier utilisé. Avec la limite CPU par défaut, une boucle pure doit finir en `FAILED` avec une raison de limite CPU; le service UI doit rester `active`.

## 8. Permissions et non-exécution implicite

Depuis SSH :

```console
printf 'print("protégé")\n' > /home/osyn/python-tests/read-only.py
chmod 0444 /home/osyn/python-tests/read-only.py
```

Ouvrir le fichier dans Python, modifier le texte et toucher **Enregistrer**. Attendu : message clair de lecture seule/permission refusée et fichier inchangé. Restaurer ensuite :

```console
chmod 0644 /home/osyn/python-tests/read-only.py
```

Brancher un stockage USB contenant un `.py` et vérifier qu'il n'est jamais exécuté au branchement, à la découverte, à l'ouverture du volume dans Files ni à l'ouverture dans l'éditeur. Seul un toucher explicite sur **Exécuter** doit lancer le script.

## 9. Clôture de la validation

Après tous les scénarios :

```console
systemctl --user --no-pager status osyn-ui.service
journalctl --user -u osyn-ui.service -n 100 --no-pager
free -m
vcgencmd measure_temp || true
vcgencmd get_throttled || true
```

Noter pour OSY-M-47 : commit testé, saisie complète sans clavier matériel, modes texte/symboles/numérique/secret, focus et reflow 1024×600, création/édition/sauvegarde/ouverture, stdout, stderr, syntaxe, exception, Stop, timeout, nettoyage enfant, sortie bornée, RAM/CPU/température, survie UI/runtime, SSH et absence d'exécution implicite. Conserver la tâche `in progress` jusqu'à ce que tous ces points aient été confirmés sur le Raspberry Pi physique.
