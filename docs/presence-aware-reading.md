# Lecture sur cible présente et analyse hors ligne

La consultation d’un historique ne déclenche aucune opération RF. « Voir les
données » affiche les métadonnées, blocs, droits d’accès et clés déjà récupérés.
Les comparaisons et l’export d’un dump complet fonctionnent sans carte ni lecteur.

Un Scan explicite conserve immédiatement l’identifiant et les métadonnées. Le
popup centré propose « Analyser la carte » pour une identification fraîche.
Une entrée historique incomplète propose « Continuer la lecture ». Cette action
demande la carte, vérifie son UID et sa capacité, puis reprend les données
manquantes. La disponibilité USB du Proxmark n’est jamais une preuve de présence.

## Contrôle pendant une lecture

- Chaque authentification ou lecture d’un bloc est encadrée par une sélection
  de la cible. Les clients historique et RRG utilisent le même moteur de lecture.
  Aucun dictionnaire global `hf mf chk` n’est lancé en arrière-plan.
- Au premier échec RF, aucune nouvelle authentification n’est envoyée. Les
  contrôles de présence sont espacés de 500 ms, en plus du temps du transport.
  Trois échecs confirment « Carte retirée — replacez la même carte pour continuer ».
- Le retour du même UID et de la même capacité permet la reprise automatique
  pendant une attente de 30 secondes. Ensuite, la lecture reste sauvegardée et
  peut être reprise avec « Continuer la lecture ». Un UID ou une capacité
  différents arrêtent immédiatement la session ; aucune authentification ne
  poursuit cette session sur la nouvelle cible.
- Chaque clé et bloc confirmé est sauvegardé immédiatement, même au milieu d’un
  secteur. Les essais infructueux confirmés sont mémorisés sous forme
  d’empreintes bornées lors de la sauvegarde suivante et à la sortie, y compris
  après annulation. Les blocs déjà lus et secteurs complets sont conservés.
- Stop et la fermeture du popup arrêtent le travail actif en conservant les
  données. Ouvrir à nouveau l’historique n’arme aucun suivi de présence.

Les transports restent synchrones et bornés : une commande déjà envoyée peut
finir avant que le retrait soit détecté (2,5 s maximum par échange historique,
20 s par commande du client RRG). Un résultat qui traverse un échec de présence
ou un changement d’identité n’est pas associé au dump ; il est relu après
vérification. Le budget de lecture est de 120 secondes, avec une dernière fenêtre
de vérification/attente bornée. La vérification utilise l’identité exposée par
le protocole ; elle ne distingue pas deux supports présentant la même identité.

## Autres supports

Les pages iButton sont liées au ROM et reprennent uniquement les pages manquantes.
Les lectures T55x7 sont liées à la traçabilité usine et à la configuration. Pour
passer d’un identifiant EM410x à sa mémoire T55x7, l’identifiant sélectionné est
d’abord vérifié, puis la traçabilité du support est établie. Aucun dictionnaire
MIFARE n’est appliqué aux autres technologies. Les préparations et exécutions de
restauration restent liées à leur cible et gardent leur confirmation explicite.

## Vérification

Les régressions simulent absence, faux contact, retrait pendant un dictionnaire,
retour du même UID, substitution, changement de capacité, annulation, délais,
reprise depuis une capture sérialisée et analyse/export hors ligne. Les tests
graphiques vérifient les libellés, l’absence d’authentification à l’ouverture et
l’état de retrait à 1024 × 600 sans barre de défilement visible.

Validation du 10 septembre 2026, correctif `a7ea813` :

- Windows : 711 tests, PASS, deux tests propres à Linux ignorés ; compilation
  et contrôle du diff PASS. Parcours graphique 1024 × 600 : 53 étapes, zéro erreur.
- Pi armv7l / Python 3.13, affichage réel : 711 tests PASS en 115,00 s.
  Un premier passage avait cinq échecs de visibilité/focus ; ils sont passés
  séparément, puis la suite entière est passée sans changement du code.
- Pi plein écran : 53 étapes, zéro erreur, 34,92 s ; captures visuelles vérifiées.
- Proxmark historique réel, carte absente : 46 sélections, zéro tentative
  d’authentification et zéro écriture ; état « retirée » après 31,62 s, ressources
  libérées. Les compteurs restent à zéro pendant ouverture/analyse/export hors
  ligne d’un dump de test complet. Bibliothèque de test temporaire uniquement.
- Service utilisateur actif, zéro redémarrage inattendu ; accueil visible en
  1024 × 600 et observateur IR actif vérifiés dans la vraie interface.

Le retrait physique en cours de dictionnaire et la remise d’une carte sont
validés par les fakes, pas par une manipulation physique distante. La dernière
vérification manuelle consiste à retirer puis replacer la carte pendant une
lecture, puis à présenter une autre carte : seules les données de la cible
d’origine doivent continuer à être complétées.
