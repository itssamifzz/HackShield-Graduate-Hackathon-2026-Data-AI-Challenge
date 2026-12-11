# Jeu C - premier passage (aveugle), code du commit 2015bf4

Sortie brute de `python -m vericlaim run eval/blind` exécuté avec le code de 2015bf4 (reproduite par `eval/reproduce_first_run.py`). Préservée telle quelle : un repassage ultérieur est un résultat de régression post-divulgation, jamais une mesure aveugle.

```text
BLD-01: covered / automatic / fraud_risk=low (ligne 7) citations=['C-01', 'C-05', 'ev-form-incident-date', 'ev-image-left-damage', 'ev-pdf-devis-b01-amount', 'ev-policy-deductible', 'ev-policy-period']
BLD-02: not_covered / automatic / fraud_risk=low (ligne 1) citations=['C-01', 'ev-form-incident-date', 'ev-policy-period']
BLD-03: not_covered / automatic / fraud_risk=low (ligne 2a) citations=['C-02', 'ev-form-incident-type']
BLD-04: undetermined / human_review / fraud_risk=unknown (ligne 4) citations=['C-03', 'ev-dossier-missing-repair-estimate']
BLD-05: undetermined / fraud_review / fraud_risk=high (ligne 3) citations=['C-01', 'C-04', 'ev-form-incident-date', 'ev-pdf-devis-b05-date']
BLD-06: undetermined / fraud_review / fraud_risk=high (ligne 3) citations=['C-01', 'C-04', 'ev-form-declared-amount', 'ev-pdf-devis-b06-amount']
BLD-07: undetermined / fraud_review / fraud_risk=high (ligne 3) citations=['C-01', 'C-04', 'ev-form-description', 'ev-pdf-devis-b07-zone']
BLD-08: undetermined / human_review / fraud_risk=unknown (ligne 2c) citations=['ev-form-incident-type']
BLD-09: covered / automatic / fraud_risk=low (ligne 7) citations=['C-01', 'C-05', 'ev-form-incident-date', 'ev-image-left-damage', 'ev-pdf-devis-b09-amount', 'ev-policy-deductible', 'ev-policy-period']
BLD-10: not_covered / automatic / fraud_risk=low (ligne 2b) citations=['ev-form-incident-type', 'ev-policy-coverage']
BLD-11: undetermined / human_review / fraud_risk=unknown (ligne 4) citations=['C-03', 'ev-dossier-missing-repair-estimate']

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
```
