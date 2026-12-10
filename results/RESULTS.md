# Résultats - 4 cas synthétiques officiels

Généré par `python -m vericlaim run data/synthetic-dataset --out results` (hors ligne, sans clé API).

| Cas | Décision attendue / obtenue | Route attendue / obtenue | fraud_risk attendu / obtenu | Citations requises / obtenues | Ligne | Statut |
|---|---|---|---|---|---|---|
| CLM-SYN-001 | covered / covered | automatic / automatic | low / low | C-01, C-05 / C-01, C-05 | 7 | PASS |
| CLM-SYN-002 | undetermined / undetermined | human_review / human_review | unknown / unknown | C-03 / C-03 | 4 | PASS |
| CLM-SYN-003 | undetermined / undetermined | fraud_review / fraud_review | high / high | C-01, C-04 / C-01, C-04 | 3 | PASS |
| CLM-SYN-004 | not_covered / not_covered | automatic / automatic | low / low | C-02 / C-02 | 2a | PASS |

**4/4 PASS.** Détail : `results/CLM-SYN-00X.decision.json`, `.evidence-store.json`, `results/traces/`.
