"""Write results/ files and compute the metrics (official set A + perturbation split)."""

from __future__ import annotations

import json
import statistics
import tempfile
from collections import Counter
from pathlib import Path

from . import config
from .contract import load_clauses
from .orchestrator import ClaimResult, run_dataset
from .perturb import build
from .validator import validate


def _dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_results(results: list[ClaimResult], out: Path) -> None:
    for r in results:
        cid = r.decision.claim_id
        _dump(out / f"{cid}.decision.json", r.decision.model_dump(mode="json"))
        _dump(out / f"{cid}.evidence-store.json", r.store.to_json_dict())
        _dump(out / "traces" / f"{cid}.trace.json", r.trace)
    ex = next((r for r in results if r.decision.claim_id == "CLM-SYN-001"), results[0] if results else None)
    if ex:
        _dump(out / "example-decision.json", ex.decision.model_dump(mode="json"))


def official_rows(results: list[ClaimResult], expected_path: Path) -> list[dict]:
    exp = {e["claim_id"]: e for e in json.loads(expected_path.read_text(encoding="utf-8"))}
    rows = []
    for r in results:
        e = exp.get(r.decision.claim_id)
        if not e:
            continue
        d = r.decision
        checks = {
            "decision": d.decision == e["coverage_decision"],
            "route": d.route == e["route"],
            "fraud_risk": d.fraud_risk == e["fraud_risk"],
            "citations": set(e["required_citations"]) <= set(d.citations),
        }
        rows.append({"case": d.claim_id, "expected": e, "decision": d, "checks": checks, "pass": all(checks.values())})
    return rows


def results_md(rows: list[dict]) -> str:
    lines = [
        "# Résultats - 4 cas synthétiques officiels",
        "",
        "Généré par `python -m vericlaim run data/synthetic-dataset --out results` (hors ligne, sans clé API).",
        "",
        "| Cas | Décision attendue / obtenue | Route attendue / obtenue | fraud_risk attendu / obtenu | Citations requises / obtenues | Ligne | Statut |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        e, d = row["expected"], row["decision"]
        req = ", ".join(e["required_citations"])
        got = ", ".join(c for c in d.citations if c.startswith("C-"))
        lines.append(
            f"| {row['case']} | {e['coverage_decision']} / {d.decision} | {e['route']} / {d.route} | "
            f"{e['fraud_risk']} / {d.fraud_risk} | {req} / {got} | {d.precedence_row} | {'PASS' if row['pass'] else 'FAIL'} |"
        )
    n = sum(r["pass"] for r in rows)
    lines += ["", f"**{n}/{len(rows)} PASS.** Détail : `results/CLM-SYN-00X.decision.json`, `.evidence-store.json`, `results/traces/`.", ""]
    return "\n".join(lines)


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, max(0, round(0.95 * len(s) + 0.5) - 1))]


def metrics(items: list[tuple[ClaimResult, tuple[str, str, str], str | None]], clauses: set[str]) -> dict:
    n = len(items)
    dec = sum(r.decision.decision == e[0] for r, e, _ in items)
    route = sum(r.decision.route == e[1] for r, e, _ in items)
    risk = [r.decision.fraud_risk == e[2] for r, e, _ in items if e[2] != "*"]
    released = [r for r, _, _ in items if r.decision.precedence_row != "V"]
    valid = sum(validate(r.decision, r.store, clauses) == [] for r in released)
    errs = [(r, err) for r, _, err in items if err]
    lat = [r.trace["total_ms"] for r, _, _ in items]
    step_fail: Counter = Counter()
    for r, _, _ in items:
        for s in r.trace["steps"]:
            if not s.get("ok", True) or s.get("issues"):
                step_fail[s["step"]] += 1
        if r.decision.precedence_row == "V":
            step_fail["validator (rejet -> ligne V)"] += 1
    return {
        "n": n,
        "decision_accuracy": dec / n if n else 0,
        "routing_accuracy": route / n if n else 0,
        "fraud_risk_accuracy": (sum(risk) / len(risk)) if risk else None,
        "human_review_rate": sum(r.decision.route != "automatic" for r, _, _ in items) / n if n else 0,
        "released_decisions": len(released),
        "citation_validity": valid / len(released) if released else 1.0,
        "expected_error_state_hit": f"{sum(err in r.decision.error_states for r, err in errs)}/{len(errs)}",
        "failures_per_step": dict(sorted(step_fail.items())),
        "latency_ms_mean": round(statistics.mean(lat), 3) if lat else 0,
        "latency_ms_p95": round(_p95(lat), 3),
        "cost_eur_total": 0.0,
    }


def run_eval(dataset: Path, out: Path) -> dict:
    clauses = set(load_clauses())
    official = run_dataset(dataset)
    exp = {e["claim_id"]: e for e in json.loads((dataset / "expected-results.json").read_text(encoding="utf-8"))}
    set_a = [(r, (exp[r.decision.claim_id]["coverage_decision"], exp[r.decision.claim_id]["route"], exp[r.decision.claim_id]["fraud_risk"]), None)
             for r in official if r.decision.claim_id in exp]
    req_hit = sum(set(exp[r.decision.claim_id]["required_citations"]) <= set(r.decision.citations) for r, _, _ in set_a)

    pert_rows, set_p = [], []
    with tempfile.TemporaryDirectory() as tmp:
        for p, folder, cid in build(Path(tmp), config.REPO_ROOT / "data"):
            r = run_dataset(folder, tamper={cid: p.tamper} if p.tamper else None)[0]
            set_p.append((r, p.expected, p.expected_error))
            d = r.decision
            ok = d.decision == p.expected[0] and d.route == p.expected[1] and (p.expected[2] == "*" or d.fraud_risk == p.expected[2])
            ok = ok and (p.expected_error is None or p.expected_error in d.error_states)
            pert_rows.append({"id": cid, "perturbation": p.name, "base": p.base, "clause": p.clause,
                              "expected": "/".join(p.expected) + (f" + {p.expected_error}" if p.expected_error else ""),
                              "obtained": f"{d.decision}/{d.route}/{d.fraud_risk}" + (f" {d.error_states}" if d.error_states else ""),
                              "row": d.precedence_row, "pass": ok, "notes": p.notes})
    report = {
        "official": {**metrics(set_a, clauses), "required_citations_hit": f"{req_hit}/{len(set_a)}"},
        "perturbations": {**metrics(set_p, clauses), "pass": f"{sum(r['pass'] for r in pert_rows)}/{len(pert_rows)}"},
        "perturbation_cases": pert_rows,
        "notes": "Offline deterministic backend: no API call, cost 0 EUR. Latency measured on this machine.",
    }
    _dump(out / "eval" / "metrics.json", report)
    (out / "eval" / "EVAL.md").write_text(eval_md(report), encoding="utf-8")
    return report


def _pct(x) -> str:
    return "n/a" if x is None else f"{100 * x:.1f} %"


def eval_md(rep: dict) -> str:
    a, p = rep["official"], rep["perturbations"]
    L = ["# Évaluation", "", "Généré par `python -m vericlaim eval`. Backend hors ligne, déterministe.", "",
         "| Métrique | Cas officiels (A) | Perturbations (split non vu) |", "|---|---|---|"]
    for key, label in [("n", "Dossiers"), ("decision_accuracy", "Exactitude décision"), ("routing_accuracy", "Exactitude routage"),
                       ("fraud_risk_accuracy", "Exactitude fraud_risk"), ("human_review_rate", "Taux de revue humaine"),
                       ("citation_validity", "Validité des citations (décisions publiées)"), ("released_decisions", "Décisions publiées (hors ligne V)"),
                       ("expected_error_state_hit", "États d'erreur attendus obtenus"), ("latency_ms_mean", "Latence moyenne (ms)"),
                       ("latency_ms_p95", "Latence p95 (ms)"), ("cost_eur_total", "Coût (EUR)")]:
        fa, fp = a.get(key), p.get(key)
        if key.endswith(("accuracy", "rate", "validity")):
            fa, fp = _pct(fa), _pct(fp)
        L.append(f"| {label} | {fa} | {fp} |")
    L += [f"| Citations requises présentes | {a['required_citations_hit']} | - |",
          f"| Perturbations conformes | - | {p['pass']} |", "",
          "## Échecs / signalements par étape", "",
          f"- Officiels : {a['failures_per_step'] or 'aucun'}", f"- Perturbations : {p['failures_per_step'] or 'aucun'}", "",
          "Un « signalement » est une pièce non exploitable (low_quality, invalid_input, extraction_failed) ou un rejet du validateur ; "
          "le pipeline termine toujours avec une décision.", "",
          "## Perturbations", "", "| Id | Perturbation | Clause | Attendu | Obtenu | Ligne | Statut |", "|---|---|---|---|---|---|---|"]
    for r in rep["perturbation_cases"]:
        L.append(f"| {r['id']} | {r['perturbation']} | {r['clause']} | {r['expected']} | {r['obtained']} | {r['row']} | {'PASS' if r['pass'] else 'FAIL'} |")
    L += ["", "Les attendus sont dérivés de la clause exercée, définis après le gel des règles. Les échecs éventuels sont rapportés tels quels.", ""]
    return "\n".join(L)
