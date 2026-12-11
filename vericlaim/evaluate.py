"""Write results/ files and compute the metrics.

Groups: A = the 4 official cases (public labels); B = the 13 developer perturbations (unchanged
since c108493); audit probes = the inputs and expectations written by the ChatGPT Work audit of
2015bf4; C = ``eval/blind/`` (written by Claude in a separate conversation). C's FIRST run (commit 2015bf4,
10/11) is preserved in ``eval/baseline/`` and never rewritten here; any later run on C is a
post-disclosure regression result, never a blind score.

Accounting is strict: every expected case needs exactly one result and every result an
expectation, the expected compensation is checked when the expectation gives one, an empty
evaluation never passes, and the CLI exits non-zero on any unexpected result in A, B or the probes.
"""

from __future__ import annotations

import json
import re
import statistics
import tempfile
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from . import config
from .contract import load_clauses
from .intake import claim_id_problem
from .orchestrator import ClaimResult, run_dataset
from .perturb import AUDIT_PROBES, PERTURBATIONS, Perturbation, build
from .validator import validate

OFFICIAL_TITLE = "Résultats - 4 cas synthétiques officiels"
OFFICIAL_COMMAND = "python -m vericlaim run data/synthetic-dataset --out results"


def _dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def check_output_names(results: list[ClaimResult], out: Path) -> None:
    """Refuse, before anything is written, a claim id that is unsafe, duplicated or would leave ``out``."""
    out = Path(out)
    root = out.resolve()
    seen: set[str] = set()
    for r in results:
        cid = r.decision.claim_id
        if problem := claim_id_problem(cid):
            raise ValueError(f"écriture refusée : {problem}")
        if cid in seen:
            raise ValueError(f"écriture refusée : claim_id dupliqué {cid!r}")
        seen.add(cid)
        for p in (out / f"{cid}.decision.json", out / f"{cid}.evidence-store.json", out / "traces" / f"{cid}.trace.json"):
            if not p.resolve().is_relative_to(root):
                raise ValueError(f"écriture refusée : {p} sort du dossier {root}")


def write_results(results: list[ClaimResult], out: Path) -> None:
    out = Path(out)
    check_output_names(results, out)
    for r in results:
        cid = r.decision.claim_id
        _dump(out / f"{cid}.decision.json", r.decision.model_dump(mode="json"))
        _dump(out / f"{cid}.evidence-store.json", r.store.to_json_dict())
        _dump(out / "traces" / f"{cid}.trace.json", r.trace)
    ex = next((r for r in results if r.decision.claim_id == "CLM-SYN-001"), results[0] if results else None)
    if ex:
        _dump(out / "example-decision.json", ex.decision.model_dump(mode="json"))


_PAYOUT_KEY = re.compile(r"eligible|payout|indemn|compens|settlement|amount", re.I)
_NOT_PAYOUT_KEY = re.compile(r"estimated|declared|claimed|requested|deductible|quote|franchise", re.I)


def expected_cents(e: dict) -> tuple[str, int | None | str] | None:
    """(key, expected eligible cents or None) when the expectation states a compensation, else None."""
    for k, v in e.items():
        kl = k.lower()
        if not _PAYOUT_KEY.search(kl) or _NOT_PAYOUT_KEY.search(kl) or not kl.endswith(("cents", "eur")):
            continue
        if v is None:
            return k, None
        try:
            value = Decimal(str(v))
            return k, int(value) if kl.endswith("cents") else int((value * 100).to_integral_value(rounding=ROUND_HALF_UP))
        except (InvalidOperation, ValueError):
            return k, "invalid"
    return None


def official_rows(results: list[ClaimResult], expected_path: Path) -> list[dict]:
    """One row per expected case AND per result without expectation; a missing side always fails."""
    exp_list = json.loads(Path(expected_path).read_text(encoding="utf-8"))
    exp: dict = {}
    dup_exp: set = set()
    for e in exp_list:
        if e.get("claim_id") in exp:
            dup_exp.add(e.get("claim_id"))
        exp[e.get("claim_id")] = e
    got: dict[str, list[ClaimResult]] = {}
    for r in results:
        got.setdefault(r.decision.claim_id, []).append(r)
    rows = []
    for cid in list(exp) + [c for c in got if c not in exp]:
        e, rs = exp.get(cid), got.get(cid, [])
        if e is None:
            rows.append({"case": cid, "expected": None, "decision": rs[0].decision, "result": rs[0], "checks": {"expectation": False},
                         "pass": False, "note": "résultat sans attendu"})
            continue
        if not rs:
            rows.append({"case": cid, "expected": e, "decision": None, "result": None, "checks": {"result": False},
                         "pass": False, "note": "attendu sans résultat"})
            continue
        d = rs[0].decision
        checks = {
            "decision": d.decision == e.get("coverage_decision"),
            "route": d.route == e.get("route"),
            "fraud_risk": d.fraud_risk == e.get("fraud_risk"),
            "citations": set(e.get("required_citations") or []) <= set(d.citations),
        }
        amount = expected_cents(e)
        if amount:
            checks["eligible_amount"] = d.eligible_amount_cents == amount[1]
        if len(rs) > 1:
            checks["unique_result"] = False
        if cid in dup_exp:
            checks["unique_expectation"] = False
        rows.append({"case": cid, "expected": e, "decision": d, "result": rs[0], "checks": checks, "pass": all(checks.values()),
                     "expected_cents": amount[1] if amount else None, "amount_key": amount[0] if amount else None, "note": ""})
    return rows


def all_pass(rows: list[dict]) -> bool:
    return bool(rows) and all(r["pass"] for r in rows)


def _cents(c) -> str:
    return "-" if c is None else f"{c / 100:.2f} EUR".replace(".00 EUR", " EUR")


def results_md(rows: list[dict], title: str = OFFICIAL_TITLE, command: str = OFFICIAL_COMMAND,
               detail: str = "`results/CLM-SYN-00X.decision.json`, `.evidence-store.json`, `results/traces/`") -> str:
    amounts = any(r.get("amount_key") for r in rows)
    lines = [
        f"# {title}",
        "",
        f"Généré par `{command}` (hors ligne, sans clé API).",
        "",
        "| Cas | Décision attendue / obtenue | Route attendue / obtenue | fraud_risk attendu / obtenu | Citations requises / obtenues | "
        + ("Montant éligible attendu / obtenu | " if amounts else "") + "Ligne | Statut |",
        "|---|---|---|---|---|" + ("---|" if amounts else "") + "---|---|",
    ]
    for row in rows:
        e, d = row["expected"] or {}, row["decision"]
        req = ", ".join(e.get("required_citations") or [])
        got = ", ".join(c for c in d.citations if c.startswith("C-")) if d else "-"
        cells = [row["case"], f"{e.get('coverage_decision', '-')} / {d.decision if d else '-'}",
                 f"{e.get('route', '-')} / {d.route if d else '-'}", f"{e.get('fraud_risk', '-')} / {d.fraud_risk if d else '-'}",
                 f"{req} / {got}"]
        if amounts:
            cells.append(f"{_cents(row.get('expected_cents')) if row.get('amount_key') else 'n/d'} / {_cents(d.eligible_amount_cents) if d else '-'}")
        cells += [d.precedence_row if d else "-", ("PASS" if row["pass"] else "FAIL") + (f" ({row['note']})" if row.get("note") else "")]
        lines.append("| " + " | ".join(cells) + " |")
    n = sum(r["pass"] for r in rows)
    verdict = f"**{n}/{len(rows)} PASS.**" if rows else "**0/0 : aucun cas évalué (échec).**"
    lines += ["", f"{verdict} Détail : {detail}.", ""]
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
    acceptance = valid / len(released) if released else None
    return {
        "n": n,
        "decision_accuracy": dec / n if n else None,
        "routing_accuracy": route / n if n else None,
        "fraud_risk_accuracy": (sum(risk) / len(risk)) if risk else None,
        "fraud_risk_scored": len(risk),
        "human_review_rate": sum(r.decision.route != "automatic" for r, _, _ in items) / n if n else None,
        "released_decisions": len(released),
        "validator_acceptance_rate": acceptance,
        "citation_validity": acceptance,  # kept for compatibility: same value, see metric_notes
        "expected_error_state_hit": f"{sum(err in r.decision.error_states for r, err in errs)}/{len(errs)}",
        "failures_per_step": dict(sorted(step_fail.items())),
        "latency_ms_mean": round(statistics.mean(lat), 3) if lat else 0,
        "latency_ms_p95": round(_p95(lat), 3),
        "cost_eur_total": 0.0,
    }


def _run_group(perturbations: list[Perturbation], prefix: str, workdir: Path) -> tuple[list[dict], list]:
    rows, items = [], []
    for p, folder, cid in build(workdir, config.REPO_ROOT / "data", perturbations, prefix):
        r = run_dataset(folder, tamper={cid: p.tamper} if p.tamper else None)[0]
        items.append((r, p.expected, p.expected_error))
        d = r.decision
        ok = d.decision == p.expected[0] and d.route == p.expected[1] and (p.expected[2] == "*" or d.fraud_risk == p.expected[2])
        ok = ok and (p.expected_error is None or p.expected_error in d.error_states)
        ok = ok and (p.expected_cents is None or d.eligible_amount_cents == p.expected_cents)
        obtained = f"{d.decision}/{d.route}/{d.fraud_risk}" + (f" {d.error_states}" if d.error_states else "")
        if p.expected_cents is not None:
            obtained += f" ; {d.eligible_amount_cents} cents"
        rows.append({"id": cid, "perturbation": p.name, "base": p.base, "clause": p.clause,
                     "expected": "/".join(p.expected) + (f" + {p.expected_error}" if p.expected_error else "")
                     + (f" ; {p.expected_cents} cents" if p.expected_cents is not None else ""),
                     "obtained": obtained, "row": d.precedence_row, "pass": ok, "notes": p.notes})
    return rows, items


def _blind(blind_dir: Path, clauses: set[str]) -> dict:
    first = json.loads(config.BLIND_FIRST_RUN.read_text(encoding="utf-8")) if config.BLIND_FIRST_RUN.is_file() else None
    results = run_dataset(blind_dir)
    rows = official_rows(results, blind_dir / "expected-results.json")
    items = [(row["result"], (row["expected"]["coverage_decision"], row["expected"]["route"], row["expected"]["fraud_risk"]), None)
             for row in rows if row["result"] is not None and row["expected"] is not None]
    cases = [{"case": row["case"], "pass": row["pass"], "checks": row["checks"], "note": row["note"],
              "expected": "/".join(str(row["expected"].get(k)) for k in ("coverage_decision", "route", "fraud_risk")) if row["expected"] else None,
              "obtained": f"{row['decision'].decision}/{row['decision'].route}/{row['decision'].fraud_risk}" if row["decision"] else None,
              "row": row["decision"].precedence_row if row["decision"] else None,
              "expected_cents": row.get("expected_cents"), "obtained_cents": row["decision"].eligible_amount_cents if row["decision"] else None,
              "error_states": row["decision"].error_states if row["decision"] else None} for row in rows]
    rerun = {"status": "post-disclosure regression (not blind)", "pass": f"{sum(r['pass'] for r in rows)}/{len(rows)}",
             "amount_checked": sum(1 for r in rows if r.get("amount_key")), **metrics(items, clauses), "cases": cases}
    return {"first_run": first, "post_disclosure_rerun": rerun,
            "results_md": results_md(rows, "Jeu C - repassage post-divulgation (pas une mesure aveugle)",
                                     "python -m vericlaim eval", "`results/eval/metrics.json` (clé `blind_c`)")}


def run_eval(dataset: Path, out: Path, blind_dir: Path | None = None) -> dict:
    clauses = set(load_clauses())
    dataset = Path(dataset)
    official = run_dataset(dataset)
    rows_a = official_rows(official, dataset / "expected-results.json")
    set_a = [(row["result"], (row["expected"]["coverage_decision"], row["expected"]["route"], row["expected"]["fraud_risk"]), None)
             for row in rows_a if row["result"] is not None and row["expected"] is not None]
    req_hit = sum(row["checks"].get("citations", False) for row in rows_a)
    with tempfile.TemporaryDirectory() as tmp:
        pert_rows, set_p = _run_group(PERTURBATIONS, "P", Path(tmp) / "b")
        probe_rows, set_q = _run_group(AUDIT_PROBES, "A", Path(tmp) / "audit")
    blind_dir = config.BLIND_SET if blind_dir is None else Path(blind_dir)
    blind = _blind(blind_dir, clauses) if (blind_dir / "claims.json").is_file() else None
    report = {
        "official": {**metrics(set_a, clauses), "required_citations_hit": f"{req_hit}/{len(rows_a)}",
                     "pass": f"{sum(r['pass'] for r in rows_a)}/{len(rows_a)}"},
        "perturbations": {**metrics(set_p, clauses), "pass": f"{sum(r['pass'] for r in pert_rows)}/{len(pert_rows)}"},
        "perturbation_cases": pert_rows,
        "audit_probes": {**metrics(set_q, clauses), "pass": f"{sum(r['pass'] for r in probe_rows)}/{len(probe_rows)}"},
        "audit_probe_cases": probe_rows,
        "blind_c": {k: v for k, v in blind.items() if k != "results_md"} if blind else None,
        "ok": all_pass(rows_a) and bool(pert_rows) and all(r["pass"] for r in pert_rows)
              and bool(probe_rows) and all(r["pass"] for r in probe_rows),
        "metric_notes": {
            "validator_acceptance_rate": "Share of released decisions (row V excluded) that the internal validator accepts on "
                                         "a second pass. Same validator as the pipeline: NOT an independent semantic check of "
                                         "each citation. 'citation_validity' is the former name of the same value.",
            "fraud_risk_accuracy": "Computed on fraud_risk_scored cases only: '*' (tampered decisions) is not scored.",
            "routing": "Synthetic labels: rule conformance, not real fraud-detection performance.",
            "latency": "Per-claim pipeline time measured inside run_claim (contract loading, intake and serialization excluded).",
            "cost": "0 EUR of external API cost per dossier (offline backend); machine and development time excluded.",
            "ok": "True when every case of A, B and the audit probes matches its expectation (gates the CLI exit code). "
                  "Set C is reported, not gated.",
        },
        "notes": "Offline deterministic backend: no API call, cost 0 EUR. Latency measured on this machine.",
    }
    _dump(out / "eval" / "metrics.json", report)
    _write(out / "eval" / "EVAL.md", eval_md(report, blind["results_md"] if blind else None))
    return report


def _pct(x) -> str:
    return "n/a" if x is None else f"{100 * x:.1f} %"


def _case_table(cases: list[dict]) -> list[str]:
    L = ["| Id | Cas | Clause | Attendu | Obtenu | Ligne | Statut |", "|---|---|---|---|---|---|---|"]
    for r in cases:
        L.append(f"| {r['id']} | {r['perturbation']} | {r['clause']} | {r['expected']} | {r['obtained']} | {r['row']} | {'PASS' if r['pass'] else 'FAIL'} |")
    return L


def eval_md(rep: dict, blind_md: str | None = None) -> str:
    a, p, q = rep["official"], rep["perturbations"], rep["audit_probes"]
    L = ["# Évaluation", "", "Généré par `python -m vericlaim eval`. Backend hors ligne, déterministe.", "",
         "| Métrique | Cas officiels (A) | Perturbations développeur (B) | Sondes de l'audit |", "|---|---|---|---|"]
    for key, label in [("n", "Dossiers"), ("decision_accuracy", "Exactitude décision"), ("routing_accuracy", "Exactitude routage"),
                       ("fraud_risk_accuracy", "Exactitude fraud_risk (cas notés)"), ("fraud_risk_scored", "Cas notés pour fraud_risk"),
                       ("human_review_rate", "Taux de revue humaine"),
                       ("validator_acceptance_rate", "Décisions publiées acceptées par le validateur interne"),
                       ("released_decisions", "Décisions publiées (hors ligne V)"),
                       ("expected_error_state_hit", "États d'erreur attendus obtenus"), ("latency_ms_mean", "Latence moyenne (ms)"),
                       ("latency_ms_p95", "Latence p95 (ms)"), ("cost_eur_total", "Coût API externe (EUR)")]:
        vals = [g.get(key) for g in (a, p, q)]
        if key.endswith(("accuracy", "rate")):
            vals = [_pct(v) for v in vals]
        L.append(f"| {label} | " + " | ".join(str(v) for v in vals) + " |")
    L += [f"| Citations requises présentes | {a['required_citations_hit']} | - | - |",
          f"| Cas conformes | {a['pass']} | {p['pass']} | {q['pass']} |", "",
          "Le taux d'acceptation du validateur est un second passage du **même** validateur sur les décisions publiées "
          "(ancien nom : « validité des citations ») : ce n'est pas une vérification sémantique indépendante de chaque citation.",
          "", "## Échecs / signalements par étape", "",
          f"- Officiels : {a['failures_per_step'] or 'aucun'}", f"- Perturbations : {p['failures_per_step'] or 'aucun'}",
          f"- Sondes de l'audit : {q['failures_per_step'] or 'aucun'}", "",
          "Un « signalement » est une pièce non exploitable (low_quality, invalid_input, extraction_failed) ou un rejet du validateur ; "
          "le pipeline termine toujours avec une décision.", "",
          "## Perturbations développeur (B)", ""]
    L += _case_table(rep["perturbation_cases"])
    L += ["", "Les attendus sont dérivés de la clause exercée, définis après le gel des règles, par l'équipe qui a écrit le code. "
          "Les échecs éventuels sont rapportés tels quels.", "",
          "## Sondes de l'audit indépendant (ChatGPT Work, commit audité 2015bf4)", "",
          "Entrées et attendus repris de l'audit (section 5), écrits par l'auditeur avant exécution. Ce sont des tests de régression "
          "ajoutés après l'audit : ils montrent que les défauts signalés sont corrigés, pas une précision globale.", ""]
    L += _case_table(rep["audit_probe_cases"])
    blind = rep.get("blind_c")
    L += ["", "## Jeu C (`eval/blind/`, écrit par Claude dans une conversation séparée)", ""]
    if not blind:
        L += ["Absent de ce dépôt : non évalué.", ""]
    else:
        first, rerun = blind.get("first_run") or {}, blind["post_disclosure_rerun"]
        L += ["| Passage | Code | Statut | Score |", "|---|---|---|---|",
              f"| Premier passage (préservé, non modifié) | {first.get('commit', '?')[:7]} | aveugle | {first.get('score', '?')} |",
              f"| Repassage après corrections | commit courant | post-divulgation : régression, pas une mesure aveugle | {rerun['pass']} |",
              "",
              "Le premier passage est conservé dans `eval/baseline/` (reproduit par le code de 2015bf4 lui-même) et dans "
              "`eval/blind/FIRST_RUN_RESULTS.md`. Le repassage applique une comptabilité stricte (chaque cas attendu, "
              f"montant éligible vérifié quand l'attendu le donne : {rerun['amount_checked']} cas).", ""]
        if blind_md:
            L += blind_md.splitlines()[2:]
    return "\n".join(L) + "\n"
