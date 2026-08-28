# OSYN MODULE

Projet OSYN MODULE V1 pour Raspberry Pi 3 A+ et Raspberry Pi Pico 2 W.

Le dépôt contient actuellement le socle applicatif et les diagnostics système de la mallette OSYN. La cible principale est Raspberry Pi OS sur Linux `armv7l` avec Python 3.13+.

## Développement

Lancer l'application :

```console
python -m app.main
```

Lancer tous les tests locaux, sans matériel OSYN :

```console
python -m unittest discover -v
```

## Workflow OSYN

```text
Codex sur PC
    ↓
tests locaux
    ↓
commit sur main
    ↓
git push origin main
    ↓
GitHub
    ↓
git pull sur Raspberry Pi
    ↓
tests matériels sur le vrai OSYN
```

Les fonctions dépendantes du Raspberry Pi ou de périphériques doivent rester testables sans matériel réel et gérer proprement leur absence.
