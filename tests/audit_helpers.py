"""Shared helpers for the audit regression tests (ChatGPT Work audit of commit 2015bf4).

Each test builds a renamed synthetic dossier from fresh copies of the kit data, as the audit did.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from conftest import DATA, SYN
from vericlaim.orchestrator import run_dataset

QUOTE = "../sample-claim/repair-estimate.txt"
IMAGE = "../sample-claim/damage-left-side.svg"


def claim001() -> dict:
    c = json.loads((SYN / "claims.json").read_text(encoding="utf-8"))[0]
    c["claim_id"] = "AUDIT-A"
    return c


def policy001() -> dict:
    return json.loads((SYN / "policies.json").read_text(encoding="utf-8"))[0]


def make_kit(tmp_path: Path) -> Path:
    shutil.copytree(DATA, tmp_path / "data", ignore=shutil.ignore_patterns("vehide"))
    return tmp_path / "data"


def quote_text(kit: Path) -> str:
    return (kit / "sample-claim" / "repair-estimate.txt").read_text(encoding="utf-8")


def write_quote(kit: Path, name: str, text: str) -> str:
    (kit / "sample-claim" / name).write_text(text, encoding="utf-8")
    return f"../sample-claim/{name}"


def run(kit: Path, claims, policies: list | None = None, folder: str = "case"):
    f = kit / folder
    f.mkdir(exist_ok=True)
    (f / "claims.json").write_text(json.dumps(claims if isinstance(claims, list) else [claims]), encoding="utf-8")
    (f / "policies.json").write_text(json.dumps(policies if policies is not None else [policy001()]), encoding="utf-8")
    return run_dataset(f)


def one(kit: Path, claim: dict, policy: dict | None = None):
    [r] = run(kit, claim, [policy] if policy is not None else None)
    return r


def no_payment(d) -> bool:
    return d.decision != "covered" and d.route != "automatic" and d.eligible_amount_cents is None
