"""CLI: python -m vericlaim run <dataset> --out results | python -m vericlaim eval [--out results]

Exit code 0 only when every expected case is present and matches (``run`` with an
expected-results.json; ``eval`` on A, B and the audit probes). Any unexpected result exits 1.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config
from .evaluate import all_pass, official_rows, results_md, run_eval, write_results
from .orchestrator import run_dataset


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="vericlaim")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="traiter un jeu de dossiers et écrire results/")
    r.add_argument("dataset", nargs="?", default=str(config.REPO_ROOT / "data" / "synthetic-dataset"))
    r.add_argument("--out", default="results")
    r.add_argument("--allowed-root", default=None)
    e = sub.add_parser("eval", help="métriques : cas officiels, perturbations, sondes de l'audit, jeu C")
    e.add_argument("dataset", nargs="?", default=str(config.REPO_ROOT / "data" / "synthetic-dataset"))
    e.add_argument("--out", default="results")
    e.add_argument("--blind", default=str(config.BLIND_SET), help="jeu C (régression post-divulgation)")
    args = ap.parse_args(argv)

    dataset, out = Path(args.dataset), Path(args.out)
    if args.cmd == "run":
        results = run_dataset(dataset, Path(args.allowed_root) if args.allowed_root else None)
        write_results(results, out)
        for x in results:
            d = x.decision
            amount = f" montant={d.eligible_amount_cents} cents" if d.eligible_amount_cents is not None else ""
            print(f"{d.claim_id}: {d.decision} / {d.route} / fraud_risk={d.fraud_risk} (ligne {d.precedence_row}){amount} "
                  f"citations={d.citations}")
        exp = dataset / "expected-results.json"
        if exp.is_file():
            rows = official_rows(results, exp)
            official = dataset.resolve() == (config.REPO_ROOT / "data" / "synthetic-dataset").resolve()
            md = (results_md(rows) if official else
                  results_md(rows, f"Résultats - {dataset.name}", f"python -m vericlaim run {args.dataset} --out {args.out}",
                             f"`{args.out}/<claim_id>.decision.json`, `.evidence-store.json`, `{args.out}/traces/`"))
            (out / "RESULTS.md").write_text(md, encoding="utf-8", newline="\n")
            print()
            print(md)
            return 0 if all_pass(rows) else 1
        return 0
    rep = run_eval(dataset, out, Path(args.blind))
    print((out / "eval" / "EVAL.md").read_text(encoding="utf-8"))
    summary = {k: rep[k] for k in ("official", "perturbations", "audit_probes")}
    if rep.get("blind_c"):
        summary["blind_c"] = {"first_run": (rep["blind_c"]["first_run"] or {}).get("score"),
                              "post_disclosure_rerun": rep["blind_c"]["post_disclosure_rerun"]["pass"]}
    summary["ok"] = rep["ok"]
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
