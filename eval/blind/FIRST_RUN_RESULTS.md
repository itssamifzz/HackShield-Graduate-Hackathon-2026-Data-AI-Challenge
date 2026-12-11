# Résultats - 4 cas synthétiques officiels

Généré par `python -m vericlaim run data/synthetic-dataset --out results` (hors ligne, sans clé API).

| Cas | Décision attendue / obtenue | Route attendue / obtenue | fraud_risk attendu / obtenu | Citations requises / obtenues | Ligne | Statut |
|---|---|---|---|---|---|---|
| BLD-01 | covered / covered | automatic / automatic | low / low | C-01, C-05 / C-01, C-05 | 7 | PASS |
| BLD-02 | not_covered / not_covered | automatic / automatic | low / low | C-01 / C-01 | 1 | PASS |
| BLD-03 | not_covered / not_covered | automatic / automatic | low / low | C-02 / C-02 | 2a | PASS |
| BLD-04 | undetermined / undetermined | human_review / human_review | unknown / unknown | C-03 / C-03 | 4 | PASS |
| BLD-05 | undetermined / undetermined | fraud_review / fraud_review | high / high | C-01, C-04 / C-01, C-04 | 3 | PASS |
| BLD-06 | undetermined / undetermined | fraud_review / fraud_review | high / high | C-01, C-04 / C-01, C-04 | 3 | PASS |
| BLD-07 | undetermined / undetermined | fraud_review / fraud_review | high / high | C-01, C-04 / C-01, C-04 | 3 | PASS |
| BLD-08 | undetermined / undetermined | human_review / human_review | unknown / unknown |  /  | 2c | PASS |
| BLD-09 | covered / covered | automatic / automatic | low / low | C-01, C-05 / C-01, C-05 | 7 | PASS |
| BLD-10 | not_covered / not_covered | automatic / automatic | low / low |  /  | 2b | PASS |
| BLD-11 | covered / undetermined | automatic / human_review | low / unknown | C-01, C-05 / C-03 | 4 | FAIL |

**10/11 PASS.** Détail : `results/CLM-SYN-00X.decision.json`, `.evidence-store.json`, `results/traces/`.
