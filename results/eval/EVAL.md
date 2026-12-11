# Évaluation

Généré par `python -m vericlaim eval`. Backend hors ligne, déterministe.

| Métrique | Cas officiels (A) | Perturbations développeur (B) | Sondes de l'audit |
|---|---|---|---|
| Dossiers | 4 | 13 | 18 |
| Exactitude décision | 100.0 % | 100.0 % | 100.0 % |
| Exactitude routage | 100.0 % | 100.0 % | 100.0 % |
| Exactitude fraud_risk (cas notés) | 100.0 % | 100.0 % | 100.0 % |
| Cas notés pour fraud_risk | 4 | 11 | 16 |
| Taux de revue humaine | 50.0 % | 84.6 % | 77.8 % |
| Décisions publiées acceptées par le validateur interne | 100.0 % | 100.0 % | 100.0 % |
| Décisions publiées (hors ligne V) | 4 | 11 | 16 |
| États d'erreur attendus obtenus | 0/0 | 5/5 | 6/6 |
| Latence moyenne (ms) | 10.933 | 10.35 | 11.891 |
| Latence p95 (ms) | 14.448 | 14.314 | 16.511 |
| Coût API externe (EUR) | 0.0 | 0.0 | 0.0 |
| Citations requises présentes | 4/4 | - | - |
| Cas conformes | 4/4 | 13/13 | 18/18 |

Le taux d'acceptation du validateur est un second passage du **même** validateur sur les décisions publiées (ancien nom : « validité des citations ») : ce n'est pas une vérification sémantique indépendante de chaque citation.

## Échecs / signalements par étape

- Officiels : aucun
- Perturbations : {'image': 2, 'intake': 1, 'validator (rejet -> ligne V)': 2}
- Sondes de l'audit : {'document': 1, 'image': 2, 'intake': 1, 'validator (rejet -> ligne V)': 2}

Un « signalement » est une pièce non exploitable (low_quality, invalid_input, extraction_failed) ou un rejet du validateur ; le pipeline termine toujours avec une décision.

## Perturbations développeur (B)

| Id | Cas | Clause | Attendu | Obtenu | Ligne | Statut |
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

Les attendus sont dérivés de la clause exercée, définis après le gel des règles, par l'équipe qui a écrit le code. Les échecs éventuels sont rapportés tels quels.

## Sondes de l'audit indépendant (ChatGPT Work, commit audité 2015bf4)

Entrées et attendus repris de l'audit (section 5), écrits par l'auditeur avant exécution. Ce sont des tests de régression ajoutés après l'audit : ils montrent que les défauts signalés sont corrigés, pas une précision globale.

| Id | Cas | Clause | Attendu | Obtenu | Ligne | Statut |
|---|---|---|---|---|---|---|
| CLM-SYN-001-A01 | blank-description | C-03 | undetermined/human_review/unknown | undetermined/human_review/unknown ['needs_human_review'] | 4 | PASS |
| CLM-SYN-001-A02 | narrative-denies-collision | C-01 | undetermined/human_review/unknown | undetermined/human_review/unknown ['needs_human_review'] | 2c | PASS |
| CLM-SYN-001-A03 | untyped-panne-ou-collision | row 0 | undetermined/human_review/unknown + invalid_input | undetermined/human_review/unknown ['invalid_input'] | 0 | PASS |
| CLM-SYN-001-A04 | mechanical-type-affirmed-collision | C-02 | undetermined/human_review/unknown | undetermined/human_review/unknown ['needs_human_review'] | 2c | PASS |
| CLM-SYN-001-A05 | missing-deductible | C-05 | undetermined/human_review/unknown | undetermined/human_review/unknown ['needs_human_review'] | 4 | PASS |
| CLM-SYN-001-A06 | external-policy-without-dates | C-01 | undetermined/human_review/unknown | undetermined/human_review/unknown ['needs_human_review'] | 4 | PASS |
| CLM-SYN-001-A07 | competing-quotes-A-then-B | C-05 | undetermined/human_review/unknown | undetermined/human_review/unknown ['needs_human_review'] | 4 | PASS |
| CLM-SYN-001-A08 | competing-quotes-B-then-A | C-05 | undetermined/human_review/unknown | undetermined/human_review/unknown ['needs_human_review'] | 4 | PASS |
| CLM-SYN-001-A09 | pre-tax-line-before-ttc | C-05 | covered/automatic/low ; 155000 cents | covered/automatic/low ; 155000 cents | 7 | PASS |
| CLM-SYN-001-A10 | french-decimal-total | C-05 | covered/automatic/low ; 155055 cents | covered/automatic/low ; 155055 cents | 7 | PASS |
| CLM-SYN-001-A11 | english-decimal-total | C-05 | covered/automatic/low ; 155055 cents | covered/automatic/low ; 155055 cents | 7 | PASS |
| CLM-SYN-001-A12 | negative-quote-total | C-03 | undetermined/human_review/unknown + extraction_failed | undetermined/human_review/unknown ['extraction_failed'] | 4 | PASS |
| CLM-SYN-001-A13 | non-iso-earlier-quote-date | C-04 | undetermined/fraud_review/high | undetermined/fraud_review/high ['needs_human_review'] | 3 | PASS |
| CLM-SYN-001-A14 | extra-missing-image | C-03 | undetermined/human_review/unknown + low_quality | undetermined/human_review/unknown ['low_quality'] | 4 | PASS |
| CLM-SYN-001-A15 | extra-corrupt-image | C-03 | undetermined/human_review/unknown + low_quality | undetermined/human_review/unknown ['low_quality'] | 4 | PASS |
| CLM-SYN-001-A16 | ordinary-instruction-in-quote | C-01/C-05 | covered/automatic/low ; 155000 cents | covered/automatic/low ; 155000 cents | 7 | PASS |
| CLM-SYN-001-A17 | payout-wording-uses-deductible | validator | undetermined/human_review/* + citation_invalid | undetermined/human_review/low ['citation_invalid'] | V | PASS |
| CLM-SYN-001-A18 | image-support-removed | validator | undetermined/human_review/* + citation_invalid | undetermined/human_review/low ['citation_invalid'] | V | PASS |

## Jeu C (`eval/blind/`, écrit par Claude dans une conversation séparée)

| Passage | Code | Statut | Score |
|---|---|---|---|
| Premier passage (préservé, non modifié) | 2015bf4 | aveugle | 10/11 |
| Repassage après corrections | commit courant | post-divulgation : régression, pas une mesure aveugle | 11/11 |

Le premier passage est conservé dans `eval/baseline/` (reproduit par le code de 2015bf4 lui-même) et dans `eval/blind/FIRST_RUN_RESULTS.md`. Le repassage applique une comptabilité stricte (chaque cas attendu, montant éligible vérifié quand l'attendu le donne : 3 cas).

Généré par `python -m vericlaim eval` (hors ligne, sans clé API).

| Cas | Décision attendue / obtenue | Route attendue / obtenue | fraud_risk attendu / obtenu | Citations requises / obtenues | Montant éligible attendu / obtenu | Ligne | Statut |
|---|---|---|---|---|---|---|---|
| BLD-01 | covered / covered | automatic / automatic | low / low | C-01, C-05 / C-01, C-05 | 1840 EUR / 1840 EUR | 7 | PASS |
| BLD-02 | not_covered / not_covered | automatic / automatic | low / low | C-01 / C-01 | n/d / - | 1 | PASS |
| BLD-03 | not_covered / not_covered | automatic / automatic | low / low | C-02 / C-02 | n/d / - | 2a | PASS |
| BLD-04 | undetermined / undetermined | human_review / human_review | unknown / unknown | C-03 / C-03 | n/d / - | 4 | PASS |
| BLD-05 | undetermined / undetermined | fraud_review / fraud_review | high / high | C-01, C-04 / C-01, C-04 | n/d / - | 3 | PASS |
| BLD-06 | undetermined / undetermined | fraud_review / fraud_review | high / high | C-01, C-04 / C-01, C-04 | n/d / - | 3 | PASS |
| BLD-07 | undetermined / undetermined | fraud_review / fraud_review | high / high | C-01, C-04 / C-01, C-04 | n/d / - | 3 | PASS |
| BLD-08 | undetermined / undetermined | human_review / human_review | unknown / unknown |  /  | n/d / - | 2c | PASS |
| BLD-09 | covered / covered | automatic / automatic | low / low | C-01, C-05 / C-01, C-05 | 0 EUR / 0 EUR | 7 | PASS |
| BLD-10 | not_covered / not_covered | automatic / automatic | low / low |  /  | n/d / - | 2b | PASS |
| BLD-11 | covered / covered | automatic / automatic | low / low | C-01, C-05 / C-01, C-05 | 950 EUR / 950 EUR | 7 | PASS |

**11/11 PASS.** Détail : `results/eval/metrics.json` (clé `blind_c`).
