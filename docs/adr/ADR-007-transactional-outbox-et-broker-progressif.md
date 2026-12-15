# ADR-007 : Transactional Outbox PostgreSQL et broker progressif

- **Statut** : Proposé (Validation Lot 0 requise)
- **Date** : 2026-12-15

## Contexte
Après le commit d'un transfert, des traitements secondaires doivent s'exécuter (notifications simulées, mise à jour de projections CQRS, export analytics). Publier directement vers un broker externe pendant une transaction SQL crée le problème de la double écriture (*dual-write*) : le transfert peut être commité sans que le message soit publié, ou l'inverse.

## Décision
1. **Transactional Outbox obligatoire (dès le Lot 1/4)** :
   - Les événements métier (`transfer.posted`, `transfer.reversed`, `deposit.posted`, `withdrawal.posted`) sont insérés dans la table PostgreSQL `outbox_events` **dans la même transaction SQL ACID** que les écritures ledger.
   - Le `outbox_publisher` lit les événements `PENDING` via `SELECT ... FOR UPDATE SKIP LOCKED` et les publie de manière fiable.
2. **Stratégie Broker progressive** :
   - **Lot 4a (base)** : Table `outbox_events` + worker PostgreSQL (`outbox_publisher`, `notification_consumer`, `projection_consumer`) avec table `processed_events` pour l'idempotence consommateur et table/file `dead_letter_events`.
   - **Lot 4b (si validé pour la démo messaging)** : Ajout de **RabbitMQ** comme broker de files de tâches et routage (exchanges par domaine, routing key par `account_id`, retries bornés avec backoff + jitter, DLQ native).
   - **Kafka** : **Non retenu au MVP**. Ne sera introduit que si un besoin explicite de streaming à fort débit ou de replay multi-consommateurs est démontré et validé par un ADR ultérieur.
3. **Sémantique de livraison** :
   - Livraison **at-least-once** assumée (jamais de promesse « exactly-once end-to-end magique »).
   - Tous les consommateurs sont **idempotents** (déduplication par `event_id` + `consumer_name` en contrainte unique DB).
   - **Aucun consommateur asynchrone** ne peut déclencher un second effet financier sur le ledger.

## Alternatives considérées
- **Kafka dès le départ** : Rejeté au MVP (empreinte RAM/CPU trop élevée pour une EC2 unique + complexité opérationnelle injustifiée pour des files de notifications).
- **Publication directe depuis FastAPI (`BackgroundTasks`)** : Rejeté (perte garantie des événements en cas de crash du pod après commit).

## Conséquences
- **Positives** : Zéro perte d'événement après commit (FIN-015), résilience aux doublons (FIN-013), pédagogie claire sur Outbox + RabbitMQ + DLQ (épisode YouTube 06).
- **Négatives / Compromis** : Latence asynchrone légère entre le commit et le traitement secondaire (mesurée via `bankops_outbox_oldest_pending_age_seconds`).
