"""Arbiter: the precedence table, applied to the EvidenceStore ONLY.

``decide(store)`` reads nothing but its argument: no file I/O, no raw dossier, no claim_id
lookup. The first matching row decides; the risk index never routes.
"""

from __future__ import annotations

from datetime import date

from . import config, rules
from .schemas import Assertion, Decision, Evidence, EvidenceStore
from .text import eur

_CLAIM_TYPE_FR = {"collision": "Collision", "mechanical_failure": "Panne mécanique", "theft": "Vol", "glass": "Bris de glace"}


def _ids(store: EvidenceStore, prefix: str, suffix: str = "") -> list[Evidence]:
    return [e for e in store.evidences if e.evidence_id.startswith(prefix) and e.evidence_id.endswith(suffix)]


def _attachment_errors(store: EvidenceStore) -> list[str]:
    ev = store.get("ev-dossier-attachment-issues")
    return sorted({i["error_state"] for i in ev.attributes["issues"]}) if ev else []


def _make(store: EvidenceStore, row: str, decision: str, route: str, risk: str, assertions: list[Assertion],
          explanation: str, errors: list[str], eligible: int | None = None) -> Decision:
    cites = sorted({c for a in assertions for c in a.cites})
    confs = [e.confidence for c in cites if (e := store.get(c)) is not None]
    signals = list(store.fraud.signals)
    score = store.fraud.score
    if risk == "unknown":
        score, signals = 0.0, signals + ["insufficient_evidence"]
    if route != "automatic" and "needs_human_review" not in errors and not errors:
        errors = errors + ["needs_human_review"]
    return Decision(
        claim_id=store.claim_id, decision=decision, route=route, precedence_row=row, fraud_score=score,
        fraud_risk=risk, fraud_signals=signals, eligible_amount_cents=eligible, citations=cites,
        assertions=assertions, confidence=round(min(confs, default=1.0), 4),
        needs_human_review=route != "automatic", error_states=sorted(set(errors)), explanation=explanation,
    )


def decide(store: EvidenceStore) -> Decision:
    att_errors = _attachment_errors(store)
    inc = store.get("ev-form-incident-date")
    typ = store.get("ev-form-incident-type")
    period = store.get("ev-policy-period")
    coverage = store.get("ev-policy-coverage")

    # Row 0 - dossier-level invalid input
    intake = store.get("ev-dossier-intake-errors")
    if intake or not inc or not typ or not period or not coverage:
        reasons = intake.attributes["errors"] if intake else ["preuves de base manquantes (date, type ou contrat)"]
        return _make(store, "0", "undetermined", "human_review", "unknown", [],
                     "Dossier non recevable en l'état : " + " ; ".join(reasons) + ". Transmis à un gestionnaire.",
                     ["invalid_input"] + att_errors)

    d_inc = inc.attributes["date"]
    itype = typ.attributes["incident_type"]

    # Row 1 - incident outside the policy period
    if not rules.in_period(d_inc, period.attributes.get("effective_from"), period.attributes.get("effective_to")):
        a = Assertion(kind="out_of_period", value=True, cites=["C-01", inc.evidence_id, period.evidence_id],
                      statement=f"Le sinistre du {d_inc} est hors de la période du contrat ({period.attributes.get('effective_from')} - {period.attributes.get('effective_to')}).")
        return _make(store, "1", "not_covered", "automatic", "low", [a], f"Non couvert (C-01) : {a.statement}", att_errors)

    # Row 2a - explicit exclusion
    if itype in config.EXCLUDED_TYPES:
        a = Assertion(kind="excluded", value=True, cites=["C-02", typ.evidence_id],
                      statement="La panne mécanique sans collision assurée est exclue de la garantie collision.")
        return _make(store, "2a", "not_covered", "automatic", "low", [a], f"Non couvert (C-02) : {a.statement}", att_errors)

    # Row 2b - needed coverage absent / Row 2c - no clause basis
    need = rules.needed_coverage(itype)
    if need and need not in coverage.attributes["coverage"]:
        a = Assertion(kind="coverage_absent", value=need, cites=[coverage.evidence_id, typ.evidence_id],
                      statement=f"La garantie « {need} » nécessaire pour un sinistre « {itype} » ne figure pas au contrat.")
        return _make(store, "2b", "not_covered", "automatic", "low", [a], f"Non couvert : {a.statement}", att_errors)
    if itype != "collision":
        a = Assertion(kind="no_clause_basis", value=itype, cites=[typ.evidence_id],
                      statement=f"Aucune clause du contrat ne permet de statuer sur un sinistre « {itype} ».")
        return _make(store, "2c", "undetermined", "human_review", "unknown", [a], f"{a.statement} Transmis à un gestionnaire.", att_errors)

    # Row 3 - material contradiction
    material = [x for x in store.fraud.details if x.kind == "material"]
    if material:
        kinds = {"S-QUOTE-BEFORE-INCIDENT": "quote_before_incident", "S-AMOUNT-MISMATCH": "amount_mismatch", "S-ZONE-CONFLICT": "zone_conflict"}
        asserts = [Assertion(kind="contradiction", value=kinds[x.signal_id], cites=["C-01", "C-04", *x.cites], statement=x.description)
                   for x in material]
        expl = ("Incohérences à examiner (C-04) : " + " ".join(a.statement for a in asserts)
                + " La couverture (C-01) ne peut pas être confirmée en l'état. Un signal n'est pas une preuve de fraude.")
        return _make(store, "3", "undetermined", "fraud_review", "high", asserts, expl, att_errors)

    # Row 4 - insufficient evidence
    asserts = []
    miss_q = store.get("ev-dossier-missing-repair-estimate")
    if miss_q:
        asserts.append(Assertion(kind="evidence_insufficient", value="repair-estimate", cites=["C-03", miss_q.evidence_id],
                                 statement="Aucun montant de devis de réparation exploitable."))
    miss_i = store.get("ev-dossier-missing-damage-image")
    if miss_i:
        negatives = [e.evidence_id for e in _ids(store, "ev-image-") if e.attributes.get("damage_present") is False]
        asserts.append(Assertion(kind="evidence_insufficient", value="damage-image", cites=["C-03", miss_i.evidence_id, *negatives],
                                 statement="Aucune image exploitable ne montre le dommage déclaré"
                                 + (" (les vues fournies ne montrent pas de dommage)." if negatives else ".")))
    if asserts:
        expl = ("Preuves insuffisantes (C-03) : " + " ".join(a.statement for a in asserts)
                + " Une pièce manquante n'est pas un indice de fraude : revue humaine.")
        return _make(store, "4", "undetermined", "human_review", "unknown", asserts, expl, att_errors)

    # Row 5 - supporting anomalies only
    supporting = [x for x in store.fraud.details if x.kind == "supporting"]
    if supporting:
        asserts = [Assertion(kind="supporting_anomaly", value=x.signal_id, cites=["C-01", *x.cites], statement=x.description)
                   for x in supporting]
        expl = "Points à vérifier (C-01) : " + " ".join(a.statement for a in asserts) + " Revue humaine."
        return _make(store, "5", "undetermined", "human_review", "medium", asserts, expl, att_errors)

    # Row 7 candidates (needed by row 6)
    quotes = _ids(store, "ev-pdf-", "-amount")
    quote = quotes[0]
    ded = store.get("ev-policy-deductible")
    images = [e.evidence_id for e in _ids(store, "ev-image-") if e.attributes.get("damage_present") is True]
    active = Assertion(kind="policy_active", value=True, cites=["C-01", inc.evidence_id, period.evidence_id, *images],
                       statement=f"Sinistre du {d_inc} survenu pendant la période du contrat ; dommage visible et cohérent avec la déclaration.")
    amount = rules.eligible(quote.attributes["amount_cents"], ded.attributes["deductible_cents"])
    elig = Assertion(kind="eligible_amount", value=amount, cites=["C-05", quote.evidence_id, ded.evidence_id],
                     statement=f"Montant éligible = devis {eur(quote.attributes['amount_cents'])} EUR - franchise {eur(ded.attributes['deductible_cents'])} EUR = {eur(amount)} EUR.")

    # Row 6 - a cited evidence below the confidence floor
    low = sorted({c for a in (active, elig) for c in a.cites
                  if (e := store.get(c)) is not None and e.confidence < config.CONFIDENCE_FLOOR})
    if low:
        asserts = [Assertion(kind="low_confidence", value=c, cites=["C-01", c],
                             statement=f"La preuve {c} a une confiance {store.get(c).confidence} inférieure au seuil {config.CONFIDENCE_FLOOR}.")
                   for c in low]
        return _make(store, "6", "undetermined", "human_review", "low", asserts,
                     "Confiance insuffisante (C-01) : " + " ".join(a.statement for a in asserts) + " Revue humaine.", att_errors)

    # Row 7 - covered
    label = _CLAIM_TYPE_FR.get(itype, itype)
    expl = (f"{label} couverte (C-01) : {active.statement} "
            f"Franchise appliquée (C-05) : le montant éligible est le devis de {eur(quote.attributes['amount_cents'])} EUR "
            f"moins la franchise de {eur(ded.attributes['deductible_cents'])} EUR, soit {eur(amount)} EUR.")
    return _make(store, "7", "covered", "automatic", "low", [active, elig], expl, att_errors, eligible=amount)
