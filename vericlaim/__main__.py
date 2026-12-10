"""CLI: python -m vericlaim run <dataset> --out results | python -m vericlaim eval [--out results]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config
from .evaluate import official_rows, results_md, run_eval, write_results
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
    e = sub.add_parser("eval", help="métriques sur les 4 cas officiels et les perturbations")
    e.add_argument("dataset", nargs="?", default=str(config.REPO_ROOT / "data" / "synthetic-dataset"))
    e.add_argument("--out", default="results")
    args = ap.parse_args(argv)

    dataset, out = Path(args.dataset), Path(args.out)
    if args.cmd == "run":
        results = run_dataset(dataset, Path(args.allowed_root) if args.allowed_root else None)
        write_results(results, out)
        for x in results:
            d = x.decision
            print(f"{d.claim_id}: {d.decision} / {d.route} / fraud_risk={d.fraud_risk} (ligne {d.precedence_row}) "
                  f"citations={d.citations}")
        exp = dataset / "expected-results.json"
        if exp.is_file():
            rows = official_rows(results, exp)
            md = results_md(rows)
            (out / "RESULTS.md").write_text(md, encoding="utf-8")
            print()
            print(md)
            return 0 if all(r["pass"] for r in rows) else 1
        return 0
    rep = run_eval(dataset, out)
    print((out / "eval" / "EVAL.md").read_text(encoding="utf-8"))
    print(json.dumps({k: rep[k] for k in ("official", "perturbations")}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
