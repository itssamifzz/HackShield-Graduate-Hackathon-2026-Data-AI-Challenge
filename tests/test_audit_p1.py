"""Audit P1 regressions (ChatGPT Work audit of 2015bf4, section 6 P1 rows and section 10 item 4).

Phrase-level contradictions between the declared type and the narrative, supported quote date
formats with failures recorded, attachment errors that block an automatic payment, per-record
isolation, money formats, and strict evaluation accounting.
"""

import json
import shutil

import pytest

from audit_helpers import IMAGE, claim001, make_kit, no_payment, one, policy001, quote_text, run, write_quote
from conftest import SYN
from vericlaim.contract import load_clauses
from vericlaim.evaluate import all_pass, official_rows
from vericlaim.validator import validate

CLAUSES = set(load_clauses())


@pytest.fixture()
def kit(tmp_path):
    return make_kit(tmp_path)


# --------------------------------------------------------------------------- type vs narrative (C-02 / C-01)
def test_mechanical_type_with_an_affirmed_collision_is_not_denied_automatically(kit):
    c = claim001()
    c["incident"].update(type="mechanical_failure", description="Panne après une collision assurée, choc latéral.")
    r = one(kit, c)
    d = r.decision
    assert (d.decision, d.route, d.precedence_row) == ("undetermined", "human_review", "2c")
    assert {"C-02", "ev-form-incident-type", "ev-form-description"} <= set(d.citations)
    assert validate(d, r.store, CLAUSES) == []


def test_collision_type_with_a_narrative_denying_any_collision_is_reviewed(kit):
    c = claim001()
    c["incident"]["description"] = "Aucune collision. Aucun choc. Le véhicule était immobile."
    r = one(kit, c)
    d = r.decision
    assert no_payment(d)
    assert (d.route, d.precedence_row) == ("human_review", "2c")
    assert {"C-01", "ev-form-incident-type", "ev-form-description"} <= set(d.citations)
    assert validate(d, r.store, CLAUSES) == []


def test_negated_collision_keeps_the_c02_exclusion_and_cites_the_narrative(official_results):
    d = official_results["CLM-SYN-004"].decision
    excluded = next(a for a in d.assertions if a.kind == "excluded")
    assert "ev-form-description" in excluded.cites
    assert official_results["CLM-SYN-004"].store.get("ev-form-description").attributes["collision_mention"] == "negated"


# --------------------------------------------------------------------------- quote dates
@pytest.mark.parametrize("written", ["18/11/2026", "18.11.2026", "18 novembre 2026", "18 nov. 2026", "November 18, 2026", "2026-11-18"])
def test_quote_dates_in_supported_formats_are_parsed(kit, written):
    q = write_quote(kit, "dated.txt", quote_text(kit).replace("2026-11-18", written))
    c = claim001()
    c["attachments"] = [IMAGE, q]
    r = one(kit, c)
    assert r.store.get("ev-pdf-dated-date").attributes["date"] == "2026-11-18"
    assert r.decision.decision == "covered"


def test_french_quote_date_before_the_incident_is_a_contradiction(kit):
    q = write_quote(kit, "early.txt", quote_text(kit).replace("2026-11-18", "01/11/2026"))
    c = claim001()
    c["attachments"] = [IMAGE, q]
    d = one(kit, c).decision
    assert (d.decision, d.route, d.fraud_risk, d.precedence_row) == ("undetermined", "fraud_review", "high", "3")
    assert "ev-pdf-early-date" in d.citations


def test_unreadable_quote_date_is_recorded_and_blocks_automatic_payment(kit):
    q = write_quote(kit, "bad-date.txt", quote_text(kit).replace("2026-11-18", "le lendemain"))
    c = claim001()
    c["attachments"] = [IMAGE, q]
    r = one(kit, c)
    d = r.decision
    assert no_payment(d) and d.route == "human_review" and "extraction_failed" in d.error_states
    assert "ev-dossier-attachment-issues" in d.citations
    assert "date" in r.store.get("ev-dossier-attachment-issues").claim


# --------------------------------------------------------------------------- attachment errors
@pytest.mark.parametrize("extra", ["missing", "corrupt"])
def test_extra_unusable_attachment_blocks_automatic_payment(kit, extra):
    c = claim001()
    if extra == "missing":
        c["attachments"].append("../sample-claim/second-view.svg")
    else:
        (kit / "sample-claim" / "corrupt.svg").write_bytes(b"\x00\xff<svg<<")
        c["attachments"].append("../sample-claim/corrupt.svg")
    r = one(kit, c)
    d = r.decision
    assert no_payment(d) and (d.route, d.precedence_row, d.fraud_risk) == ("human_review", "4", "unknown")
    assert {"C-03", "ev-dossier-attachment-issues"} <= set(d.citations) and "low_quality" in d.error_states
    assert not any(x.kind == "material" for x in r.store.fraud.details)  # missing evidence is not a contradiction
    assert validate(d, r.store, CLAUSES) == []


# --------------------------------------------------------------------------- money formats
@pytest.mark.parametrize("line,cents", [
    ("Montant total TTC: 1 850,55 €", 185055),
    ("Montant total TTC : 1850,55 EUR", 185055),
    ("Total TTC: 1.850,55 €", 185055),
    ("Total amount incl. VAT: EUR 1,850.55", 185055),
    ("Montant total TTC: 1850 euros", 185000),
])
def test_ttc_total_formats_are_parsed_exactly(kit, line, cents):
    q = write_quote(kit, "fmt.txt", quote_text(kit).replace("Montant total TTC: 1850 EUR", line))
    c = claim001()
    c["attachments"] = [IMAGE, q]
    r = one(kit, c)
    assert r.store.get("ev-pdf-fmt-amount").attributes["amount_cents"] == cents
    assert r.decision.eligible_amount_cents == cents - 30000


def test_negative_quote_total_is_not_paid(kit):
    q = write_quote(kit, "neg.txt", quote_text(kit).replace("1850 EUR", "-1850 EUR"))
    c = claim001()
    c["attachments"] = [IMAGE, q]
    d = one(kit, c).decision
    assert no_payment(d) and "extraction_failed" in d.error_states


# --------------------------------------------------------------------------- per-record isolation
def test_malformed_records_are_isolated_and_valid_claims_still_processed(kit):
    good = claim001()
    good["claim_id"] = "GOOD-1"
    bad_shape = {"claim_id": "BAD-SHAPE", "policy_id": "POL-SYN-AUTO-001", "incident": "x", "attachments": "y"}
    results = run(kit, [good, None, 42, bad_shape])
    assert len(results) == 4
    by = {r.decision.claim_id: r.decision for r in results}
    assert by["GOOD-1"].decision == "covered"
    assert all(d.precedence_row == "0" and "invalid_input" in d.error_states for cid, d in by.items() if cid != "GOOD-1")


def test_malformed_policy_entries_do_not_hide_valid_policies(kit):
    [r] = run(kit, claim001(), policies=[None, {"no_id": True}, policy001()])
    assert r.decision.decision == "covered"


def test_duplicate_policy_ids_are_ambiguous(kit):
    [r] = run(kit, claim001(), policies=[policy001(), {**policy001(), "deductible_eur": 0}])
    assert r.decision.precedence_row == "0" and "invalid_input" in r.decision.error_states


# --------------------------------------------------------------------------- strict evaluation accounting
@pytest.fixture()
def expected():
    return json.loads((SYN / "expected-results.json").read_text(encoding="utf-8"))


def test_every_expected_case_must_have_a_result(official_results, expected, tmp_path):
    p = tmp_path / "exp.json"
    extra = {"claim_id": "CLM-MISSING", "coverage_decision": "covered", "route": "automatic", "fraud_risk": "low", "required_citations": []}
    p.write_text(json.dumps(expected + [extra]), encoding="utf-8")
    rows = official_rows(list(official_results.values()), p)
    assert any(r["case"] == "CLM-MISSING" and not r["pass"] for r in rows) and not all_pass(rows)


def test_every_result_must_have_an_expectation(official_results, expected, tmp_path):
    p = tmp_path / "exp.json"
    p.write_text(json.dumps(expected[:3]), encoding="utf-8")
    rows = official_rows(list(official_results.values()), p)
    assert any(r["case"] == "CLM-SYN-004" and not r["pass"] for r in rows) and not all_pass(rows)


def test_an_empty_evaluation_never_passes(tmp_path):
    p = tmp_path / "exp.json"
    p.write_text("[]", encoding="utf-8")
    assert not all_pass(official_rows([], p))


@pytest.mark.parametrize("key,value,ok", [("eligible_amount_eur", 1550, True), ("eligible_amount_eur", 1500, False),
                                          ("eligible_amount_cents", 155000, True), ("eligible_amount_cents", 0, False)])
def test_expected_compensation_is_checked_when_provided(official_results, expected, tmp_path, key, value, ok):
    p = tmp_path / "exp.json"
    p.write_text(json.dumps([{**expected[0], key: value}]), encoding="utf-8")
    [row] = official_rows([official_results["CLM-SYN-001"]], p)
    assert row["pass"] is ok


def test_cli_returns_failure_on_unexpected_results(kit, tmp_path):
    from vericlaim.__main__ import main

    folder = kit / "wrong-labels"
    shutil.copytree(kit / "synthetic-dataset", folder)
    exp = json.loads((folder / "expected-results.json").read_text(encoding="utf-8"))
    exp[0]["coverage_decision"] = "not_covered"
    (folder / "expected-results.json").write_text(json.dumps(exp), encoding="utf-8")
    assert main(["run", str(folder), "--out", str(tmp_path / "run-out")]) == 1
    assert main(["run", str(kit / "synthetic-dataset"), "--out", str(tmp_path / "ok-out")]) == 0
