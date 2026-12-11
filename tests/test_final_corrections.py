"""Final corrective sprint (11 Dec 2026), after ChatGPT Work's verification of 4892ce6.

Written before the fixes. Three confirmed gaps:
1. a TTC/VAT label alone does not make a deposit, a partial payment or a subtotal the final repair
   total: only an explicitly identifiable final total is paid on;
2. a negation placed AFTER the collision mention ("La collision a été formellement exclue ...") must
   block automatic compensation; an ambiguous narrative goes to human review;
3. a missing or null coverage list is not evidence of non-coverage (no automatic refusal), unlike an
   explicitly empty list or a list that lacks collision cover.
"""

import json

import pytest

from audit_helpers import IMAGE, claim001, make_kit, no_payment, one, policy001, quote_text, write_quote
from vericlaim.contract import load_clauses
from vericlaim.orchestrator import run_dataset
from vericlaim.validator import validate

CLAUSES = set(load_clauses())
TOTAL_LINE = "Montant total TTC: 1850 EUR"


@pytest.fixture()
def kit(tmp_path):
    return make_kit(tmp_path)


def with_quote(kit, name: str, amount_lines: str) -> dict:
    q = write_quote(kit, name, quote_text(kit).replace(TOTAL_LINE, amount_lines))
    c = claim001()
    c["attachments"] = [IMAGE, q]
    return c


# --------------------------------------------------------------------------- 1. final repair total only
@pytest.mark.parametrize("line", [
    "Acompte TTC déjà versé : 1500 EUR",
    "Sous-total TTC des pièces : 1500 EUR",
    "Total pièces TTC : 1500 EUR",
    "Reste à payer TTC : 1500 EUR",
    "Deposit paid incl. VAT: EUR 1,500.00",
    "Parts subtotal incl. VAT: EUR 1,500.00",
])
def test_intermediate_ttc_amount_alone_is_never_paid(kit, line):
    r = one(kit, with_quote(kit, "partial.txt", line))
    d = r.decision
    assert no_payment(d) and (d.route, d.precedence_row) == ("human_review", "4")
    assert "extraction_failed" in d.error_states
    assert r.store.get("ev-pdf-partial-amount") is None
    assert validate(d, r.store, CLAUSES) == []


@pytest.mark.parametrize("lines,cents", [
    ("Sous-total TTC des pièces : 900 EUR\nSous-total TTC main d'oeuvre : 950 EUR\n" + TOTAL_LINE
     + "\nAcompte TTC déjà versé : 500 EUR\nReste à payer TTC : 1350 EUR", 185000),
    ("Acompte TTC déjà versé : 1 500,00 €\nTotal TTC : 1 850,55 €", 185055),
    ("Parts subtotal incl. VAT: EUR 900.00\nTotal amount incl. VAT: EUR 1,850.55\nDeposit paid incl. VAT: EUR 500.00", 185055),
])
def test_final_total_is_selected_among_deposits_and_subtotals(kit, lines, cents):
    r = one(kit, with_quote(kit, "mixed.txt", lines))
    d = r.decision
    assert r.store.get("ev-pdf-mixed-amount").attributes["amount_cents"] == cents
    assert (d.decision, d.route, d.precedence_row) == ("covered", "automatic", "7")
    assert d.eligible_amount_cents == cents - 30000
    assert validate(d, r.store, CLAUSES) == []


def test_conflicting_final_totals_are_reviewed(kit):
    r = one(kit, with_quote(kit, "two-totals.txt", TOTAL_LINE + "\nTotal TTC : 2200 EUR\nAcompte TTC : 500 EUR"))
    d = r.decision
    assert no_payment(d) and d.route == "human_review" and "extraction_failed" in d.error_states


# --------------------------------------------------------------------------- 2. narrative negation
@pytest.mark.parametrize("description", [
    "La collision a été formellement exclue par les deux conducteurs.",
    "Le choc n'a pas eu lieu selon les deux conducteurs.",
    "Collision écartée par l'expert après examen du véhicule.",
    "La collision ne s'est jamais produite.",
    "The collision was ruled out by both drivers.",
    "A collision never happened.",
])
def test_collision_denied_after_the_mention_is_never_paid_automatically(kit, description):
    c = claim001()
    c["incident"]["description"] = description
    r = one(kit, c)
    d = r.decision
    assert no_payment(d) and (d.route, d.precedence_row) == ("human_review", "2c")
    assert r.store.get("ev-form-description").attributes["collision_mention"] == "negated"
    assert validate(d, r.store, CLAUSES) == []


def test_post_positioned_negation_still_supports_the_c02_exclusion(kit):
    c = claim001()
    c["incident"].update(type="mechanical_failure", description="La collision a été formellement exclue par les deux conducteurs.")
    r = one(kit, c)
    d = r.decision
    assert (d.decision, d.route, d.precedence_row) == ("not_covered", "automatic", "2a")
    assert validate(d, r.store, CLAUSES) == []


@pytest.mark.parametrize("ctype", ["collision", "mechanical_failure"])
@pytest.mark.parametrize("description", [
    "Choc contre un poteau ; aucune collision avec un autre véhicule.",
    "Le choc n'a pas été confirmé par un témoin.",
])
def test_ambiguous_narrative_goes_to_human_review(kit, ctype, description):
    c = claim001()
    c["incident"].update(type=ctype, description=description)
    r = one(kit, c)
    d = r.decision
    assert r.store.get("ev-form-description").attributes["collision_mention"] == "ambiguous"
    assert (d.decision, d.route, d.precedence_row) == ("undetermined", "human_review", "2c")
    assert d.eligible_amount_cents is None
    assert validate(d, r.store, CLAUSES) == []


def test_negation_about_another_fact_does_not_deny_the_collision(kit):
    c = claim001()
    c["incident"]["description"] = "Collision avec un véhicule qui ne s'est pas arrêté au feu rouge."  # no zone word
    d = one(kit, c).decision
    assert (d.decision, d.route, d.eligible_amount_cents) == ("covered", "automatic", 155000)


# --------------------------------------------------------------------------- 3. coverage information
def external(kit, mutate) -> object:
    p = policy001()
    mutate(p)
    return one(kit, claim001(), p).decision


def embedded(kit, mutate) -> object:
    folder = kit / "sample-claim"
    c = json.loads((folder / "claim.json").read_text(encoding="utf-8"))
    c["incident"]["type"] = "collision"
    mutate(c["policy"])
    (folder / "claim.json").write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
    [r] = run_dataset(folder)
    return r.decision


MISSING = {"absent": lambda p: p.pop("coverage"), "null": lambda p: p.update(coverage=None),
           "blank": lambda p: p.update(coverage="  ")}
NOT_COVERED = {"empty": lambda p: p.update(coverage=[]), "no-collision": lambda p: p.update(coverage=["theft", "glass"])}


@pytest.mark.parametrize("fmt", [external, embedded], ids=["external", "embedded"])
@pytest.mark.parametrize("mutate", MISSING.values(), ids=MISSING.keys())
def test_missing_coverage_is_not_an_automatic_refusal(kit, fmt, mutate):
    d = fmt(kit, mutate)
    assert d.decision == "undetermined" and d.route == "human_review" and d.precedence_row != "2b"
    assert d.eligible_amount_cents is None


@pytest.mark.parametrize("fmt", [external, embedded], ids=["external", "embedded"])
@pytest.mark.parametrize("mutate", NOT_COVERED.values(), ids=NOT_COVERED.keys())
def test_stated_coverage_without_collision_is_refused(kit, fmt, mutate):
    d = fmt(kit, mutate)
    assert (d.decision, d.route, d.precedence_row) == ("not_covered", "automatic", "2b")
