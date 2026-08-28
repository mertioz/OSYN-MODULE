# Consignes pour les agents Codex

## Plateforme cible

OSYN cible en priorité le Raspberry Pi 3 Model A+, sous Linux `armv7l`, avec Python 3.13 ou une version ultérieure.

## Architecture

- Conserver une architecture modulaire.
- Séparer clairement la logique applicative, l'abstraction matérielle, les pilotes matériels, l'interface utilisateur et la configuration.
- Ne pas transformer `app/main.py` en fichier monolithique.

## Matériel

Ne jamais supposer qu'un périphérique ou qu'une commande propre au Raspberry Pi existe. `vcgencmd`, le Pico, le Proxmark, les radios et l'écran peuvent être absents. Toute fonctionnalité matérielle doit échouer proprement et retourner une erreur exploitable sans faire planter l'ensemble de l'application.

- La découverte matérielle doit rester passive et ne jamais ouvrir automatiquement un port.
- Un périphérique découvert ou correspondant à un profil est seulement un candidat ; seul un futur pilote avec handshake peut le déclarer disponible.
- Les transports matériels doivent utiliser des timeouts finis, normaliser leurs erreurs et rester remplaçables par un fake en test.

## Sécurité des données

Ne jamais versionner de mots de passe, tokens, clés API, secrets, clés SSH ou identifiants personnels inutiles.

## Dépendances

- Éviter les dépendances lourdes ou inutiles.
- Privilégier la bibliothèque standard Python lorsqu'elle suffit.
- Justifier toute nouvelle dépendance.

## Tests

- Rendre les nouvelles fonctions testables sans matériel réel lorsque cela est possible.
- Utiliser des mocks ou des fakes pour le matériel.
- Veiller à ce que les tests exécutés sous Windows fonctionnent sans Raspberry Pi.

## Compatibilité

- Ne pas modifier un comportement déjà validé sans justification claire.
- Préserver autant que possible les interfaces publiques existantes.

## Git

- Produire des changements petits, cohérents et testés.
- Utiliser des messages de commit descriptifs.
- Ne jamais exécuter de `git push --force`.
- Le workflow actuel de ce projet autorise le développement direct sur `main`.
