"""French wording, rendered ONLY from assertion values and the evidence they cite. Pure, no I/O.

The arbiter writes every statement and explanation with these functions; the validator renders
them again from the cited evidence and requires the released text to be identical. A sentence
that is not derived from validated fields (for example a payout replaced by the deductible) is
therefore rejected (audit P0, payment wording).
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Callable

from . import config, rules
from .schemas import Assertion, Evidence
from .text import eur

CLAIM_TYPE_FR = {"collision": "Collision", "mechanical_failure": "Panne mécanique", "theft": "Vol", "glass": "Bris de glace"}
CONTRADICTION_SIGNAL = {"quote_before_incident": "S-QUOTE-BEFORE-INCIDENT", "amount_mismatch": "S-AMOUNT-MISMATCH",
                        "zone_conflict": "S-ZONE-CONFLICT"}


def _one(evs: list[Evidence], pattern: str) -> Evidence:
    hits = [e for e in evs if re.fullmatch(pattern, e.evidence_id)]
    if len(hits) != 1:
        raise ValueError(f"expected exactly one evidence matching {pattern}, got {[e.evidence_id for e in hits]}")
    return hits[0]


def period_phrase(period: Evidence) -> str:
    a = period.attributes
    if a.get("effective_from") and a.get("effective_to"):
        return f"du {a['effective_from']} au {a['effective_to']}"
    if a.get("origin") == "embedded" and not a.get("effective_from") and not a.get("effective_to"):
        return "police intégrée sans dates, hypothèse A5"
    return f"{a.get('effective_from') or '?'} - {a.get('effective_to') or '?'}"


def signal_text(signal_id: str, a: Evidence, b: Evidence) -> str:
    """Description of a consistency signal computed from its evidence pair (same order as its cites)."""
    if signal_id == "S-QUOTE-BEFORE-INCIDENT":
        return f"Devis daté du {a.attributes['date']}, antérieur au sinistre déclaré le {b.attributes['date']}."
    if signal_id == "S-AMOUNT-MISMATCH":
        return (f"Montant déclaré {eur(a.attributes['amount_cents'])} EUR contre {eur(b.attributes['amount_cents'])} EUR au devis "
                f"(écart hors [{config.AMOUNT_RATIO_MIN}, {config.AMOUNT_RATIO_MAX}]).")
    if signal_id == "S-ZONE-CONFLICT":
        return (f"Zones incompatibles : {', '.join(a.attributes['zones'])} ({a.evidence_id}) contre "
                f"{', '.join(b.attributes['zones'])} ({b.evidence_id}).")
    if signal_id == "S-SEVERITY-GAP":
        return f"Gravité décrite « {a.attributes['severity']} » contre « {b.attributes['severity']} » sur l'image."
    if signal_id == "S-EARLY-INCIDENT":
        days = (date.fromisoformat(a.attributes["date"]) - date.fromisoformat(b.attributes["effective_from"])).days
        return f"Sinistre {days} jours après le début du contrat."
    if signal_id == "S-LATE-DECLARATION":
        days = (datetime.fromisoformat(b.attributes["datetime"]).date() - date.fromisoformat(a.attributes["date"])).days
        return f"Déclaration {days} jours après le sinistre."
    raise ValueError(f"unknown signal {signal_id!r}")


def _insufficient(value: str, evs: list[Evidence]) -> str:
    if value == "description":
        return "La description de l'incident est absente ou vide, alors que C-03 l'exige."
    if value == "policy-period":
        per, inc = _one(evs, "ev-policy-period"), _one(evs, "ev-form-incident-date")
        return (f"Les dates de validité du contrat sont incomplètes ({period_phrase(per)}) : la couverture à la date du sinistre "
                f"du {inc.attributes['date']} (C-01) ne peut pas être vérifiée.")
    if value == "repair-estimate":
        return "Aucun montant de devis de réparation exploitable."
    if value == "competing-repair-estimates":
        amounts = sorted({e.attributes["amount_cents"] for e in evs if e.evidence_id.endswith("-amount")})
        return (f"Plusieurs devis donnent des totaux TTC différents ({', '.join(f'{eur(x)} EUR' for x in amounts)}) "
                "et aucune pièce ne permet d'en retenir un : le montant éligible (C-05) ne peut pas être calculé.")
    if value == "damage-image":
        negatives = [e for e in evs if e.evidence_id.startswith("ev-image-")]
        return ("Aucune image exploitable ne montre le dommage déclaré"
                + (" (les vues fournies ne montrent pas de dommage)." if negatives else "."))
    if value == "deductible":
        return "La franchise n'est pas indiquée au contrat : le montant éligible (C-05) ne peut pas être calculé."
    if value == "attachment-issues":
        issues = _one(evs, "ev-dossier-attachment-issues").attributes["issues"]
        return "Pièces non exploitables, à vérifier avant tout paiement : " + " ; ".join(
            f"{i['ref']} ({i['error_state']} : {i['detail']})" for i in issues) + "."
    raise ValueError(f"unknown absence {value!r}")


def statement(kind: str, value, evs: list[Evidence]) -> str:
    """The statement of an assertion, from its value and its cited evidence (clauses excluded)."""
    if kind == "policy_active":
        inc, per = _one(evs, "ev-form-incident-date"), _one(evs, "ev-policy-period")
        typ = _one(evs, "ev-form-incident-type").attributes["incident_type"]
        images = [e.evidence_id for e in evs if e.evidence_id.startswith("ev-image-")]
        return (f"Sinistre du {inc.attributes['date']} survenu pendant la période du contrat ({period_phrase(per)}) ; "
                f"type « {typ} » couvert par la garantie « {rules.needed_coverage(typ)} » ; dommage visible "
                f"({', '.join(images)}) et cohérent avec la description déclarée.")
    if kind == "out_of_period":
        inc, per = _one(evs, "ev-form-incident-date"), _one(evs, "ev-policy-period")
        return (f"Le sinistre du {inc.attributes['date']} est hors de la période du contrat "
                f"({per.attributes.get('effective_from')} - {per.attributes.get('effective_to')}).")
    if kind == "excluded":
        desc = [e for e in evs if e.evidence_id == "ev-form-description"]
        tail = ""
        if desc:
            tail = (" La description exclut une collision." if desc[0].attributes.get("collision_mention") == "negated"
                    else " La description ne mentionne pas de collision.")
        return "La panne mécanique sans collision assurée est exclue de la garantie collision." + tail
    if kind == "coverage_absent":
        typ = _one(evs, "ev-form-incident-type").attributes["incident_type"]
        return f"La garantie « {value} » nécessaire pour un sinistre « {typ} » ne figure pas au contrat."
    if kind == "no_clause_basis":
        typ = _one(evs, "ev-form-incident-type").attributes["incident_type"]
        if value == "type_narrative_conflict":
            desc = _one(evs, "ev-form-description").attributes
            phrase = (desc.get("collision_phrases") or ["?"])[0]
            if desc.get("collision_mention") == "ambiguous":
                phrases = " ; ".join(f"« {x} »" for x in desc.get("collision_phrases") or ["?"])
                consequence = ("l'exclusion C-02 (panne sans collision assurée) ne peut pas être établie automatiquement."
                               if typ == "mechanical_failure" else
                               "la cohérence avec l'événement déclaré (C-01) ne peut pas être établie automatiquement.")
                return (f"La description est ambiguë sur l'existence d'une collision ({phrases}) pour le type déclaré "
                        f"« {typ} » : {consequence}")
            if typ == "mechanical_failure":
                return (f"Le type déclaré « {typ} » est contredit par la description, qui mentionne une collision (« {phrase} ») : "
                        "l'exclusion C-02 (panne sans collision assurée) ne peut pas être établie automatiquement.")
            return (f"Le type déclaré « {typ} » est contredit par la description, qui exclut une collision (« {phrase} ») : "
                    "la cohérence avec l'événement déclaré (C-01) ne peut pas être établie automatiquement.")
        return f"Aucune clause du contrat ne permet de statuer sur un sinistre « {typ} »."
    if kind == "contradiction":
        if len(evs) != 2:
            raise ValueError("a contradiction cites exactly two evidences")
        return signal_text(CONTRADICTION_SIGNAL[value], evs[0], evs[1])
    if kind == "evidence_insufficient":
        return _insufficient(value, evs)
    if kind == "supporting_anomaly":
        if len(evs) != 2:
            raise ValueError("a supporting anomaly cites exactly two evidences")
        return signal_text(value, evs[0], evs[1])
    if kind == "low_confidence":
        e = _one(evs, re.escape(str(value)))
        return f"La preuve {e.evidence_id} a une confiance {e.confidence} inférieure au seuil {config.CONFIDENCE_FLOOR}."
    if kind == "eligible_amount":
        q, ded = _one(evs, r"ev-pdf-.+-amount"), _one(evs, "ev-policy-deductible")
        return (f"Montant éligible = devis {eur(q.attributes['amount_cents'])} EUR - franchise "
                f"{eur(ded.attributes['deductible_cents'])} EUR = {eur(value)} EUR.")
    raise ValueError(f"no wording for {kind!r}")


def row0_reasons(get: Callable[[str], Evidence | None]) -> list[str]:
    intake = get("ev-dossier-intake-errors")
    return list(intake.attributes["errors"]) if intake else ["preuves de base manquantes (date, type ou contrat)"]


def explanation(row: str, assertions: list[Assertion], get: Callable[[str], Evidence | None]) -> str:
    """The released explanation of a decision row: fixed frame + the validated statements only."""
    st = " ".join(a.statement for a in assertions)
    if row == "0":
        return "Dossier non recevable en l'état : " + " ; ".join(row0_reasons(get)) + ". Transmis à un gestionnaire."
    if row == "1":
        return f"Non couvert (C-01) : {st}"
    if row == "2a":
        return f"Non couvert (C-02) : {st}"
    if row == "2b":
        return f"Non couvert : {st}"
    if row == "2c":
        return f"{st} Transmis à un gestionnaire."
    if row == "3":
        return (f"Incohérences à examiner (C-04) : {st} La couverture (C-01) ne peut pas être confirmée en l'état. "
                "Un signal n'est pas une preuve de fraude.")
    if row == "4":
        return f"Preuves insuffisantes (C-03) : {st} Une pièce manquante n'est pas un indice de fraude : revue humaine."
    if row == "5":
        return f"Points à vérifier (C-01) : {st} Revue humaine."
    if row == "6":
        return f"Confiance insuffisante (C-01) : {st} Revue humaine."
    if row == "7":
        active = next(a for a in assertions if a.kind == "policy_active")
        elig = next(a for a in assertions if a.kind == "eligible_amount")
        typ = get(next(c for c in active.cites if c == "ev-form-incident-type")).attributes["incident_type"]
        q = get(next(c for c in elig.cites if re.fullmatch(r"ev-pdf-.+-amount", c))).attributes["amount_cents"]
        ded = get(next(c for c in elig.cites if c == "ev-policy-deductible")).attributes["deductible_cents"]
        return (f"{CLAIM_TYPE_FR.get(typ, typ)} couverte (C-01) : {active.statement} Franchise appliquée (C-05) : "
                f"le montant éligible est le devis de {eur(q)} EUR moins la franchise de {eur(ded)} EUR, soit {eur(elig.value)} EUR.")
    raise ValueError(f"no explanation for row {row!r}")
