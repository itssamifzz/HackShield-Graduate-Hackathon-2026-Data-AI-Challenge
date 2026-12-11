"""Reproduce the FIRST run on set C with the code of commit 2015bf4 (the blind run, 10/11).

The first run is the only blind measurement of set C. It is preserved here, produced by the
2015bf4 code itself, so that later post-disclosure reruns can never overwrite it:

    python eval/reproduce_first_run.py            # writes eval/baseline/blind-c-first-run-2015bf4.{json,md}

It checks out 2015bf4 in a temporary git worktree, runs its own CLI on eval/blind/ and records
its own RESULTS table verbatim. Nothing under eval/blind/ is modified.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

COMMIT = "2015bf492d44a66047c98414f24670ca70d21819"
REPO = Path(__file__).resolve().parents[1]
BLIND = REPO / "eval" / "blind"
OUT = REPO / "eval" / "baseline"


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        wt = Path(tmp) / "wt"
        subprocess.run(["git", "worktree", "add", "--detach", str(wt), COMMIT], cwd=REPO, check=True, capture_output=True)
        try:
            proc = subprocess.run([sys.executable, "-m", "vericlaim", "run", str(BLIND), "--out", str(Path(tmp) / "out")],
                                  cwd=wt, capture_output=True, text=True, encoding="utf-8")
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", str(wt)], cwd=REPO, check=False, capture_output=True)
    stdout = proc.stdout.replace("\r\n", "\n")
    cases = []
    for line in stdout.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 7 and cells[6] in ("PASS", "FAIL"):
            cases.append({"case": cells[0], "decision": cells[1], "route": cells[2], "fraud_risk": cells[3],
                          "citations": cells[4], "row": cells[5], "status": cells[6]})
    m = re.search(r"\*\*(\d+)/(\d+) PASS\.\*\*", stdout)
    record = {
        "commit": COMMIT,
        "status": "blind first run: the only blind measurement of set C (written by Claude in a separate conversation)",
        "command": "python -m vericlaim run eval/blind --out <tmp>  (code of commit 2015bf4)",
        "score": f"{m.group(1)}/{m.group(2)}" if m else None,
        "exit_code": proc.returncode,
        "scoring": "2015bf4 scorer: decision, route, fraud_risk and required citations (no amount check)",
        "cases": cases,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "blind-c-first-run-2015bf4.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n",
                                                        encoding="utf-8", newline="\n")
    (OUT / "blind-c-first-run-2015bf4.md").write_text(
        f"# Jeu C - premier passage (aveugle), code du commit {COMMIT[:7]}\n\n"
        "Sortie brute de `python -m vericlaim run eval/blind` exécuté avec le code de 2015bf4 "
        "(reproduite par `eval/reproduce_first_run.py`). Préservée telle quelle : un repassage ultérieur "
        "est un résultat de régression post-divulgation, jamais une mesure aveugle.\n\n```text\n" + stdout.strip() + "\n```\n",
        encoding="utf-8", newline="\n")
    print(f"first run at {COMMIT[:7]}: {record['score']} (exit {proc.returncode})")
    return 0 if record["score"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
