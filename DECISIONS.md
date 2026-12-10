# Décisions et hypothèses - VeriClaim (équipe FreeFlow)

Tous les seuils sont dans `vericlaim/config.py`. Chaque hypothèse ci-dessous peut être changée à un seul endroit.

## Hypothèses

**A1 - Le devis `.txt` tient lieu de PDF.** Le kit fournit `repair-estimate.txt` comme PDF de démonstration :
il est lu par expressions régulières sur ses lignes étiquetées (`Montant total TTC`, `Date du devis`, `Zone`,
`Reference`) et ses preuves ont `source_type="pdf"`. Un vrai `.pdf` n'est pas lu hors ligne
(`extraction_failed`). Le texte intégral de la pièce est conservé dans `ev-pdf-<pièce>-text` comme donnée.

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
`expected-evidence-store.json`.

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
- **Le validateur** vérifie l'explication sur les montants (`<n> EUR`) : chacun doit être une valeur
  d'assertion validée ou un montant des preuves citées par une assertion validée. Les dates et numéros
  de clause ne sont pas contrôlés par cette règle.
- **Format `sample-claim`** : le dossier de démonstration n'a pas de `incident.type`. Nous ne le devinons
  pas à partir de la description : il part en ligne 0 (revue humaine). C'est voulu, mais visible.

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

## Limite connue : pièce illisible en plus d'un dossier complet

Une pièce non exploitable (image corrompue, `.docx`) **qui remplace** le devis ou l'image mène en revue
humaine (ligne 4). En revanche, une pièce illisible **ajoutée** à un dossier par ailleurs complet ne
bloque pas la ligne 7 : la décision reste `covered/automatic` et l'état d'erreur (`low_quality`,
`invalid_input`) est publié dans `error_states`. La table de précédence ne prévoit pas ce cas ; une
version prudente enverrait ce dossier en revue humaine.

## Évaluation sans jeu aveugle

Le jeu aveugle prévu (`eval/blind/`) n'existe pas (mode solo). Le split non vu est constitué de 13
perturbations des 4 cas officiels, définies **après** le gel des règles, chacune avec un attendu tiré
de la clause qu'elle exerce (`vericlaim/perturb.py`). Elles ont été écrites par la même équipe que le
code : ce n'est pas une évaluation indépendante. Les métriques portent sur des labels synthétiques.
