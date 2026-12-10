"""Gate 0: the frozen contract compiles and matches the official EvidenceStore schema."""

import json
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError

from vericlaim.schemas import Assertion, Consistency, Decision, Evidence, EvidenceStore, Fraud

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL_SCHEMA = json.loads((ROOT / "contracts" / "evidence-store.schema.json").read_text(encoding="utf-8"))


def prov(method="form", **kw):
    return {"method": method, **kw}


def ev(evidence_id, source_type="form", **attrs):
    attrs.setdefault("provenance", prov())
    return Evidence(evidence_id=evidence_id, source_type=source_type, claim="x", confidence=1.0, attributes=attrs)


def small_store(extra=()):
    evidences = [
        ev("ev-form-incident-date", date="2026-11-17"),
        Evidence(
            evidence_id="ev-pdf-repair-estimate-amount",
            source_type="pdf",
            source_ref="repair-estimate.txt#Montant total TTC",
            claim="Le devis indique 1850 EUR TTC.",
            confidence=0.99,
            attributes={"amount_cents": 185000, "provenance": prov("regex", quote="Montant total TTC: 1850 EUR")},
        ),
        ev("ev-contract-c-05", "contract", clause_id="C-05", title="Deductible", provenance=prov("contract-index")),
        *extra,
    ]
    return EvidenceStore(
        claim_id="CLM-TEST",
        evidences=evidences,
        fraud=Fraud(score=0.0),
        consistency=Consistency(status="consistent"),
    )


def test_store_matches_official_schema_and_omits_null_source_ref():
    data = small_store().to_json_dict()
    jsonschema.validate(data, OFFICIAL_SCHEMA)
    assert "source_ref" not in data["evidences"][0]  # omitted, never null
    assert data["evidences"][1]["source_ref"] == "repair-estimate.txt#Montant total TTC"


def test_duplicate_evidence_ids_are_rejected():
    with pytest.raises(ValidationError, match="duplicate evidence ids"):
        small_store(extra=[ev("ev-form-incident-date", date="2026-11-18")])


def test_negative_or_float_money_is_rejected():
    with pytest.raises(ValidationError, match="cents"):
        ev("ev-form-declared-amount", amount_cents=-100)
    with pytest.raises(ValidationError, match="cents"):
        ev("ev-form-declared-amount", amount_cents=18.5)


def test_provenance_and_family_attributes_are_required():
    with pytest.raises(ValidationError, match="provenance"):
        Evidence(evidence_id="ev-form-incident-date", source_type="form", claim="x", confidence=1, attributes={"date": "2026-11-17"})
    with pytest.raises(ValidationError, match="missing attributes"):
        ev("ev-image-damage-left-side", "image", damage_present=True)


def test_bad_id_and_confidence_are_rejected():
    with pytest.raises(ValidationError):
        ev("EV_Bad")
    with pytest.raises(ValidationError):
        Evidence(evidence_id="ev-x", source_type="form", claim="x", confidence=1.2, attributes={"provenance": prov()})


def test_citation_namespaces():
    Assertion(kind="eligible_amount", statement="s", value=155000, cites=["ev-pdf-repair-estimate-amount", "C-05"])
    for bad in (["C-5"], ["c-05"], ["ev_bad"], ["clause-05"]):
        with pytest.raises(ValidationError):
            Assertion(kind="eligible_amount", statement="s", value=1, cites=bad)


def _decision(**over):
    a = Assertion(kind="eligible_amount", statement="1850 - 300", value=155000, cites=["ev-pdf-repair-estimate-amount", "C-05"])
    base = dict(
        claim_id="CLM-TEST", decision="covered", route="automatic", precedence_row="7", fraud_score=0.0,
        fraud_risk="low", eligible_amount_cents=155000, citations=["C-05", "ev-pdf-repair-estimate-amount"],
        assertions=[a], confidence=0.99, needs_human_review=False, explanation="ok",
    )
    base.update(over)
    return Decision(**base)


def test_decision_structural_invariants():
    d = _decision()
    assert d.model_dump(mode="json")["eligible_amount_eur"] == 1550.0
    with pytest.raises(ValidationError, match="needs_human_review"):
        _decision(needs_human_review=True)
    with pytest.raises(ValidationError, match="eligible_amount_cents"):
        _decision(decision="undetermined", route="human_review", needs_human_review=True)
    with pytest.raises(ValidationError, match="citations"):
        _decision(citations=["C-05", "C-01", "ev-pdf-repair-estimate-amount"])
