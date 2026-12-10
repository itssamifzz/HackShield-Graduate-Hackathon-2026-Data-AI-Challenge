"""Validator: fails closed. Recomputes every assertion from the cited evidence attributes.

1. Namespaces: every ev-* exists in the store; every C-NN exists in the contract AND as contract evidence.
2. Every assertion value is recomputed from its citations; an existing but irrelevant citation fails.
3. Final fields (decision, route, eligible amount, fraud_risk) match the assertions.
4. Every '<n> EUR' amount in the explanation is a validated value.
On any failure the orchestrator releases ``fail_closed(decision)`` (row V); there is no retry.
"""

from __future__ import annotations

import re
from datetime import date

from . import rules
from .consistency import amount_ratio_out
from .schemas import Assertion, Decision, Evidence, EvidenceStore
from .text import amounts_in_text, zones_conflict

# clause(s) each assertion kind may cite, and the evidence families it may cite
_CLAUSES = {
    "policy_active": {"C-01"}, "out_of_period": {"C-01"}, "excluded": {"C-02"}, "coverage_absent": set(),
    "no_clause_basis": set(), "contradiction": {"C-01", "C-04"}, "evidence_insufficient": {"C-03"},
    "supporting_anomaly": {"C-01"}, "low_confidence": {"C-01"}, "eligible_amount": {"C-05"},
}
_EVIDENCE = {
    "policy_active": r"ev-form-incident-date|ev-policy-period|ev-image-.+",
    "out_of_period": r"ev-form-incident-date|ev-policy-period",
    "excluded": r"ev-form-incident-type",
    "coverage_absent": r"ev-policy-coverage|ev-form-incident-type",
    "no_clause_basis": r"ev-form-incident-type",
    "contradiction": r"ev-form-incident-date|ev-form-declared-amount|ev-form-description|ev-pdf-.+-(date|amount|zone)|ev-image-.+",
    "evidence_insufficient": r"ev-dossier-missing-.+|ev-image-.+",
    "supporting_anomaly": r"ev-form-.+|ev-policy-period|ev-image-.+",
    "low_confidence": r"ev-.+",
    "eligible_amount": r"ev-pdf-.+-amount|ev-policy-deductible",
}
_ROW_OF = {"out_of_period": ("not_covered", "automatic", "low"), "excluded": ("not_covered", "automatic", "low"),
           "coverage_absent": ("not_covered", "automatic", "low"), "no_clause_basis": ("undetermined", "human_review", "unknown"),
           "contradiction": ("undetermined", "fraud_review", "high"), "evidence_insufficient": ("undetermined", "human_review", "unknown"),
           "supporting_anomaly": ("undetermined", "human_review", "medium"), "low_confidence": ("undetermined", "human_review", "low")}


class _Fail(Exception):
    pass


def _need(cond: bool, msg: str) -> None:
    if not cond:
        raise _Fail(msg)


def _one_of(evs: list[Evidence], pattern: str) -> Evidence:
    hits = [e for e in evs if re.fullmatch(pattern, e.evidence_id)]
    _need(len(hits) == 1, f"expected exactly one citation matching {pattern}, got {[e.evidence_id for e in hits]}")
    return hits[0]


def _recompute(a: Assertion, evs: list[Evidence], store: EvidenceStore) -> None:
    k, v = a.kind, a.value
    if k in ("policy_active", "out_of_period"):
        inc, per = _one_of(evs, "ev-form-incident-date"), _one_of(evs, "ev-policy-period")
        ok = rules.in_period(inc.attributes["date"], per.attributes.get("effective_from"), per.attributes.get("effective_to"))
        _need(v is True and ok == (k == "policy_active"), f"{k}: period check does not hold")
        if k == "policy_active":
            imgs = [e for e in evs if e.evidence_id.startswith("ev-image-")]
            _need(all(e.attributes.get("damage_present") is True for e in imgs), "policy_active cites an image without damage")
    elif k == "excluded":
        _need(v is True and _one_of(evs, "ev-form-incident-type").attributes["incident_type"] == "mechanical_failure", "exclusion does not hold")
    elif k == "coverage_absent":
        need = rules.needed_coverage(_one_of(evs, "ev-form-incident-type").attributes["incident_type"])
        _need(need is not None and v == need and need not in _one_of(evs, "ev-policy-coverage").attributes["coverage"], "coverage_absent does not hold")
    elif k == "no_clause_basis":
        t = _one_of(evs, "ev-form-incident-type").attributes["incident_type"]
        _need(v == t and t not in ("collision", "mechanical_failure"), "no_clause_basis does not hold")
    elif k == "contradiction":
        _need(len(evs) == 2, "a contradiction cites exactly two evidences")
        if v == "quote_before_incident":
            q, i = _one_of(evs, r"ev-pdf-.+-date"), _one_of(evs, "ev-form-incident-date")
            _need(date.fromisoformat(q.attributes["date"]) < date.fromisoformat(i.attributes["date"]), "quote is not before incident")
        elif v == "amount_mismatch":
            q, dcl = _one_of(evs, r"ev-pdf-.+-amount"), _one_of(evs, "ev-form-declared-amount")
            _need(amount_ratio_out(dcl.attributes["amount_cents"], q.attributes["amount_cents"]), "amounts do not conflict")
        elif v == "zone_conflict":
            _need(all(e.attributes.get("zones") for e in evs), "zone conflict without zones")
            _need(zones_conflict(evs[0].attributes["zones"], evs[1].attributes["zones"]), "zones do not conflict")
        else:
            raise _Fail(f"unknown contradiction {v!r}")
    elif k == "evidence_insufficient":
        miss = _one_of(evs, r"ev-dossier-missing-.+")
        _need(miss.attributes["missing"] == v, "absence evidence does not match")
        if v == "repair-estimate":
            _need(not any(re.fullmatch(r"ev-pdf-.+-amount", e.evidence_id) for e in store.evidences), "a quote amount exists")
        elif v == "damage-image":
            _need(not any(e.evidence_id.startswith("ev-image-") and e.attributes.get("damage_present") is True for e in store.evidences), "a damage image exists")
            _need(all(e.attributes.get("damage_present") is False for e in evs if e.evidence_id.startswith("ev-image-")), "negative image shows damage")
        else:
            raise _Fail(f"unknown absence {v!r}")
    elif k == "supporting_anomaly":
        _need(len(evs) == 2 and any(x.signal_id == v and set(x.cites) == {e.evidence_id for e in evs} for x in store.fraud.details),
              "supporting anomaly not backed by a logged signal on the same evidence pair")
    elif k == "low_confidence":
        e = _one_of(evs, re.escape(str(v)))
        _need(e.confidence < 0.7, "cited evidence is not below the confidence floor")
    elif k == "eligible_amount":
        q, ded = _one_of(evs, r"ev-pdf-.+-amount"), _one_of(evs, "ev-policy-deductible")
        _need(v == rules.eligible(q.attributes["amount_cents"], ded.attributes["deductible_cents"]), "eligible amount does not recompute")


def validate(decision: Decision, store: EvidenceStore, contract_clauses: set[str]) -> list[str]:
    """Return the list of failures (empty = valid)."""
    errors: list[str] = []
    store_clauses = store.clause_ids()
    allowed_amounts: set[int] = set()
    for a in decision.assertions:
        try:
            evs: list[Evidence] = []
            for c in a.cites:
                if c.startswith("C-"):
                    _need(c in contract_clauses and c in store_clauses, f"clause {c} not in contract and store")
                    _need(c in _CLAUSES[a.kind], f"clause {c} is irrelevant to {a.kind}")
                else:
                    e = store.get(c)
                    _need(e is not None, f"evidence {c} does not exist in the store")
                    _need(re.fullmatch(_EVIDENCE[a.kind], c) is not None, f"evidence {c} is irrelevant to {a.kind}")
                    evs.append(e)
            _need(_CLAUSES[a.kind] <= {c for c in a.cites if c.startswith("C-")}, f"{a.kind} misses its clause {_CLAUSES[a.kind]}")
            _recompute(a, evs, store)
            if isinstance(a.value, int) and not isinstance(a.value, bool):
                allowed_amounts.add(a.value)
            for e in evs:
                for key, val in e.attributes.items():
                    if key.endswith("_cents") and isinstance(val, int):
                        allowed_amounts.add(val)
        except (_Fail, KeyError, ValueError, TypeError) as exc:
            errors.append(f"{a.kind}: {exc}")
    for c in decision.citations:  # also covers citations outside any assertion
        if c.startswith("C-"):
            if c not in contract_clauses or c not in store_clauses:
                errors.append(f"citation {c} not in contract and store")
        elif store.get(c) is None:
            errors.append(f"citation {c} does not exist in the store")
    if errors:
        return errors

    # 3. final fields match the assertions
    kinds = {a.kind for a in decision.assertions}
    if decision.precedence_row == "0":
        if decision.assertions or (decision.decision, decision.route) != ("undetermined", "human_review"):
            errors.append("row 0 must be undetermined/human_review without assertions")
    elif "eligible_amount" in kinds:
        val = next(a.value for a in decision.assertions if a.kind == "eligible_amount")
        if not ("policy_active" in kinds and (decision.decision, decision.route, decision.fraud_risk) == ("covered", "automatic", "low")
                and decision.eligible_amount_cents == val):
            errors.append("final fields do not match the covered assertions")
    else:
        expected = {_ROW_OF[k] for k in kinds if k in _ROW_OF}
        if len(expected) != 1 or (decision.decision, decision.route, decision.fraud_risk) not in expected:
            errors.append(f"final fields {(decision.decision, decision.route, decision.fraud_risk)} do not match assertions {sorted(kinds)}")
        if decision.eligible_amount_cents is not None:
            errors.append("eligible amount without an eligible_amount assertion")

    # 4. no invented amount in the explanation
    for cents in amounts_in_text(decision.explanation):
        if cents not in allowed_amounts:
            errors.append(f"explanation amount {cents} cents is not a validated value")
    return errors


def fail_closed(decision: Decision, reasons: list[str]) -> Decision:
    """Row V: nothing unsupported is released; evidence stays in the store."""
    return Decision(
        claim_id=decision.claim_id, decision="undetermined", route="human_review", precedence_row="V",
        fraud_score=decision.fraud_score, fraud_risk=decision.fraud_risk, fraud_signals=decision.fraud_signals,
        eligible_amount_cents=None, citations=[], assertions=[], confidence=0.0, needs_human_review=True,
        error_states=sorted(set(decision.error_states) - {"needs_human_review"} | {"citation_invalid"}),
        explanation="La vérification des citations a échoué ; aucune conclusion n'est publiée. Dossier transmis à un gestionnaire.",
    )
