# Saisie, retour sonore et réactivité

Le défaut reproduit dans la vraie session `osyn-ui.service` se situe sur le
titre Code et la marge des numéros : ces widgets n’envoyaient pas le focus au
Text. Le focus restait sur le bouton Python et les touches n’écrivaient rien.
Le clic dans le Text ou sur son indication vide fonctionnait déjà. Le titre,
le fond, la marge et l’indication délèguent désormais directement le focus au
Text, sans `focus_force()` ni délai de rattrapage. Ctrl+A est explicite et
portable ; les bindings natifs de copie/coupe/collage/annulation sont conservés.

`KEYBOARD_TOUCH` centralise 1 600 Hz / 12 ms, plus bref et plus grave que
NORMAL_TOUCH (4 000 Hz / 25 ms) et TOOLS_TOUCH (2 000 Hz / 35 ms). Le Pico
Controller 1.6.0 accepte 1 400–5 000 Hz, toujours sur 10–100 ms. La sortie
revient à zéro et le PWM est détruit dans le nettoyage existant.

Le son observe les événements avant les bindings d’édition et ne retourne
jamais `break`. Les événements Tk logiciels (temps nul / send_event), les
modificateurs seuls et les insertions programmatiques restent silencieux.
Les touches virtuelles utilisent le même profil via les activations tactiles.
Le switch Touch sound s’applique aux trois profils. Une seule requête sonore
peut être en vol, sans file d’attente et avec au moins 100 ms entre demandes ;
un Pico occupé ou absent ne retarde jamais les caractères.

Envoyer une capture IR est maintenant l’autorisation explicite du replay :
aucun second dialogue n’est ouvert. Identité/empreinte de la capture,
validation du protocole/matériel, délais, nettoyage TX et suppression RX sont
conservés. Ouvrir une capture ne transmet rien. Les confirmations radio et
RFID/LF/iButton d’écriture/restauration sont inchangées.

## Actualisation

Les notifications `state.changed` empruntent les abonnements bornés existants,
sans UID, touches, trames, log ou entrée d’historique. Les transitions de jobs,
Pico, USB et observateurs déclenchent une projection locale ; la boucle Tk
consomme ces notifications toutes les 80 ms. Une vérification des révisions
en mémoire toutes les 250 ms évite les états périmés sans reconstruire un
snapshot inchangé. La projection rapide ne lit ni SQLite, ni port série,
ni réseau, ni inventaire matériel.

Les caches lents ont chacun une échéance et au plus une requête en cours :

| Source | Cadence minimale après fin de lecture |
| --- | --- |
| Réseau (état, sans discovery) | 30 s ; invalidation à la fin d’une action réseau |
| Système / santé Pi | 15 s |
| Modules déclarés | 60 s |
| Santé runtime / stockage | 10 s |
| Batterie | 30 s |
| Configuration effective | 300 s |

Le réseau a son worker ; il ne bloque pas les métadonnées système ou les
résultats de capture. Une invalidation en cours de lecture se regroupe en une
seule relecture. Les erreurs de provider disposent d’un backoff borné.

La politique Pico est indépendante de l’écran : examen local chaque seconde,
health check à 30 s et backoff existant 2–60 s. Le transport de l’observateur IR
reste à environ une lecture de file par seconde. RFID reste exclusivement
sur Scan ; le CC1101 en échec n’est pas accéléré. Les répétitions IR s’affichent
immédiatement en cache, alors que leur persistance reste groupée à 30 s.

Les mises à jour de progression modifient seulement le texte de la fenêtre de
capture quand ses actions n’ont pas changé. Les scènes non concernées ne sont
pas reconstruites. Fermeture et annulation conservent leurs chemins bornés ;
les abonnements, bindings, timers et workers propres au cache sont fermés.

## Validation

Référence mesurée sur le Pi avant changement, même lancement appliance et
fenêtre de 180 s après 30 s de chauffe : CPU 6,80 % d’un cœur ; RSS
38 281 216 → 39 227 392 octets ; température 44,5 → 42,9 °C ; throttled=0x0 ;
logs +2 040 octets. Comptes : IR observe 169, ping Pico 5, radio observe 3,
ouvertures série 177, nmcli 98, bluetoothctl 29, rfkill 15, vcgencmd 28.
Les compteurs de diagnostic ne conservent aucun argument ou contenu reçu.

Windows : 686 tests passent (deux ignorés pour la plateforme). Les nouveaux
tests couvrent focus, frappe/édition/raccourcis, silence des insertions internes,
profil sonore sans backlog, notifications sans persistance, isolation d’un
réseau lent, cadences, coalescence et répétitions visibles avant écriture.
La validation et les mesures finales sur Pi sont consignées après déploiement.
