# Blind set (set C) - written independently of the implementation

- Author: the team lead's reviewer (Claude, chat session), **without reading the decision code**, from
  `contracts/auto-policy-synthetic.md` and the policy records only. Written 2026-12-10 ~19:35, frozen at that time.
- 11 cases. Formats deliberately different from the kit: French amounts ("2 340,00 €"), dd/mm/yyyy dates,
  an English-format quote, a rear-damage image, theft, an RC-only policy, deductible larger than the quote.
- First run (commit 2015bf4, before any change caused by this set): **10/11 PASS**, see FIRST_RUN_RESULTS.md.
  The miss (BLD-11, English-format quote "Total amount incl. VAT: EUR 1,250.00") failed safe:
  extraction_failed -> human review (C-03), no wrong payment.
- Any code change made because of this set must be reported in DECISIONS.md and the report.

Run: `python -m vericlaim run eval/blind --out results/blind --allowed-root eval/blind`
