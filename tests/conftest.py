import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SYN = DATA / "synthetic-dataset"
OFFICIAL_SCHEMA = json.loads((ROOT / "contracts" / "evidence-store.schema.json").read_text(encoding="utf-8"))
EXPECTED = {r["claim_id"]: r for r in json.loads((SYN / "expected-results.json").read_text(encoding="utf-8"))}


@pytest.fixture(scope="session")
def official_results():
    from vericlaim.orchestrator import run_dataset

    return {r.decision.claim_id: r for r in run_dataset(SYN)}
