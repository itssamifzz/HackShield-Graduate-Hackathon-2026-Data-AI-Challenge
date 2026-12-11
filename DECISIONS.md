# Décisions et hypothèses - VeriClaim (équipe FreeFlow)

Tous les seuils sont dans `vericlaim/config.py`. Chaque hypothèse ci-dessous peut être changée à un seul endroit.

## Hypothèses

**A1 - Le devis `.txt` tient lieu de PDF.** Le kit fournit `repair-estimate.txt` comme PDF de démonstration :
il est lu par expressions régulières sur ses lignes étiquetées (`Montant total TTC`, `Date du devis`, `Zone`,
`Reference`) et ses preuves ont `source_type="pdf"`. Un vrai `.pdf` n'est pas lu hors ligne
(`extraction_failed`). Le texte intégral de la pièce est conservé dans `ev-pdf-<pièce>-text` comme donnée.
Seul un total explicitement étiqueté TTC (« TTC », « toutes taxes comprises », « incl. VAT ») devient le
montant du devis ; une ligne HT, un sous-total, une TVA ou un total non qualifié n'est jamais payé. Les
montants sont lus exactement en centimes (« 1850 EUR », « 1 850,55 € », « EUR 1,850.55 ») ; un format
ambigu, un total négatif ou plusieurs totaux TTC différents dans la pièce donnent `extraction_failed` et
aucun montant. Une date de devis présente mais illisible ou contradictoire est aussi `extraction_failed`.

**A2 - Les images synthétiques sont lues par un adaptateur SVG, pas par un modèle.** L'adaptateur lit
les formes rouges de surimpression, les légendes visibles et `<title>/<desc>`. Une surimpression rouge
donne `damage_present=true`, gravité `moderate` (valeur par défaut de l'adaptateur), confiance 0,9 ; une
légende « aucun dommage » donne `damage_present=false`, gravité `none`, confiance 0,86. Les photos réelles
(.png/.jpg) ne sont pas lues : `low_quality`, « no vision backend configured ».

**A3 - Seuils.** Écart de montants matériel si déclaré/devis sort de [0,67 ; 1,5] ; anomalies secondaires
si le sinistre survient moins de 30 jours après le début du contrat ou est déclaré plus de 30 jours après ;
écart de gravité d'au moins 2 niveaux ; plancher de confiance 0,7 (0,7 passe). Ces valeurs sont des choix
de conception, non calibrés sur des données réelles.

**A4 - Lecture du contrat.** C-02 n'exclut que la panne mécanique sans collision (`incident.type =
mechanical_failure`). Une garantie nécessaire absente du contrat (ligne 2b) mène à `not_covered` sans
citer de clause, car aucune clause ne le dit : seules la garantie et le type déclaré sont cités. Un type
de sinistre qu'aucune clause ne couvre (vol, bris de glace…) part en revue humaine (ligne 2c).

**A5 - Police intégrée sans dates.** Une police intégrée au dossier sans `effective_from/effective_to`
(format `sample-claim`) est considérée active pour le dossier, avec une confiance de 0,95, comme dans
`expected-evidence-store.json`. Cette hypothèse ne vaut **que** pour la police intégrée : une police de
`policies.json` à laquelle il manque une borne n'est pas supposée active (période inconnue : ligne 4, C-01,
revue humaine). Le refus pour sinistre hors période (ligne 1) n'est prononcé que sur une borne connue et
dépassée.

**A6 - Franchise non indiquée.** Une franchise absente du contrat ou à `null` n'est jamais lue
comme 0 : C-05 exige la franchise indiquée, le dossier part en revue humaine (ligne 4, C-05). Une franchise
explicitement égale à 0 est appliquée. Pour garder cette absence, `PolicyRecord.deductible_cents` est
passé de `int` (obligatoire) à `int | None` (défaut `None`) dans `vericlaim/schemas.py` (seule
modification du contrat figé ; avant, l'intake remplaçait une franchise absente par 0).

**A7 - Dates.** Les dates de devis sont lues au format ISO, jour/mois/année (`18/11/2026`, `18.11.2026`)
ou avec le mois en lettres (« 18 novembre 2026 », « 18 nov. 2026 », « November 18, 2026 »). Une date
impossible en jour/mois (`11/25/2026`) est refusée, jamais inversée.

**A8 - Type déclaré et récit.** Une description qui affirme une collision alors que le type est
`mechanical_failure`, ou qui la nie alors que le type est `collision`, part en revue humaine (ligne 2c),
avant l'exclusion 2a : une panne déclarée ne suffit pas à prouver l'absence de collision. La lecture se fait
par mots-clés (collision, choc, accident, heurt…) avec une négation dans les 3 mots qui précèdent ; une
mention niée ou ambiguë n'est jamais convertie en collision. Un type absent n'est pas deviné (ligne 0).

## Autres choix

- **L'indice de risque n'est pas une probabilité et ne route jamais.** Noisy-OR `1 - Π(1 - w)` avec
  w = 0,6 (matériel) et 0,25 (secondaire), un seul signal par paire de preuves. `checks_run` et
  `checks_possible` sont enregistrés. Quand le risque de la ligne est `unknown`, le score publié est 0
  avec le signal `insufficient_evidence`.
- **L'absence n'est pas une contradiction.** Un devis manquant ou une photo « sans dommage » ne nourrit
  jamais la ligne 3 (cas 002 : revue humaine, pas revue fraude).
- **Zones compatibles** : `left ⊇ left-front, left-rear`, `right ⊇ right-*`, `side ⊇ left*, right*`, et
  aussi `front ⊇ left-front, right-front`, `rear ⊇ left-rear, right-rear`. Ces deux dernières inclusions
  sont un ajout au cahier des charges (un dommage d'aile avant gauche est aussi « à l'avant »).
- **Montant déclaré négatif** = dossier invalide (ligne 0, `invalid_input`).
- **Description vide ou absente** : preuve d'absence `ev-dossier-missing-description`, ligne 4 (C-03).
- **Devis concurrents** : si les devis du dossier donnent des totaux différents, aucun n'est choisi (l'ordre
  des pièces ne décide jamais du paiement) : ligne 4 (C-03, C-05), tous les montants cités.
- **Le validateur** recalcule chaque assertion depuis l'EvidenceStore (période connue et couvrante, type
  couvert, description non vide, au moins une image positive et toutes les images citées positives,
  franchise indiquée, montant = total TTC - franchise), contrôle les clauses permises pour chaque type
  d'assertion, puis régénère l'énoncé et l'explication (`vericlaim/wording.py`) et exige l'égalité exacte.
  Une explication qui présente la franchise comme montant payé, ou une image positive retirée des
  citations, renvoie la décision en ligne V. Il refuse aussi un `covered` si l'EvidenceStore contient une
  preuve `ev-dossier-*` (pièce absente ou inexploitable, erreur d'intake).
- **Identifiants et sorties** : `claim_id` obligatoire, conforme à `SAFE_CLAIM_ID` (`vericlaim/config.py`)
  et non réservé sous Windows (CON, NUL, COM1…), sinon ligne 0. Deux dossiers de même identifiant partent
  tous deux en ligne 0 (le second est renommé `-DUP2`) ; deux polices de même identifiant rendent la police
  ambiguë (ligne 0). L'écriture des résultats vérifie, avant le premier fichier, que chaque sortie reste
  dans `--out`.
- **Isolation par dossier** : un enregistrement malformé (pas un objet, champ du mauvais type) ou une erreur
  inattendue dans un dossier donne une ligne 0 pour ce seul dossier ; les autres sont traités.
- **Format `sample-claim`** : le dossier de démonstration n'a pas de `incident.type`. Nous ne le devinons
  pas à partir de la description : il part en ligne 0 (revue humaine). C'est voulu, mais visible. Le README
  le lance dans un dossier de sortie séparé (`--out results/sample-claim`) pour ne pas écraser
  `results/example-decision.json` ; la démonstration du paiement normal est CLM-SYN-001.

## Corrections finales (11 décembre, après la vérification de 4892ce6)

- **Total final du devis** : la mention TTC / incl. VAT ne suffit plus. Seule une ligne TTC désignée comme
  total ou montant (« Montant total TTC », « Total TTC », « Total amount incl. VAT ») est payable. Acompte,
  avance, solde, reste à payer, sous-total, total de pièces ou de main-d'œuvre (FR/EN) sont des montants
  intermédiaires, jamais payés : seuls, ils donnent `extraction_failed` et la ligne 4 ; à côté d'un seul
  total final, ils sont ignorés ; deux totaux finals différents donnent la revue humaine. Limite : un total
  final dont le libellé cite les pièces ou la main-d'œuvre part aussi en revue humaine (choix prudent).
- **Négation après la mention** : une collision est aussi niée par un prédicat placé après elle dans la même
  proposition (« exclue », « écartée », « démentie », « n'a pas eu lieu », « ne s'est pas produite »,
  « ruled out », « never happened »…). Toute autre négation dans les 4 mots qui suivent, ou un récit qui
  affirme et nie à la fois, rend le récit `ambiguous` : ligne 2c (revue humaine) pour une collision comme
  pour une panne mécanique. Règle de mots-clés, pas un classifieur ; aucun type n'est inféré.
- **Garanties non indiquées** : clé `coverage` absente, `null` ou texte vide (format externe ou police
  intégrée) = information manquante, pas absence de garantie : erreur d'intake, ligne 0 (revue humaine).
  Une liste explicite vide, ou sans la garantie nécessaire, reste un refus 2b.

## Réserve sur le cas 004 (exclusion et anomalies)

CLM-SYN-004 (panne mécanique) est `not_covered / automatic / low` parce que la ligne 2a (exclusion C-02)
passe avant la ligne 3. Ses anomalies sont pourtant **journalisées** : devis de 1 850 EUR daté du
2026-11-18, antérieur au sinistre du 2026-11-28, pour 3 100 EUR déclarés, et zone du devis sans rapport
avec une panne moteur (`consistency.status = inconsistent`, indice de risque 0,936).

Nous n'avons **pas** codé la règle « exclu donc pas de fraude » : le risque `low` vient de la ligne de
précédence, pas d'une conclusion sur le dossier. **En production**, un refus automatique accompagné de
contradictions matérielles devrait au minimum être visible d'un gestionnaire (par exemple une file de
contrôle a posteriori), car une pièce sans rapport jointe à une déclaration peut signaler une tentative
de fraude même quand la garantie ne s'applique pas. Le jeu officiel attend `automatic/low` : nous le
respectons et documentons la réserve.

## Pièce illisible en plus d'un dossier complet (corrigé après l'audit)

Jusqu'au commit 2015bf4, une pièce illisible **ajoutée** à un dossier par ailleurs complet ne bloquait pas
la ligne 7. Désormais toute pièce jointe inexploitable (image manquante ou corrompue, format non pris en
charge, devis illisible) empêche le paiement automatique : ligne 4 (C-03), la preuve
`ev-dossier-attachment-issues` est citée et l'état d'erreur reste publié dans `error_states`. Une pièce
manquante n'est jamais une contradiction : elle ne mène pas en `fraud_review`.

## Évaluation

- **B, perturbations développeur** : 13 variantes des 4 cas officiels, définies **après** le gel des
  règles, chacune avec un attendu tiré de la clause qu'elle exerce (`vericlaim/perturb.py`). Écrites par
  l'équipe du code : ce n'est pas une évaluation indépendante.
- **Sondes de l'audit** : les 18 entrées et attendus de l'audit indépendant (ChatGPT Work, commit 2015bf4)
  sont rejoués par `eval` (`AUDIT_PROBES`). Ce sont des tests de régression des défauts corrigés.
- **Jeu C** (`eval/blind/`) : écrit par Claude dans une conversation séparée (Youssef étant indisponible),
  copié octet pour octet depuis l'archive fournie (empreintes : `eval/blind-manifest.tsv`). Son premier
  passage, au commit 2015bf4, est le seul résultat aveugle : **10/11**, figé dans `eval/baseline/`. Les
  corrections ont suivi la divulgation de ce résultat : le repassage (11/11) est une régression
  post-divulgation, pas une mesure aveugle.
- `validator_acceptance_rate` remplace `citation_validity` (gardé comme alias dans `metrics.json`) : c'est
  un second passage du même validateur sur les décisions publiées, pas une vérification sémantique
  indépendante. Les métriques portent sur des labels synthétiques.
