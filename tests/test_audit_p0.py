"""Audit P0 regressions (ChatGPT Work audit of 2015bf4, sections 5, 6 and 10).

Written before the fixes. Inputs reproduce the audit's probes; each expectation is the audit's.
No automatic amount may be issued when a C-01 / C-03 / C-05 operand is missing, contradicted or
ambiguous, and the validator must reject a release whose wording or support does not hold.
"""

import dataclasses

import pytest

from audit_helpers import IMAGE, QUOTE, claim001, make_kit, no_payment, one, policy001, quote_text, run, write_quote
from vericlaim.contract import load_clauses
from vericlaim.evaluate import write_results
from vericlaim.validator import validate

CLAUSES = set(load_clauses())


@pytest.fixture()
def kit(tmp_path):
    return make_kit(tmp_path)


# --------------------------------------------------------------------------- 1. deductible (C-05)
@pytest.mark.parametrize("mutate", [lambda p: p.pop("deductible_eur"), lambda p: p.update(deductible_eur=None)],
                         ids=["absent", "null"])
def test_missing_deductible_is_never_an_authoritative_zero(kit, mutate):
    p = policy001()
    mutate(p)
    r = one(kit, claim001(), p)
    d = r.decision
    assert no_payment(d)
    assert (d.decision, d.route, d.fraud_risk, d.precedence_row) == ("undetermined", "human_review", "unknown", "4")
    assert {"C-05", "ev-policy-deductible"} <= set(d.citations)
    assert r.store.get("ev-policy-deductible").attributes["deductible_cents"] is None
    assert validate(d, r.store, CLAUSES) == []


def test_explicit_zero_deductible_remains_valid(kit):
    p = policy001()
    p["deductible_eur"] = 0
    d = one(kit, claim001(), p).decision
    assert (d.decision, d.route, d.eligible_amount_cents) == ("covered", "automatic", 185000)


# --------------------------------------------------------------------------- 2. competing quotations
@pytest.mark.parametrize("order", ["A-then-B", "B-then-A"])
def test_competing_quote_totals_abstain_in_either_order(kit, order):
    alt = write_quote(kit, "alternative.txt", quote_text(kit).replace("1850 EUR", "2200 EUR"))
    c = claim001()
    c["attachments"] = [IMAGE, QUOTE, alt] if order == "A-then-B" else [IMAGE, alt, QUOTE]
    r = one(kit, c)
    d = r.decision
    assert no_payment(d)
    assert (d.decision, d.route, d.precedence_row) == ("undetermined", "human_review", "4")
    assert {"ev-pdf-repair-estimate-amount", "ev-pdf-alternative-amount"} <= set(d.citations)
    assert validate(d, r.store, CLAUSES) == []


def test_two_quotes_with_the_same_total_are_not_competing(kit):
    dup = write_quote(kit, "copy.txt", quote_text(kit))
    c = claim001()
    c["attachments"] = [IMAGE, QUOTE, dup]
    d = one(kit, c).decision
    assert (d.decision, d.route, d.eligible_amount_cents) == ("covered", "automatic", 155000)


# --------------------------------------------------------------------------- 3. subtotal vs total TTC
def test_pre_tax_line_before_the_ttc_total_pays_on_the_ttc_total(kit):
    q = write_quote(kit, "ht-ttc.txt", quote_text(kit).replace("Montant total TTC:", "Montant hors taxes: 1600 EUR\nMontant total TTC:"))
    c = claim001()
    c["attachments"] = [IMAGE, q]
    r = one(kit, c)
    assert (r.decision.decision, r.decision.eligible_amount_cents) == ("covered", 155000)
    ev = r.store.get("ev-pdf-ht-ttc-amount")
    assert ev.attributes["amount_cents"] == 185000 and "TTC" in ev.attributes["provenance"]["quote"]


def test_pre_tax_amount_alone_is_not_paid(kit):
    q = write_quote(kit, "ht-only.txt", quote_text(kit).replace("Montant total TTC: 1850 EUR", "Montant hors taxes: 1600 EUR"))
    c = claim001()
    c["attachments"] = [IMAGE, q]
    r = one(kit, c)
    assert no_payment(r.decision) and "extraction_failed" in r.decision.error_states
    assert r.store.get("ev-pdf-ht-only-amount") is None


def test_two_different_ttc_totals_in_one_quote_abstain(kit):
    q = write_quote(kit, "two-ttc.txt", quote_text(kit) + "\nTotal TTC: 2200 EUR\n")
    c = claim001()
    c["attachments"] = [IMAGE, q]
    r = one(kit, c)
    assert no_payment(r.decision) and "extraction_failed" in r.decision.error_states


# --------------------------------------------------------------------------- 4. incident description (C-03)
@pytest.mark.parametrize("desc", ["", "   ", None], ids=["empty", "blank", "absent"])
def test_missing_description_requires_review_under_c03(kit, desc):
    c = claim001()
    if desc is None:
        c["incident"].pop("description")
    else:
        c["incident"]["description"] = desc
    r = one(kit, c)
    d = r.decision
    assert no_payment(d)
    assert d.precedence_row == "4" and {"C-03", "ev-dossier-missing-description"} <= set(d.citations)
    assert r.store.get("ev-form-description") is None
    assert validate(d, r.store, CLAUSES) == []


def test_covered_assertion_cites_its_full_support(official_results):
    d = official_results["CLM-SYN-001"].decision
    active = next(a for a in d.assertions if a.kind == "policy_active")
    assert {"C-01", "ev-form-incident-date", "ev-policy-period", "ev-form-incident-type",
            "ev-policy-coverage", "ev-form-description"} <= set(active.cites)
    assert any(c.startswith("ev-image-") for c in active.cites)


# --------------------------------------------------------------------------- 5. external policy dates (C-01)
@pytest.mark.parametrize("drop", [("effective_from", "effective_to"), ("effective_to",), ("effective_from",)],
                         ids=["both", "end", "start"])
def test_unknown_external_policy_dates_are_reviewed_under_c01(kit, drop):
    p = policy001()
    for k in drop:
        p.pop(k)
    r = one(kit, claim001(), p)
    d = r.decision
    assert no_payment(d)
    assert d.precedence_row == "4" and {"C-01", "ev-policy-period"} <= set(d.citations)
    assert validate(d, r.store, CLAUSES) == []


def test_a_known_violated_bound_still_decides_out_of_period(kit):
    p = policy001()
    p.pop("effective_from")
    p["effective_to"] = "2026-06-30"
    d = one(kit, claim001(), p).decision
    assert (d.decision, d.route, d.precedence_row) == ("not_covered", "automatic", "1")


def test_embedded_policy_without_dates_keeps_assumption_a5(kit):
    import json

    from vericlaim.orchestrator import run_dataset

    folder = kit / "sample-typed"
    folder.mkdir()
    c = json.loads((kit / "sample-claim" / "claim.json").read_text(encoding="utf-8"))
    c["incident"]["type"] = "collision"
    c["attachments"] = [{"type": "image", "path": "../sample-claim/damage-left-side.svg"},
                        {"type": "pdf", "path": "../sample-claim/repair-estimate.txt"}]
    (folder / "claim.json").write_text(json.dumps(c), encoding="utf-8")
    [r] = run_dataset(folder)
    period = r.store.get("ev-policy-period")
    assert period.attributes["effective_from"] is None and period.confidence == 0.95
    assert (r.decision.decision, r.decision.eligible_amount_cents) == ("covered", 155000)


# --------------------------------------------------------------------------- 6. payment wording
def _d001(official_results):
    r = official_results["CLM-SYN-001"]
    return r.decision, r.store


def test_payout_wording_that_uses_the_deductible_is_rejected(official_results):
    d, s = _d001(official_results)
    assert validate(d.model_copy(update={"explanation": "Le montant à verser est de 300 EUR."}), s, CLAUSES)


def test_explanation_must_equal_the_rendering_of_validated_assertions(official_results):
    d, s = _d001(official_results)
    assert validate(d.model_copy(update={"explanation": d.explanation + " Paiement immédiat."}), s, CLAUSES)


def test_tampered_assertion_statement_is_rejected(official_results):
    d, s = _d001(official_results)
    assertions = [a.model_copy(update={"statement": "Montant à verser : 300 EUR."}) if a.kind == "eligible_amount" else a
                  for a in d.assertions]
    assert validate(d.model_copy(update={"assertions": assertions}), s, CLAUSES)


# --------------------------------------------------------------------------- 7. supporting citations of a payment
@pytest.mark.parametrize("prefix", ["ev-image-", "ev-form-description", "ev-policy-coverage", "ev-form-incident-type"])
def test_covered_assertion_without_its_support_is_rejected(official_results, prefix):
    d, s = _d001(official_results)
    assertions = [a.model_copy(update={"cites": [c for c in a.cites if not c.startswith(prefix)]}) if a.kind == "policy_active" else a
                  for a in d.assertions]
    t = d.model_copy(update={"assertions": assertions, "citations": sorted({c for a in assertions for c in a.cites})})
    assert validate(t, s, CLAUSES)


def _with(store, *evs):
    ids = {e.evidence_id for e in evs}
    return store.model_copy(update={"evidences": [e for e in store.evidences if e.evidence_id not in ids] + list(evs)})


def test_validator_rejects_a_payment_when_a_competing_total_exists(official_results):
    d, s = _d001(official_results)
    q = s.get("ev-pdf-repair-estimate-amount")
    other = q.model_copy(update={"evidence_id": "ev-pdf-other-amount", "attributes": {**q.attributes, "amount_cents": 220000}})
    assert validate(d, _with(s, other), CLAUSES)


def test_validator_rejects_a_payment_with_an_unknown_deductible(official_results):
    d, s = _d001(official_results)
    ded = s.get("ev-policy-deductible")
    assert validate(d, _with(s, ded.model_copy(update={"attributes": {**ded.attributes, "deductible_cents": None}})), CLAUSES)


def test_validator_rejects_a_payment_with_an_unknown_policy_period(official_results):
    d, s = _d001(official_results)
    per = s.get("ev-policy-period")
    unknown = per.model_copy(update={"attributes": {**per.attributes, "effective_from": None, "effective_to": None}})
    assert validate(d, _with(s, unknown), CLAUSES)


# --------------------------------------------------------------------------- 8. output paths and claim ids
@pytest.mark.parametrize("bad", ["../../escaped", "..\\..\\escaped", "sub/escaped", "C:escaped", "CON", "", "   ", "x" * 200, "a\x00b", 42],
                         ids=["dotdot", "backslash", "slash", "drive", "reserved", "empty", "blank", "long", "nul", "int"])
def test_unsafe_claim_id_is_row0_and_never_escapes_the_output_folder(kit, tmp_path, bad):
    c, good = claim001(), claim001()
    c["claim_id"], good["claim_id"] = bad, "SAFE-1"
    results = run(kit, [c, good])
    by = {r.decision.claim_id: r.decision for r in results}
    assert by["SAFE-1"].decision == "covered"
    [bad_d] = [d for cid, d in by.items() if cid != "SAFE-1"]
    assert bad_d.precedence_row == "0" and "invalid_input" in bad_d.error_states
    out = tmp_path / "o" / "results"
    write_results(results, out)
    assert len(list(out.glob("*.decision.json"))) == 2
    assert not list(tmp_path.glob("*escaped*")) and not list((tmp_path / "o").glob("*escaped*"))
    for p in (tmp_path / "o").rglob("*"):
        assert p.resolve().is_relative_to(out.resolve())


def test_duplicate_claim_ids_are_flagged_and_never_overwrite_each_other(kit, tmp_path):
    a, b = claim001(), claim001()
    a["claim_id"] = b["claim_id"] = "DUP-1"
    b["estimated_amount_eur"] = 9999
    results = run(kit, [a, b])
    assert all(r.decision.precedence_row == "0" and "invalid_input" in r.decision.error_states for r in results)
    assert len({r.decision.claim_id for r in results}) == 2
    out = tmp_path / "out"
    write_results(results, out)
    assert len(list(out.glob("*.decision.json"))) == 2


def test_write_results_refuses_unsafe_or_duplicate_ids_before_writing(official_results, tmp_path):
    r = official_results["CLM-SYN-001"]
    forged = dataclasses.replace(r, decision=r.decision.model_copy(update={"claim_id": "../escaped"}))
    with pytest.raises(ValueError):
        write_results([r, forged], tmp_path / "out")
    assert not (tmp_path / "out").exists()
    with pytest.raises(ValueError):
        write_results([r, r], tmp_path / "out2")
    assert not (tmp_path / "out2").exists()
