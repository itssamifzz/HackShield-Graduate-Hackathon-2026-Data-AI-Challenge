"""Deterministic pipeline: intake -> specialists (thread pool) -> store -> arbiter -> validator.

Every step is timed and its failure recorded in the trace; the pipeline always finishes with
a Decision. A deterministic step is never retried. A claim whose processing crashes becomes a
row-0 decision on its own: the other claims of the batch are still processed.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import arbiter, config, contract
from .intake import load_dataset
from .schemas import ClaimDossier, Consistency, Decision, Evidence, EvidenceStore, Fraud
from .specialists import document, form, image, policy
from .store import build_store
from .validator import fail_closed, validate

SPECIALISTS = {"form": form.run, "policy": policy.run, "document": document.run, "image": image.run}


@dataclass
class ClaimResult:
    dossier: ClaimDossier
    store: EvidenceStore
    decision: Decision
    validation_errors: list[str] = field(default_factory=list)
    trace: dict = field(default_factory=dict)


def _timed(trace: list, step: str, fn: Callable, *args):
    t0 = time.perf_counter()
    try:
        out = fn(*args)
        trace.append({"step": step, "ms": round((time.perf_counter() - t0) * 1000, 3), "ok": True})
        return out, None
    except Exception as exc:  # recorded, never retried
        trace.append({"step": step, "ms": round((time.perf_counter() - t0) * 1000, 3), "ok": False,
                      "error": f"{type(exc).__name__}: {exc}"[:300]})
        return None, exc


def _fallback_store(d: ClaimDossier, reason: str) -> EvidenceStore:
    return EvidenceStore(claim_id=d.claim_id, evidences=[Evidence(
        evidence_id="ev-dossier-intake-errors", source_type="form", source_ref=d.claim_file,
        claim=f"Le dossier n'a pas pu être assemblé : {reason}.", confidence=1.0,
        attributes={"errors": [reason], "provenance": {"method": "form", "location": "store"}})],
        fraud=Fraud(score=0.0), consistency=Consistency(status="ambiguous", issues=[reason]))


def run_claim(d: ClaimDossier, clauses: dict, contract_name: str,
              tamper: Callable[[Decision], Decision] | None = None,
              extra_evidence: Callable[[ClaimDossier], list[Evidence]] | None = None) -> ClaimResult:
    t_start = time.perf_counter()
    steps: list[dict] = []
    evidences: list[Evidence] = []
    issues: list[dict] = []
    sub: dict[str, list] = {name: [] for name in SPECIALISTS}
    with ThreadPoolExecutor(max_workers=len(SPECIALISTS)) as pool:
        futures = {name: pool.submit(_timed, sub[name], name, fn, d) for name, fn in SPECIALISTS.items()}
        for name, fut in futures.items():
            out, exc = fut.result()
            step = sub[name][0]
            if exc is not None:
                issues.append({"ref": name, "error_state": "extraction_failed", "detail": f"spécialiste en échec ({type(exc).__name__})"})
            else:
                evidences += out[0]
                issues += out[1]
                step["issues"] = [i["error_state"] for i in out[1]]
            steps.append(step)
    evidences += contract.clause_evidence(clauses, contract_name)
    if extra_evidence:
        evidences += extra_evidence(d)
    store, exc = _timed(steps, "store", build_store, d, evidences, issues)
    if exc is not None:
        store = _fallback_store(d, f"{type(exc).__name__}: {str(exc).splitlines()[0][:200]}")
    decision, exc = _timed(steps, "arbiter", arbiter.decide, store)
    if exc is not None:
        store = _fallback_store(d, f"arbitre en échec : {type(exc).__name__}")
        decision = arbiter.decide(store)
    if tamper:
        decision = tamper(decision)
    errors, _ = _timed(steps, "validator", validate, decision, store, set(clauses))
    errors = errors if errors is not None else ["validator crashed"]
    if errors:
        decision = fail_closed(decision, errors)
    if d.intake_errors:
        steps.insert(0, {"step": "intake", "ok": False, "issues": ["invalid_input"], "error": " ; ".join(d.intake_errors)})
    trace = {"claim_id": d.claim_id, "steps": steps, "validation_errors": errors,
             "total_ms": round((time.perf_counter() - t_start) * 1000, 3), "cost_eur": 0.0, "backend": "offline"}
    return ClaimResult(dossier=d, store=store, decision=decision, validation_errors=errors, trace=trace)


def run_dataset(folder: Path, allowed_root: Path | None = None, contract_path: Path | None = None,
                tamper: dict[str, Callable] | None = None, extra_evidence: dict[str, Callable] | None = None) -> list[ClaimResult]:
    folder = Path(folder)
    if contract_path is None:
        local = sorted((folder / "contracts").glob("*.md")) if (folder / "contracts").is_dir() else []
        contract_path = local[0] if local else config.DEFAULT_CONTRACT
    clauses = contract.load_clauses(contract_path)
    t0 = time.perf_counter()
    dossiers = load_dataset(folder, allowed_root)
    intake_ms = round((time.perf_counter() - t0) * 1000, 3)
    results = []
    for d in dossiers:
        try:
            r = run_claim(d, clauses, Path(contract_path).name,
                          tamper=(tamper or {}).get(d.claim_id), extra_evidence=(extra_evidence or {}).get(d.claim_id))
        except Exception as exc:  # isolate the claim, keep the batch
            r = _crashed(d, clauses, f"{type(exc).__name__}: {str(exc).splitlines()[0][:200] if str(exc) else ''}")
        r.trace["intake_ms_dataset"] = intake_ms
        results.append(r)
    return results


def _crashed(d: ClaimDossier, clauses: dict, reason: str) -> ClaimResult:
    store = _fallback_store(d, f"traitement interrompu ({reason})")
    decision = arbiter.decide(store)
    errors = validate(decision, store, set(clauses))
    if errors:
        decision = fail_closed(decision, errors)
    trace = {"claim_id": d.claim_id, "steps": [{"step": "pipeline", "ok": False, "error": reason}],
             "validation_errors": errors, "total_ms": 0.0, "cost_eur": 0.0, "backend": "offline"}
    return ClaimResult(dossier=d, store=store, decision=decision, validation_errors=errors, trace=trace)
