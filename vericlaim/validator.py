"""Validator: fails closed. Recomputes every assertion from the cited evidence attributes.

1. Namespaces: every ev-* exists in the store; every C-NN exists in the contract AND as contract evidence.
2. Every assertion value is recomputed from its citations; an existing but irrelevant citation fails,
   and each assertion must cite exactly its clause(s). A payment (policy_active + eligible_amount)
   must cite its full support: verified period, collision type and coverage, nonblank description,
   at least one positive damage image, the single TTC quote total and a stated deductible.
3. Final fields (decision, route, eligible amount, fraud_risk) match the assertions; a covered release
   is refused while the store still holds an unresolved blocker (absence, attachment issue, signal).
4. Wording: every statement, and the explanation, must equal the rendering of the validated values
   (``wording.py``). No sentence, amount or role can be invented or swapped (e.g. the deductible
   written as the payout). This subsumes the earlier "every amount is a validated value" rule.
On any failure the orchestrator releases ``fail_closed(decision)`` (row V); there is no retry.
"""

from __future__ import annotations

import re
from datetime import date

from . import config, rules, wording
from .consistency import amount_ratio_out
from .schemas import Assertion, Decision, Evidence, EvidenceStore
from .text import zones_conflict

# clauses each assertion kind may cite (the exact set is checked in _recompute)
_CLAUSES = {
    "policy_active": {"C-01"}, "out_of_period": {"C-01"}, "excluded": {"C-02"}, "coverage_absent": set(),
    "no_clause_basis": {"C-01", "C-02"}, "contradiction": {"C-01", "C-04"}, "evidence_insufficient": {"C-01", "C-03", "C-05"},
    "supporting_anomaly": {"C-01"}, "low_confidence": {"C-01"}, "eligible_amount": {"C-05"},
}
# evidence families each assertion kind may cite
_EVIDENCE = {
    "policy_active": r"ev-form-incident-date|ev-policy-period|ev-form-incident-type|ev-policy-coverage|ev-form-description|ev-image-.+",
    "out_of_period": r"ev-form-incident-date|ev-policy-period",
    "excluded": r"ev-form-incident-type|ev-form-description",
    "coverage_absent": r"ev-policy-coverage|ev-form-incident-type",
    "no_clause_basis": r"ev-form-incident-type|ev-form-description",
    "contradiction": r"ev-form-incident-date|ev-form-declared-amount|ev-form-description|ev-pdf-.+-(date|amount|zone)|ev-image-.+",
    "evidence_insufficient": (r"ev-dossier-missing-.+|ev-image-.+|ev-pdf-.+-amount|ev-policy-deductible|ev-policy-period"
                              r"|ev-form-incident-date|ev-dossier-attachment-issues"),
    "supporting_anomaly": r"ev-form-.+|ev-policy-period|ev-image-.+",
    "low_confidence": r"ev-.+",
    "eligible_amount": r"ev-pdf-.+-amount|ev-policy-deductible",
}
# extra clause (besides C-03) each absence / unresolved value cites
_INSUFFICIENT_CLAUSES = {"description": set(), "repair-estimate": set(), "damage-image": set(), "attachment-issues": set(),
                         "policy-period": {"C-01"}, "deductible": {"C-05"}, "competing-repair-estimates": {"C-05"}}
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


def _only(evs: list[Evidence], pattern: str, what: str) -> None:
    extra = [e.evidence_id for e in evs if not re.fullmatch(pattern, e.evidence_id)]
    _need(not extra, f"{what}: evidence {extra} is irrelevant")


def _quote_totals(store: EvidenceStore) -> list[Evidence]:
    return [e for e in store.evidences if re.fullmatch(r"ev-pdf-.+-amount", e.evidence_id)]


def _recompute(a: Assertion, evs: list[Evidence], clauses: set[str], store: EvidenceStore) -> None:
    k, v = a.kind, a.value
    expected_clauses = {"policy_active": {"C-01"}, "out_of_period": {"C-01"}, "excluded": {"C-02"}, "coverage_absent": set(),
                        "contradiction": {"C-01", "C-04"}, "supporting_anomaly": {"C-01"}, "low_confidence": {"C-01"},
                        "eligible_amount": {"C-05"}}.get(k)
    if k in ("policy_active", "out_of_period"):
        inc, per = _one_of(evs, "ev-form-incident-date"), _one_of(evs, "ev-policy-period")
        status = rules.period_status(inc.attributes["date"], per.attributes)
        _need(v is True and status == ("in" if k == "policy_active" else "out"), f"{k}: period check gives {status!r}")
        if k == "policy_active":
            typ = _one_of(evs, "ev-form-incident-type").attributes["incident_type"]
            cov = _one_of(evs, "ev-policy-coverage").attributes["coverage"]
            desc = _one_of(evs, "ev-form-description").attributes
            imgs = [e for e in evs if e.evidence_id.startswith("ev-image-")]
            _need(typ == "collision" and rules.needed_coverage(typ) in cov, "policy_active: no covered incident type")
            _need(isinstance(desc.get("text"), str) and desc["text"].strip() != "", "policy_active: blank description")
            _need(not rules.type_narrative_conflict(typ, desc.get("collision_mention", "none")), "policy_active: narrative contradicts the type")
            _need(len(imgs) >= 1, "policy_active: no positive damage image cited")
            _need(all(e.attributes.get("damage_present") is True for e in imgs), "policy_active cites an image without damage")
    elif k == "excluded":
        typ = _one_of(evs, "ev-form-incident-type").attributes["incident_type"]
        _need(v is True and typ in config.EXCLUDED_TYPES, "exclusion does not hold")
        desc = store.get("ev-form-description")
        if desc is not None:
            _need(desc in evs, "excluded: the declared narrative must be cited")
            _need(desc.attributes.get("collision_mention", "none") not in ("affirmed", "ambiguous"),
                  "excluded: the narrative affirms a collision or is ambiguous")
    elif k == "coverage_absent":
        need = rules.needed_coverage(_one_of(evs, "ev-form-incident-type").attributes["incident_type"])
        _need(need is not None and v == need and need not in _one_of(evs, "ev-policy-coverage").attributes["coverage"], "coverage_absent does not hold")
    elif k == "no_clause_basis":
        t = _one_of(evs, "ev-form-incident-type").attributes["incident_type"]
        if v == "type_narrative_conflict":
            mention = _one_of(evs, "ev-form-description").attributes.get("collision_mention", "none")
            _need(rules.type_narrative_conflict(t, mention), "no type/narrative conflict")
            expected_clauses = {"C-02"} if t in config.EXCLUDED_TYPES else {"C-01"}
        else:
            _need(len(evs) == 1 and v == t and t not in ("collision", "mechanical_failure"), "no_clause_basis does not hold")
            expected_clauses = set()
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
        _need(v in _INSUFFICIENT_CLAUSES, f"unknown absence {v!r}")
        expected_clauses = {"C-03"} | _INSUFFICIENT_CLAUSES[v]
        if v in ("repair-estimate", "description"):
            miss = _one_of(evs, r"ev-dossier-missing-.+")
            _need(len(evs) == 1 and miss.attributes["missing"] == v, "absence evidence does not match")
            if v == "repair-estimate":
                _need(not _quote_totals(store), "a quote amount exists")
            else:
                _need(store.get("ev-form-description") is None, "a description exists")
        elif v == "damage-image":
            miss = _one_of(evs, r"ev-dossier-missing-.+")
            _need(miss.attributes["missing"] == v, "absence evidence does not match")
            _only(evs, r"ev-dossier-missing-damage-image|ev-image-.+", v)
            _need(not any(e.evidence_id.startswith("ev-image-") and e.attributes.get("damage_present") is True for e in store.evidences), "a damage image exists")
            _need(all(e.attributes.get("damage_present") is False for e in evs if e.evidence_id.startswith("ev-image-")), "negative image shows damage")
        elif v == "policy-period":
            _only(evs, r"ev-policy-period|ev-form-incident-date", v)
            inc, per = _one_of(evs, "ev-form-incident-date"), _one_of(evs, "ev-policy-period")
            _need(rules.period_status(inc.attributes["date"], per.attributes) == "unknown", "the policy period is not unknown")
        elif v == "deductible":
            ded = _one_of(evs, "ev-policy-deductible")
            _need(len(evs) == 1 and ded.attributes.get("deductible_cents") is None, "the deductible is stated")
        elif v == "competing-repair-estimates":
            _only(evs, r"ev-pdf-.+-amount", v)
            _need({e.evidence_id for e in evs} == {e.evidence_id for e in _quote_totals(store)}, "competing quotes: every quote total must be cited")
            _need(len({e.attributes["amount_cents"] for e in evs}) > 1, "the quote totals do not compete")
        elif v == "attachment-issues":
            iss = _one_of(evs, "ev-dossier-attachment-issues")
            _need(len(evs) == 1 and bool(iss.attributes.get("issues")), "no recorded attachment issue")
    elif k == "supporting_anomaly":
        _need(len(evs) == 2 and any(x.signal_id == v and x.cites == [e.evidence_id for e in evs] for x in store.fraud.details),
              "supporting anomaly not backed by a logged signal on the same evidence pair")
    elif k == "low_confidence":
        e = _one_of(evs, re.escape(str(v)))
        _need(len(evs) == 1 and e.confidence < config.CONFIDENCE_FLOOR, "cited evidence is not below the confidence floor")
    elif k == "eligible_amount":
        q, ded = _one_of(evs, r"ev-pdf-.+-amount"), _one_of(evs, "ev-policy-deductible")
        _need(isinstance(ded.attributes.get("deductible_cents"), int), "eligible amount without a stated deductible (C-05)")
        _need(all(e.attributes["amount_cents"] == q.attributes["amount_cents"] for e in _quote_totals(store)),
              "eligible amount while competing quote totals exist")
        _need(v == rules.eligible(q.attributes["amount_cents"], ded.attributes["deductible_cents"]), "eligible amount does not recompute")
    _need(clauses == expected_clauses, f"{k} must cite exactly the clauses {sorted(expected_clauses)}, got {sorted(clauses)}")


def _blockers(store: EvidenceStore) -> list[str]:
    """Unresolved facts that forbid an automatic payment (row 7 is reached only without them)."""
    out = [e.evidence_id for e in store.evidences if e.evidence_id.startswith("ev-dossier-")]
    out += [x.signal_id for x in store.fraud.details]
    return out


def validate(decision: Decision, store: EvidenceStore, contract_clauses: set[str]) -> list[str]:
    """Return the list of failures (empty = valid)."""
    errors: list[str] = []
    store_clauses = store.clause_ids()
    for a in decision.assertions:
        try:
            evs: list[Evidence] = []
            clauses: set[str] = set()
            for c in a.cites:
                if c.startswith("C-"):
                    _need(c in contract_clauses and c in store_clauses, f"clause {c} not in contract and store")
                    _need(c in _CLAUSES[a.kind], f"clause {c} is irrelevant to {a.kind}")
                    clauses.add(c)
                else:
                    e = store.get(c)
                    _need(e is not None, f"evidence {c} does not exist in the store")
                    _need(re.fullmatch(_EVIDENCE[a.kind], c) is not None, f"evidence {c} is irrelevant to {a.kind}")
                    evs.append(e)
            _need(len(set(a.cites)) == len(a.cites), "duplicate citation")
            _recompute(a, evs, clauses, store)
            _need(a.statement == wording.statement(a.kind, a.value, evs), "statement is not the rendering of its cited evidence")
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
        if not (kinds == {"policy_active", "eligible_amount"} and len(decision.assertions) == 2
                and (decision.decision, decision.route, decision.fraud_risk, decision.precedence_row) == ("covered", "automatic", "low", "7")
                and decision.eligible_amount_cents == val):
            errors.append("final fields do not match the covered assertions")
        if blockers := _blockers(store):
            errors.append(f"covered release refused: unresolved evidence in the store {blockers}")
    else:
        expected = {_ROW_OF[k] for k in kinds if k in _ROW_OF}
        if len(expected) != 1 or (decision.decision, decision.route, decision.fraud_risk) not in expected:
            errors.append(f"final fields {(decision.decision, decision.route, decision.fraud_risk)} do not match assertions {sorted(kinds)}")
        if decision.eligible_amount_cents is not None:
            errors.append("eligible amount without an eligible_amount assertion")
    if errors:
        return errors

    # 4. the released explanation is exactly the rendering of the validated assertions
    try:
        rendered = wording.explanation(decision.precedence_row, decision.assertions, store.get)
    except (KeyError, ValueError, TypeError, StopIteration, AttributeError) as exc:
        return [f"explanation cannot be rendered from the assertions ({type(exc).__name__})"]
    if decision.explanation != rendered:
        errors.append("explanation is not the rendering of the validated assertions")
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
