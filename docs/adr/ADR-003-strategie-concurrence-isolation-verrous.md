# ADR-003 : Stratégie de concurrence, isolation SQL, verrouillage déterministe et retries

- **Statut** : Proposé (Validation Lot 0 requise)
- **Date** : 2026-12-15

## Contexte
Sous concurrence (transferts simultanés depuis un même compte, transferts croisés `A -> B` et `B -> A`), une gestion naïve provoque des conditions de course (double dépense, solde négatif) ou des deadlocks PostgreSQL.

## Décision
1. **Niveau d'isolation** : Utiliser **`READ COMMITTED`** combiné à un verrouillage pessimiste explicite **`SELECT ... FOR UPDATE`** sur les lignes `accounts` concernées.
2. **Ordre de verrouillage déterministe** : Pour toute opération impliquant plusieurs comptes (ex. transfert `A -> B`), trier systématiquement les identifiants de comptes par ordre lexicographique/croissant (`ORDER BY id ASC`) avant d'exécuter `SELECT ... FROM accounts WHERE id IN (:id1, :id2) ORDER BY id ASC FOR UPDATE`. Cela élimine les deadlocks cycliques entre `A -> B` et `B -> A`.
3. **Vérification des fonds après verrouillage** : La vérification `source.balance >= amount`, la vérification du statut (`ACTIVE`) et de la devise se font **uniquement après** l'acquisition des verrous `FOR UPDATE`.
4. **Retries bornés sur erreurs transitoires SQL** :
   - Intercepter les erreurs PostgreSQL transitoires `40P01` (`deadlock_detected`) et `40001` (`serialization_failure`).
   - Appliquer un retry borné (ex. `max_attempts = 3`) avec **backoff exponentiel + jitter** (ex. base 25 ms, max 250 ms) après `ROLLBACK` complet.
   - Journaliser et incrémenter une métrique dédiée (`bankops_db_retries_total{reason=...}`).
5. **Timeout de verrouillage** : Configurer `lock_timeout` (ex. `3s`) et `statement_timeout` (ex. `5s`) sur les sessions transactionnelles pour éviter l'empilement infini de requêtes en cas de contention extrême.

## Alternatives considérées
- **Isolation `SERIALIZABLE` sans `FOR UPDATE`** : Valide théoriquement, mais génère davantage de `serialization_failure` (40001) sous forte contention sur les mêmes comptes chauds, augmentant la latence P95 et le taux de retry.
- **Verrouillage optimiste (`version = version + 1`)** : Adapté aux faibles contentions, mais sous rafale concurrente sur un même compte (FIN-005), provoque de nombreux rollbacks et retries.

## Conséquences
- **Positives** : Comportement déterministe, absence de solde négatif garantie par verrou + contrainte `CHECK`, deadlocks quasi éliminés par le tri des IDs, retries testables via FIN-008.
- **Négatives / Compromis** : Sérialisation des écritures sur un même compte chaud (acceptable pour un compte bancaire individuel ; à surveiller sur les comptes techniques de clearing si très sollicités).
