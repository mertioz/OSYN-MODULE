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
