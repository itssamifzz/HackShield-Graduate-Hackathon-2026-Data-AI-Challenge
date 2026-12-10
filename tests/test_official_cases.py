"""Sprint 1 steps 1 and 3: the four official synthetic cases (evaluation set A)."""

import jsonschema
import pytest

from conftest import EXPECTED, OFFICIAL_SCHEMA


@pytest.mark.parametrize("claim_id", sorted(EXPECTED))
def test_matches_expected_results(official_results, claim_id):
    exp = EXPECTED[claim_id]
    d = official_results[claim_id].decision
    assert d.decision == exp["coverage_decision"]
    assert d.route == exp["route"]
    assert d.fraud_risk == exp["fraud_risk"]
    assert set(exp["required_citations"]) <= set(d.citations)
    assert "citation_invalid" not in d.error_states


@pytest.mark.parametrize("claim_id", sorted(EXPECTED))
def test_store_is_valid_against_official_schema(official_results, claim_id):
    jsonschema.validate(official_results[claim_id].store.to_json_dict(), OFFICIAL_SCHEMA)


def test_001_covered_with_deductible(official_results):
    d = official_results["CLM-SYN-001"].decision
    assert (d.decision, d.route, d.fraud_risk, d.precedence_row) == ("covered", "automatic", "low", "7")
    assert {"C-01", "C-05"} <= set(d.citations)
    assert d.eligible_amount_cents == 155000
    assert d.needs_human_review is False
    assert "1550" in d.explanation


def test_002_is_human_review_not_fraud_review(official_results):
    d = official_results["CLM-SYN-002"].decision
    assert d.route == "human_review" and d.route != "fraud_review"
    assert d.precedence_row == "4"
    assert "C-03" in d.citations
    assert "ev-dossier-missing-repair-estimate" in d.citations
    assert d.fraud_score == 0 and "insufficient_evidence" in d.fraud_signals


def test_003_fraud_review_without_fraud_verdict(official_results):
    r = official_results["CLM-SYN-003"]
    d = r.decision
    assert d.precedence_row == "3"
    assert "Incohérences" in d.explanation
    assert "Un signal n'est pas une preuve de fraude" in d.explanation
    low = d.explanation.lower()
    assert "frauduleux" not in low and "fraude avérée" not in low and "fraude prouvée" not in low
    assert r.store.consistency.status == "inconsistent"
    kinds = {x.signal_id for x in r.store.fraud.details}
    assert {"S-QUOTE-BEFORE-INCIDENT", "S-AMOUNT-MISMATCH"} <= kinds


def test_004_logs_quote_mismatch_and_stays_automatic_low(official_results):
    r = official_results["CLM-SYN-004"]
    d = r.decision
    assert (d.decision, d.route, d.fraud_risk, d.precedence_row) == ("not_covered", "automatic", "low", "2a")
    assert "C-02" in d.citations
    issues = " ".join(r.store.consistency.issues)
    assert "1850" in issues and "3100" in issues
    assert r.store.fraud.score > 0  # anomalies logged even though row 2a decided
