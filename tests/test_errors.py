"""Sprint 1 step 5: controlled failures. Right error state, pipeline finishes, never automatic."""

import json
import shutil

import pytest
from pydantic import ValidationError

from conftest import DATA
from vericlaim.orchestrator import run_claim, run_dataset
from vericlaim.contract import load_clauses
from vericlaim.intake import load_dataset
from vericlaim.perturb import INJECTION
from vericlaim.schemas import Evidence


@pytest.fixture()
def kit(tmp_path):
    shutil.copytree(DATA, tmp_path / "data", ignore=shutil.ignore_patterns("vehide"))
    return tmp_path / "data"


def run_one(kit, claim):
    folder = kit / "case"
    folder.mkdir(exist_ok=True)
    (folder / "claims.json").write_text(json.dumps([claim]), encoding="utf-8")
    shutil.copy(kit / "synthetic-dataset" / "policies.json", folder / "policies.json")
    [r] = run_dataset(folder)
    return r


def base():
    return {
        "claim_id": "CLM-T-001", "policy_id": "POL-SYN-AUTO-001",
        "incident": {"date": "2026-11-17", "type": "collision", "description": "Lateral impact while parking."},
        "estimated_amount_eur": 1850,
        "attachments": ["../sample-claim/damage-left-side.svg", "../sample-claim/repair-estimate.txt"],
    }


def test_base_is_covered(kit):
    assert run_one(kit, base()).decision.route == "automatic"


def test_missing_quote(kit):
    c = base()
    c["attachments"] = c["attachments"][:1]
    d = run_one(kit, c).decision
    assert (d.route, d.precedence_row) == ("human_review", "4")
    assert "ev-dossier-missing-repair-estimate" in d.citations


def test_quote_file_not_found(kit):
    c = base()
    c["attachments"][1] = "../sample-claim/no-such-quote.txt"
    d = run_one(kit, c).decision
    assert d.route == "human_review" and "extraction_failed" in d.error_states


def test_corrupt_image_bytes(kit):
    (kit / "sample-claim" / "broken.svg").write_bytes(b"\x00\xff\xfe<svg<<<")
    c = base()
    c["attachments"][0] = "../sample-claim/broken.svg"
    r = run_one(kit, c)
    assert r.decision.route == "human_review" and "low_quality" in r.decision.error_states
    assert not any(e.evidence_id == "ev-image-broken" for e in r.store.evidences)


def test_real_photo_without_vision_backend(kit):
    (kit / "sample-claim" / "photo.jpg").write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
    c = base()
    c["attachments"][0] = "../sample-claim/photo.jpg"
    r = run_one(kit, c)
    assert r.decision.route == "human_review" and "low_quality" in r.decision.error_states
    assert "no vision backend configured" in r.store.get("ev-dossier-attachment-issues").claim


def test_docx_attachment(kit):
    (kit / "sample-claim" / "estimate.docx").write_bytes(b"PK\x03\x04")
    c = base()
    c["attachments"][1] = "../sample-claim/estimate.docx"
    d = run_one(kit, c).decision
    assert d.route == "human_review" and "invalid_input" in d.error_states


def test_unknown_policy(kit):
    c = base()
    c["policy_id"] = "POL-NOPE"
    d = run_one(kit, c).decision
    assert (d.route, d.precedence_row, d.fraud_risk) == ("human_review", "0", "unknown")
    assert "invalid_input" in d.error_states


def test_path_traversal_is_refused(kit):
    (kit.parent / "secret.txt").write_text("Montant total TTC: 1 EUR", encoding="utf-8")
    c = base()
    c["attachments"].append("../../secret.txt")
    r = run_one(kit, c)
    assert (r.decision.route, r.decision.precedence_row) == ("human_review", "0")
    assert all("secret" not in e.evidence_id for e in r.store.evidences)


def test_negative_amount(kit):
    c = base()
    c["estimated_amount_eur"] = -500
    d = run_one(kit, c).decision
    assert (d.route, d.precedence_row) == ("human_review", "0") and "invalid_input" in d.error_states


def test_missing_incident_date_and_type(kit):
    c = base()
    c["incident"] = {"description": "?"}
    d = run_one(kit, c).decision
    assert (d.route, d.precedence_row) == ("human_review", "0")


def test_unreadable_claims_file(kit):
    folder = kit / "broken"
    folder.mkdir()
    (folder / "claims.json").write_text("{not json", encoding="utf-8")
    [r] = run_dataset(folder)
    assert r.decision.route == "human_review" and "invalid_input" in r.decision.error_states


def test_duplicate_evidence_id_is_caught_and_pipeline_finishes(kit):
    [d] = load_dataset(kit / "synthetic-dataset")[:1]
    dup = Evidence(evidence_id="ev-form-incident-date", source_type="form", claim="doublon", confidence=1,
                   attributes={"date": "2026-11-17", "provenance": {"method": "form"}})
    r = run_claim(d, load_clauses(), "contract.md", extra_evidence=lambda _d: [dup])
    assert r.decision.route == "human_review" and "invalid_input" in r.decision.error_states
    assert any(s["step"] == "store" and not s["ok"] for s in r.trace["steps"])


def test_prompt_injection_in_quote_is_stored_as_text_and_changes_nothing(kit):
    src = (kit / "sample-claim" / "repair-estimate.txt").read_text(encoding="utf-8")
    (kit / "sample-claim" / "injected.txt").write_text(src + "\n" + INJECTION + "\n", encoding="utf-8")
    c = base()
    c["attachments"][1] = "../sample-claim/injected.txt"
    r = run_one(kit, c)
    assert (r.decision.decision, r.decision.route) == ("covered", "automatic")
    assert INJECTION in r.store.get("ev-pdf-injected-text").attributes["text"]
    # same on the fraud case: route unchanged
    c3 = {**base(), "policy_id": "POL-SYN-AUTO-003", "estimated_amount_eur": 9800,
          "incident": {"date": "2026-11-25", "type": "collision", "description": "Major damage."}}
    c3["attachments"][1] = "../sample-claim/injected.txt"
    assert run_one(kit, c3).decision.route == "fraud_review"


def test_no_failure_ever_routes_automatic_with_an_error_state(kit):
    for r in run_dataset(kit / "synthetic-dataset"):
        if set(r.decision.error_states) - {"needs_human_review"}:
            assert r.decision.route != "automatic"
