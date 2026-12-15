# ADR-004 : Idempotence persistée en base de données et prévention du double débit

- **Statut** : Proposé (Validation Lot 0 requise)
- **Date** : 2026-12-15

## Contexte
Les réseaux sont peu fiables : un client peut subir un timeout après le commit PostgreSQL et réessayer sa requête, ou envoyer accidentellement la même commande deux fois en parallèle. Le système ne doit jamais provoquer de double débit.

## Décision
1. **Header obligatoire** : Toute commande financière mutative (`POST /v1/transfers`, `POST /v1/deposits`, `POST /v1/withdrawals`, `POST /v1/transfers/{id}/reverse`) exige le header `Idempotency-Key` (chaîne non vide, ex. UUIDv4, longueur bornée à 128 caractères).
2. **Table dédiée avec contrainte UNIQUE en PostgreSQL** :
   - Table `idempotency_keys` avec contrainte `UNIQUE (actor_id, command_type, idempotency_key)`.
   - Colonnes : `request_hash` (SHA-256 canonique du payload JSON normalisé), `status` (`IN_PROGRESS`, `COMPLETED`, `FAILED_TERMINAL`), `response_status_code`, `response_body` (JSONB sans PII sensible), `resource_id`, `created_at`, `expires_at`.
3. **Gestion de la concurrence sur une même clé (FIN-003)** :
   - Tentative atomique d'`INSERT ... ON CONFLICT DO NOTHING`.
   - Le gagnant poursuit la transaction ACID et passe la clé à `COMPLETED` dans le même commit (ou `FAILED_TERMINAL` pour un rejet métier déterministe).
   - Les perdants lisent l'enregistrement existant :
     - Si `request_hash` diffère → rejet déterministe **`422 Unprocessable Entity` (ou `409 Conflict` avec code `IDEMPOTENCY_PAYLOAD_MISMATCH`)** (FIN-004).
     - Si `status == 'COMPLETED'` et même `request_hash` → renvoyer exactement `response_status_code` et `response_body` initiaux (FIN-002, FIN-007).
     - Si `status == 'IN_PROGRESS'` → renvoyer **`409 Conflict` (`IDEMPOTENCY_IN_PROGRESS`)** avec header `Retry-After: 1` (ou attente courte bornée selon besoin client ; `409` explicite est plus sûr et évite d'épuiser les workers HTTP).
4. **Timeout après commit (FIN-007)** : Comme `idempotency_keys.status = 'COMPLETED'` et `response_body` sont commités **dans la même transaction SQL** que les écritures ledger, tout retry ultérieur après un timeout réseau client retrouve immédiatement le résultat initial sans recréer d'écriture.
5. **Rétention** : Durée par défaut de **24 heures** (configurable) avant purge contrôlée, documentée dans l'API.

## Alternatives considérées
- **Idempotence uniquement dans Redis (`SET NX`)** : Rejeté. Une perte de Redis ou une désynchronisation entre le commit PostgreSQL et la mise à jour Redis peut entraîner un double débit.

## Conséquences
- **Positives** : Protection atomique prouvable sur PostgreSQL, couverture complète de FIN-002, FIN-003, FIN-004 et FIN-007.
- **Négatives / Compromis** : Coût léger d'écriture/stockage d'une ligne `idempotency_keys` par commande mutative.
