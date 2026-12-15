# ADR-001 : Monolithe modulaire FastAPI pour le cœur bancaire

- **Statut** : Proposé (Validation Lot 0 requise)
- **Date** : 2026-12-15

## Contexte
BankOps AI doit démontrer une architecture bancaire robuste (ledger en partie double, idempotence, concurrence, QA avancé, ODD, SRE) tout en restant démontrable, testable localement et exploitable pour une formation YouTube.

## Décision
1. Construire le cœur applicatif sous forme de **monolithe modulaire** en **Python 3.13 + FastAPI + Pydantic v2 + SQLAlchemy 2 + Alembic**, géré avec **`uv`**.
2. Structurer le code par domaines métier étanches dans `app/` : `identity`, `customers`, `accounts`, `transfers`, `ledger`, `fraud`, `notifications`, `read_models`, `audit`, `observability`.
3. Imposer des frontières nettes entre modules (appels via interfaces/services de domaine, jamais de manipulation directe des tables `ledger` depuis `notifications` ou `read_models`).
4. Utiliser **SQLAlchemy 2 (sync avec `psycopg` v3 ou async `asyncpg` — choix proposé : SQLAlchemy 2 sync + `psycopg` v3 sur pool dédié pour le cœur transactionnel SQL simple et prévisible, ou async `psycopg` ; à confirmer à la validation)**. *Recommandation initiale* : `psycopg` v3 (async ou sync) ; pour la simplicité de debugging des transactions, verrous et tests de concurrence multi-threads/async, **SQLAlchemy 2 + `psycopg` v3 en mode asynchrone (`AsyncSession`)** avec FastAPI `async def` évite le blocage de l'event loop tout en supportant nativement les tests de concurrence `asyncio.gather` et `HTTPX AsyncClient`.

## Alternatives considérées
- **Microservices dès le MVP** : Rejeté. Introduit des transactions distribuées (Saga/2PC), une latence réseau inter-services et une complexité opérationnelle qui masquent l'apprentissage fondamental du ledger ACID.
- **Django / Go / Java** : Rejeté par rapport au cahier des charges qui oriente explicitement vers Python + FastAPI (écosystème homogène avec le futur agent AIOps et Hypothesis/Pytest).

## Conséquences
- **Positives** : Transactions ACID locales simples et prouvables ; déploiement unique au MVP ; refactoring facilité ; extraction future d'un module (ex. `fraud` ou `notifications`) rendue possible par le découpage.
- **Négatives / Compromis** : Scaling indépendant par module non disponible au MVP ; discipline d'architecture requise pour éviter le couplage entre modules (à vérifier en revue et par tests d'imports).
