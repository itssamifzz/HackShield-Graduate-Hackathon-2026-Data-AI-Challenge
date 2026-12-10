"""Sprint 1 step 4b: every tampered citation or amount is caught; the decision falls to row V."""

import pytest

from vericlaim.contract import load_clauses
from vericlaim.schemas import Assertion
from vericlaim.validator import fail_closed, validate

CLAUSES = set(load_clauses())


def _d001(official_results):
    r = official_results["CLM-SYN-001"]
    return r.decision, r.store


def _swap(decision, kind, **upd):
    assertions = [a.model_copy(update=upd) if a.kind == kind else a for a in decision.assertions]
    cites = sorted({c for a in assertions for c in a.cites})
    return decision.model_copy(update={"assertions": assertions, "citations": cites})


def test_official_decisions_are_valid(official_results):
    for r in official_results.values():
        assert validate(r.decision, r.store, CLAUSES) == [], r.decision.claim_id


@pytest.mark.parametrize("bad", ["ev-fake-99", "C-09", "ev-c-01"])
def test_unknown_citation_is_rejected(official_results, bad):
    d, s = _d001(official_results)
    elig = next(a for a in d.assertions if a.kind == "eligible_amount")
    t = _swap(d, "eligible_amount", cites=[*elig.cites, bad])
    assert validate(t, s, CLAUSES)


def test_irrelevant_but_existing_citation_is_rejected(official_results):
    d, s = _d001(official_results)
    t = _swap(d, "eligible_amount", cites=["C-05", "ev-form-incident-date", "ev-policy-deductible"])
    assert any("irrelevant" in e or "exactly one" in e for e in validate(t, s, CLAUSES))


def test_final_amount_must_match_assertion(official_results):
    d, s = _d001(official_results)
    t = d.model_copy(update={"eligible_amount_cents": 1550000})
    assert validate(t, s, CLAUSES)


def test_wrong_assertion_value_is_rejected(official_results):
    d, s = _d001(official_results)
    t = _swap(d, "eligible_amount", value=185000)
    assert validate(t, s, CLAUSES)


def test_tampered_explanation_amount_is_rejected(official_results):
    d, s = _d001(official_results)
    t = d.model_copy(update={"explanation": d.explanation.replace("1550 EUR", "15500 EUR")})
    assert any("explanation" in e for e in validate(t, s, CLAUSES))


def test_contradiction_must_really_conflict(official_results):
    r = official_results["CLM-SYN-003"]
    d = r.decision
    a = next(x for x in d.assertions if x.value == "quote_before_incident")
    fake = a.model_copy(update={"cites": ["C-01", "C-04", "ev-form-incident-date", "ev-pdf-repair-estimate-date"], "value": "amount_mismatch"})
    t = d.model_copy(update={"assertions": [fake]})
    assert validate(t, r.store, CLAUSES)


def test_fail_closed_shape(official_results):
    d, s = _d001(official_results)
    v = fail_closed(d, ["x"])
    assert (v.decision, v.route, v.precedence_row) == ("undetermined", "human_review", "V")
    assert v.citations == [] and v.assertions == [] and "citation_invalid" in v.error_states
    assert v.eligible_amount_cents is None


def test_pipeline_releases_row_v_on_tamper():
    from conftest import SYN
    from vericlaim.orchestrator import run_dataset

    def tamper(d):
        return d.model_copy(update={"citations": [*d.citations, "ev-fake-99"]})

    r = next(x for x in run_dataset(SYN, tamper={"CLM-SYN-001": tamper}) if x.decision.claim_id == "CLM-SYN-001")
    assert r.decision.precedence_row == "V" and r.decision.route == "human_review"
    assert r.store.get("ev-pdf-repair-estimate-amount") is not None  # evidence kept
