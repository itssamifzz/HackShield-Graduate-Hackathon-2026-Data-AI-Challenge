"""Arbiter: the precedence table, applied to the EvidenceStore ONLY.

``decide(store)`` reads nothing but its argument: no file I/O, no raw dossier, no claim_id
lookup. The first matching row decides; the risk index never routes. Every statement and
explanation is rendered by ``wording`` from the cited evidence, so the validator can render
it again and compare.

No automatic payment is issued unless every operand of C-01, C-03 and C-05 is present and
unambiguous: verified policy period, nonblank description, one positive damage image, a single
TTC quote total, a stated deductible, and no unresolved attachment issue (audit of 2015bf4).
"""

from __future__ import annotations

from . import config, rules, wording
from .schemas import Assertion, Decision, Evidence, EvidenceStore


def _ids(store: EvidenceStore, prefix: str, suffix: str = "") -> list[Evidence]:
    return sorted((e for e in store.evidences if e.evidence_id.startswith(prefix) and e.evidence_id.endswith(suffix)),
                  key=lambda e: e.evidence_id)


def _attachment_errors(store: EvidenceStore) -> list[str]:
    ev = store.get("ev-dossier-attachment-issues")
    return sorted({i["error_state"] for i in ev.attributes["issues"]}) if ev else []


def _assert(store: EvidenceStore, kind: str, value, cites: list[str]) -> Assertion:
    evs = [store.get(c) for c in cites if c.startswith("ev-")]
    return Assertion(kind=kind, value=value, cites=cites, statement=wording.statement(kind, value, evs))


def _make(store: EvidenceStore, row: str, decision: str, route: str, risk: str, assertions: list[Assertion],
          errors: list[str], eligible: int | None = None) -> Decision:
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
        needs_human_review=route != "automatic", error_states=sorted(set(errors)),
        explanation=wording.explanation(row, assertions, store.get),
    )


def decide(store: EvidenceStore) -> Decision:
    att_errors = _attachment_errors(store)
    inc = store.get("ev-form-incident-date")
    typ = store.get("ev-form-incident-type")
    period = store.get("ev-policy-period")
    coverage = store.get("ev-policy-coverage")
    ded = store.get("ev-policy-deductible")

    desc = store.get("ev-form-description")

    # Row 0 - dossier-level invalid input (or a store without its basic evidence)
    if (store.get("ev-dossier-intake-errors") or not inc or not typ or not period or not coverage or not ded
            or not (desc or store.get("ev-dossier-missing-description"))):
        return _make(store, "0", "undetermined", "human_review", "unknown", [], ["invalid_input"] + att_errors)

    itype = typ.attributes["incident_type"]
    status = rules.period_status(inc.attributes["date"], period.attributes)

    # Row 1 - incident outside a KNOWN bound of the policy period (an unknown bound never decides)
    if status == "out":
        a = _assert(store, "out_of_period", True, ["C-01", inc.evidence_id, period.evidence_id])
        return _make(store, "1", "not_covered", "automatic", "low", [a], att_errors)

    # Row 2c (checked first) - the declared type is contradicted by the declared narrative:
    # C-02 needs "without an insured collision", C-01 needs damage consistent with the declared event.
    mention = desc.attributes.get("collision_mention", "none") if desc else "none"
    if desc and rules.type_narrative_conflict(itype, mention):
        clause = "C-02" if itype in config.EXCLUDED_TYPES else "C-01"
        a = _assert(store, "no_clause_basis", "type_narrative_conflict", [clause, typ.evidence_id, desc.evidence_id])
        return _make(store, "2c", "undetermined", "human_review", "unknown", [a], att_errors)

    # Row 2a - explicit exclusion (the narrative, when present, is cited: it does not affirm a collision)
    if itype in config.EXCLUDED_TYPES:
        a = _assert(store, "excluded", True, ["C-02", typ.evidence_id] + ([desc.evidence_id] if desc else []))
        return _make(store, "2a", "not_covered", "automatic", "low", [a], att_errors)

    # Row 2b - needed coverage absent / Row 2c - no clause basis
    need = rules.needed_coverage(itype)
    if need and need not in coverage.attributes["coverage"]:
        a = _assert(store, "coverage_absent", need, [coverage.evidence_id, typ.evidence_id])
        return _make(store, "2b", "not_covered", "automatic", "low", [a], att_errors)
    if itype != "collision":
        a = _assert(store, "no_clause_basis", itype, [typ.evidence_id])
        return _make(store, "2c", "undetermined", "human_review", "unknown", [a], att_errors)

    # Row 3 - material contradiction
    material = [x for x in store.fraud.details if x.kind == "material"]
    if material:
        kinds = {v: k for k, v in wording.CONTRADICTION_SIGNAL.items()}
        asserts = [_assert(store, "contradiction", kinds[x.signal_id], ["C-01", "C-04", *x.cites]) for x in material]
        return _make(store, "3", "undetermined", "fraud_review", "high", asserts, att_errors)

    # Row 4 - insufficient or unresolved evidence: no automatic amount without every operand
    quotes = _ids(store, "ev-pdf-", "-amount")
    asserts = []
    if miss := store.get("ev-dossier-missing-description"):
        asserts.append(_assert(store, "evidence_insufficient", "description", ["C-03", miss.evidence_id]))
    if status == "unknown":
        asserts.append(_assert(store, "evidence_insufficient", "policy-period", ["C-01", "C-03", period.evidence_id, inc.evidence_id]))
    if miss := store.get("ev-dossier-missing-repair-estimate"):
        asserts.append(_assert(store, "evidence_insufficient", "repair-estimate", ["C-03", miss.evidence_id]))
    if len({q.attributes["amount_cents"] for q in quotes}) > 1:
        asserts.append(_assert(store, "evidence_insufficient", "competing-repair-estimates",
                               ["C-03", "C-05", *(q.evidence_id for q in quotes)]))
    if miss := store.get("ev-dossier-missing-damage-image"):
        negatives = [e.evidence_id for e in _ids(store, "ev-image-") if e.attributes.get("damage_present") is False]
        asserts.append(_assert(store, "evidence_insufficient", "damage-image", ["C-03", miss.evidence_id, *negatives]))
    if ded.attributes.get("deductible_cents") is None:
        asserts.append(_assert(store, "evidence_insufficient", "deductible", ["C-03", "C-05", ded.evidence_id]))
    if issues := store.get("ev-dossier-attachment-issues"):
        asserts.append(_assert(store, "evidence_insufficient", "attachment-issues", ["C-03", issues.evidence_id]))
    if asserts:
        return _make(store, "4", "undetermined", "human_review", "unknown", asserts, att_errors)

    # Row 5 - supporting anomalies only
    supporting = [x for x in store.fraud.details if x.kind == "supporting"]
    if supporting:
        asserts = [_assert(store, "supporting_anomaly", x.signal_id, ["C-01", *x.cites]) for x in supporting]
        return _make(store, "5", "undetermined", "human_review", "medium", asserts, att_errors)

    # Row 7 candidates (needed by row 6). All quote totals are equal here: the choice is order-free.
    quote = quotes[0]
    images = [e.evidence_id for e in _ids(store, "ev-image-") if e.attributes.get("damage_present") is True]
    active = _assert(store, "policy_active", True, ["C-01", inc.evidence_id, period.evidence_id, typ.evidence_id,
                                                    coverage.evidence_id, desc.evidence_id, *images])
    amount = rules.eligible(quote.attributes["amount_cents"], ded.attributes["deductible_cents"])
    elig = _assert(store, "eligible_amount", amount, ["C-05", quote.evidence_id, ded.evidence_id])

    # Row 6 - a cited evidence below the confidence floor
    low = sorted({c for a in (active, elig) for c in a.cites
                  if (e := store.get(c)) is not None and e.confidence < config.CONFIDENCE_FLOOR})
    if low:
        asserts = [_assert(store, "low_confidence", c, ["C-01", c]) for c in low]
        return _make(store, "6", "undetermined", "human_review", "low", asserts, att_errors)

    # Row 7 - covered
    return _make(store, "7", "covered", "automatic", "low", [active, elig], att_errors, eligible=amount)
