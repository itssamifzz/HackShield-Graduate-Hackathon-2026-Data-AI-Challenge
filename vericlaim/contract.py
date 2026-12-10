"""Parse the contract markdown by '## Clause C-NN - Title' into contract evidence."""

from __future__ import annotations

import re
from pathlib import Path

from . import config
from .schemas import Evidence

_HEAD = re.compile(r"^##\s+Clause\s+(C-\d{2})\s*[-–—]\s*(.+?)\s*$", re.M)


def parse_clauses(text: str) -> dict[str, dict[str, str]]:
    heads = list(_HEAD.finditer(text))
    out = {}
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        out[m.group(1)] = {"title": m.group(2), "text": text[m.end():end].strip()}
    return out


def load_clauses(path: Path | None = None) -> dict[str, dict[str, str]]:
    return parse_clauses(Path(path or config.DEFAULT_CONTRACT).read_text(encoding="utf-8"))


def clause_evidence(clauses: dict[str, dict[str, str]], source_name: str) -> list[Evidence]:
    return [
        Evidence(
            evidence_id=f"ev-contract-{cid.lower()}", source_type="contract", source_ref=f"{source_name}#{cid}",
            claim=f"Clause {cid} - {c['title']} : {c['text']}", confidence=config.CONF_CONTRACT,
            attributes={"clause_id": cid, "title": c["title"], "text": c["text"],
                        "provenance": {"method": "contract-index", "location": f"## Clause {cid}"}},
        )
        for cid, c in sorted(clauses.items())
    ]
