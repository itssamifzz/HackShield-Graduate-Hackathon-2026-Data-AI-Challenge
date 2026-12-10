"""Sprint 1 step 4a: the arbiter decides from the EvidenceStore alone."""

import ast
import builtins
import io
import shutil
from pathlib import Path

import pytest

from conftest import DATA, ROOT
from vericlaim import arbiter
from vericlaim.orchestrator import run_dataset
from vericlaim.schemas import EvidenceStore


def test_arbiter_source_has_no_file_io():
    tree = ast.parse((ROOT / "vericlaim" / "arbiter.py").read_text(encoding="utf-8"))
    banned = {"open", "read_text", "read_bytes", "load", "loads", "Path", "listdir", "scandir", "iterdir", "glob"}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & banned, names & banned
    imports = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    imports |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not imports & {"json", "pathlib", "os", "io", "shutil", "orchestrator", "intake"}


def test_same_decision_with_raw_dossier_deleted_and_io_blocked(tmp_path, monkeypatch):
    copy = tmp_path / "data"
    shutil.copytree(DATA, copy)
    results = run_dataset(copy / "synthetic-dataset")
    before = {r.decision.claim_id: r.decision.model_dump() for r in results}
    stores = [EvidenceStore.model_validate(r.store.model_dump()) for r in results]
    shutil.rmtree(copy)  # raw dossier gone

    def boom(*a, **k):
        raise AssertionError("arbiter touched the file system")

    monkeypatch.setattr(builtins, "open", boom)
    monkeypatch.setattr(io, "open", boom)
    monkeypatch.setattr(Path, "read_text", boom)
    monkeypatch.setattr(Path, "read_bytes", boom)
    monkeypatch.setattr(Path, "open", boom)
    for s in stores:
        assert arbiter.decide(s).model_dump() == before[s.claim_id]


def test_claim_id_does_not_drive_the_outcome(official_results):
    s = official_results["CLM-SYN-003"].store.model_copy(update={"claim_id": "CLM-SYN-001"})
    assert arbiter.decide(s).route == "fraud_review"
