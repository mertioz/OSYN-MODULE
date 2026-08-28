# OSYN MODULE

Socle applicatif modulaire de la mallette OSYN. La cible principale est un Raspberry Pi 3 Model A+ sous Raspberry Pi OS Lite 32 bits / Debian 13 (`armv7l`) avec Python 3.13+. Le développement et les tests sans matériel fonctionnent aussi sous Windows.

Ce socle ne contient encore aucun protocole matériel. Les déclarations Pico 2 W, Proxmark3, Sub-GHz, infrarouge et iButton sont des emplacements destinés à de futurs pilotes et n'accèdent à aucun périphérique.

## Architecture

```text
app/
  application.py          agrégation des diagnostics et des modules
  cli.py                  analyse des commandes et rendus humain/JSON
  configuration.py        lecture et validation de config/osyn.toml
  core/
    logging_setup.py      console et fichiers rotatifs
    system_info.py        informations système portables
    system_health.py      santé Raspberry avec fallback hors Raspberry
modules/
  base.py                 contrat OSYNModule, états et rapports
  registry.py             enregistrement et isolation des erreurs
  placeholders.py         déclarations des cinq futurs sous-systèmes
tests/                    tests unitaires sans matériel réel
```

Une exception levée par un module devient un rapport `ERROR`; elle n'interrompt pas le diagnostic des autres modules. Un futur pilote peut remplacer un placeholder en implémentant `OSYNModule.diagnose()` et en retournant un `ModuleReport`.

Les états communs sont :

| État | Signification |
| --- | --- |
| `AVAILABLE` | Le module est utilisable. |
| `UNAVAILABLE` | Le module est activé logiquement mais son pilote ou son matériel n'est pas disponible. |
| `DISABLED` | Le module est désactivé par la configuration. |
| `ERROR` | Le diagnostic du module a échoué. |
| `UNKNOWN` | L'état n'a pas encore pu être déterminé. |

Les cinq placeholders sont désactivés par défaut. Les activer dans la configuration les fait passer à `UNAVAILABLE`, jamais à `AVAILABLE`, tant qu'aucun vrai pilote n'existe.

## Commandes

L'affichage historique reste la commande par défaut :

```console
python -m app.main
```

La CLI structurée propose :

```console
python -m app.main status
python -m app.main modules
python -m app.main config
python -m app.main doctor
```

`status` regroupe le système, la santé et un résumé des modules. `doctor` ajoute la configuration effective et le diagnostic détaillé de tous les modules.

Chaque sous-commande accepte `--json`. La sortie standard contient alors uniquement un document JSON exploitable :

```console
python -m app.main status --json
python -m app.main modules --json
python -m app.main config --json
python -m app.main doctor --json
```

## Configuration

OSYN utilise TOML, lu avec `tomllib` de la bibliothèque standard. Copier `config/osyn.toml.example` vers `config/osyn.toml`, puis adapter les valeurs. Le fichier local `config/osyn.toml` est ignoré par Git.

Les sections disponibles couvrent le nom de l'appareil, la langue, le niveau et la rétention des logs, ainsi que l'activation logique des cinq modules. Aucun secret n'est attendu ni stocké. Un fichier absent ou partiel est complété par des valeurs sûres; une valeur ou une clé invalide produit une erreur contrôlée.

Un fichier alternatif peut être sélectionné avant la sous-commande :

```console
python -m app.main --config config/lab.toml doctor --json
```

## Logs

Le logger `osyn` écrit par défaut sur la console et dans `logs/osyn.log`. Le fichier tourne à 1 Mio avec trois archives, soit une empreinte par défaut d'environ 4 Mio au maximum. Les limites configurables sont volontairement bornées pour protéger la microSD. Tous les fichiers de `logs/`, y compris les archives rotatives, sont ignorés par Git.

Si le dossier de logs n'est pas accessible, OSYN reste fonctionnel et signale le problème sur la console. Les tests utilisent des dossiers temporaires ou désactivent l'écriture fichier.

## Tests et contrôles locaux

Aucun matériel OSYN n'est nécessaire :

```console
python -m unittest discover -v
python -m compileall app tests modules
git diff --check
```

La suite simule notamment l'absence de `vcgencmd` et de `/proc/meminfo`, les erreurs de pilotes, la configuration invalide, la rotation des logs et les sorties CLI/JSON. Elle ne dépend pas du hostname ni d'un périphérique connecté.

## Workflow Codex vers Raspberry Pi

```text
Codex sur PC Windows
    -> tests et smoke tests locaux
    -> commit puis push sur main
    -> GitHub
    -> git pull --ff-only sur le Raspberry Pi
    -> tests logiciels puis validations physiques
```

Sur le Raspberry réel, vérifier ensuite la température, le statut de throttling, le disque et la RAM. L'absence de Pico, Proxmark3, radio, interface IR ou iButton doit rester sans effet sur le démarrage du socle.
