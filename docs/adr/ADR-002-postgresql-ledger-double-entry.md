# ADR-002 : PostgreSQL comme source de vérité et Ledger en partie double immuable

- **Statut** : Proposé (Validation Lot 0 requise)
- **Date** : 2026-12-15

## Contexte
L'exigence numéro 1 de BankOps AI est l'intégrité comptable absolue : aucun double débit, aucune perte de centime, auditabilité complète et impossibilité de modifier l'historique comptabilisé.

## Décision
1. **PostgreSQL 16+** est l'unique source de vérité comptable. Redis et les projections ne font jamais autorité sur un solde.
2. **Précision monétaire** : Tous les montants et soldes utilisent `NUMERIC(20, 4)` en PostgreSQL et `decimal.Decimal` en Python. L'usage de `float` est interdit sur tout chemin financier (contrôlé par validation Pydantic + tests unitaires + revue). Chaque devise définit explicitement son nombre de décimales autorisées (ex. `EUR`: 2, `USD`: 2, `XOF`: 0 ou 2 selon convention validée).
3. **Ledger en partie double (Double-Entry)** :
   - Chaque opération comptabilisée crée un `journal_entry` (ou `transfer`) lié à au moins deux `ledger_entries` (un `DEBIT` et un `CREDIT` de même montant et même devise).
   - Invariant strict : `SUM(DEBIT) == SUM(CREDIT)` par `transaction_id` et par `currency`.
   - Les comptes système techniques (ex. `CASH_CLEARING` pour dépôts/retraits simulés) permettent d'appliquer la partie double y compris sur les dépôts et retraits.
4. **Immuabilité** : Aucun `UPDATE` ni `DELETE` sur `ledger_entries`. Un trigger PostgreSQL (ou contrainte/permissions) bloque toute modification/suppression d'une écriture comptabilisée. Toute annulation crée une **écriture compensatrice** (`REVERSAL`) référençant `reversed_transfer_id`.
5. **Solde matérialisé réconciliable** : La colonne `accounts.balance` est mise à jour **dans la même transaction SQL ACID** que l'insertion des `ledger_entries` (avec contrainte `CHECK (balance >= 0)` sur les comptes clients standards). Un job/service de rapprochement (FIN-012) vérifie périodiquement que `accounts.balance == SUM(credit) - SUM(debit)` dérivé du ledger.

## Alternatives considérées
- **Calcul du solde uniquement par `SUM()` à chaque requête** : Plus lent à grande échelle et rend le verrouillage du solde plus complexe sous forte concurrence. La combinaison « solde matérialisé dans la même transaction ACID + réconciliation ledger » offre performance et prouvabilité.
- **Base NoSQL ou Redis pour les soldes** : Rejeté (absence de garanties ACID multi-lignes robustes et violation du cahier des charges).

## Conséquences
- **Positives** : Auditabilité complète, réconciliation mathématique prouvable, protection au niveau base de données (dernier rempart).
- **Négatives / Compromis** : Modèle de données plus riche qu'un simple `UPDATE balance`, nécessitant des comptes techniques de contrepartie pour les dépôts/retraits.
