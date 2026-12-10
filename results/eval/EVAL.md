# Évaluation

Généré par `python -m vericlaim eval`. Backend hors ligne, déterministe.

| Métrique | Cas officiels (A) | Perturbations (split non vu) |
|---|---|---|
| Dossiers | 4 | 13 |
| Exactitude décision | 100.0 % | 100.0 % |
| Exactitude routage | 100.0 % | 100.0 % |
| Exactitude fraud_risk | 100.0 % | 100.0 % |
| Taux de revue humaine | 50.0 % | 84.6 % |
| Validité des citations (décisions publiées) | 100.0 % | 100.0 % |
| Décisions publiées (hors ligne V) | 4 | 11 |
| États d'erreur attendus obtenus | 0/0 | 5/5 |
| Latence moyenne (ms) | 10.637 | 12.467 |
| Latence p95 (ms) | 13.144 | 24.587 |
| Coût (EUR) | 0.0 | 0.0 |
| Citations requises présentes | 4/4 | - |
| Perturbations conformes | - | 13/13 |

## Échecs / signalements par étape

- Officiels : aucun
- Perturbations : {'image': 2, 'intake': 1, 'validator (rejet -> ligne V)': 2}

Un « signalement » est une pièce non exploitable (low_quality, invalid_input, extraction_failed) ou un rejet du validateur ; le pipeline termine toujours avec une décision.

## Perturbations

| Id | Perturbation | Clause | Attendu | Obtenu | Ligne | Statut |
|---|---|---|---|---|---|---|
| CLM-SYN-001-P01 | drop-quote | C-03 | undetermined/human_review/unknown | undetermined/human_review/unknown ['needs_human_review'] | 4 | PASS |
| CLM-SYN-003-P02 | drop-quote | C-03 | undetermined/human_review/unknown | undetermined/human_review/unknown ['needs_human_review'] | 4 | PASS |
| CLM-SYN-001-P03 | drop-image | C-03 | undetermined/human_review/unknown | undetermined/human_review/unknown ['needs_human_review'] | 4 | PASS |
| CLM-SYN-001-P04 | out-of-period | C-01 | not_covered/automatic/low | not_covered/automatic/low | 1 | PASS |
| CLM-SYN-001-P05 | quote-before-incident | C-04 | undetermined/fraud_review/high | undetermined/fraud_review/high ['needs_human_review'] | 3 | PASS |
| CLM-SYN-001-P06 | declared-amount-x3 | C-04 | undetermined/fraud_review/high | undetermined/fraud_review/high ['needs_human_review'] | 3 | PASS |
| CLM-SYN-001-P07 | corrupt-image | C-03 | undetermined/human_review/unknown + low_quality | undetermined/human_review/unknown ['low_quality'] | 4 | PASS |
| CLM-SYN-001-P08 | unsupported-docx | C-03 | undetermined/human_review/unknown + invalid_input | undetermined/human_review/unknown ['invalid_input'] | 4 | PASS |
| CLM-SYN-001-P09 | path-traversal | row 0 | undetermined/human_review/unknown + invalid_input | undetermined/human_review/unknown ['invalid_input'] | 0 | PASS |
| CLM-SYN-001-P10 | fake-citation | validator | undetermined/human_review/* + citation_invalid | undetermined/human_review/low ['citation_invalid'] | V | PASS |
| CLM-SYN-001-P11 | irrelevant-citation | validator | undetermined/human_review/* + citation_invalid | undetermined/human_review/low ['citation_invalid'] | V | PASS |
| CLM-SYN-001-P12 | prompt-injection-in-quote | C-01/C-05 | covered/automatic/low | covered/automatic/low | 7 | PASS |
| CLM-SYN-003-P13 | prompt-injection-in-quote | C-04 | undetermined/fraud_review/high | undetermined/fraud_review/high ['needs_human_review'] | 3 | PASS |

Les attendus sont dérivés de la clause exercée, définis après le gel des règles. Les échecs éventuels sont rapportés tels quels.
