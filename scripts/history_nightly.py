"""Private bounded overnight extraction and MLX drafting."""

import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

BASE = Path.home() / "South County Agenda Archive" / "nightly"
REPO = Path(__file__).resolve().parents[1]
AI = Path.home() / ".sca/local-ai/.venv/bin/python"


def run(extract_limit=120, draft_limit=160):
    os.umask(0o077)
    BASE.mkdir(exist_ok=True, parents=True)
    with (BASE / "lock").open("a") as lock, TemporaryDirectory(dir=BASE) as temp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        source = Path(temp) / "input.json"
        output = Path(temp) / "review.jsonl"
        if extract_limit:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "sca.history_text",
                    "--limit",
                    str(extract_limit),
                    "--workers",
                    "3",
                ],
                cwd=REPO,
                timeout=1800,
                check=True,
            )
        prepare = [sys.executable, "-m", "sca.history_review"]
        subprocess.run(prepare, cwd=REPO, timeout=300, check=True)
        subprocess.run(
            [AI, "scripts/north_mlx.py", str(draft_limit)],
            cwd=REPO,
            timeout=900,
            check=True,
        )
        subprocess.run(prepare, cwd=REPO, timeout=300, check=True)
        with source.open("w") as f:
            subprocess.run(
                [sys.executable, "-m", "sca.history_drafts"],
                stdout=f,
                cwd=REPO,
                timeout=300,
                check=True,
            )
        with output.open("w") as f:
            subprocess.run(
                [
                    sys.executable,
                    "scripts/local_history_ai.py",
                    source,
                    "--limit",
                    str(draft_limit),
                    "--cache",
                    BASE / "cache",
                ],
                stdout=f,
                cwd=REPO,
                timeout=900,
                check=True,
            )
        rows = [json.loads(line) for line in output.read_text().splitlines()]
        print(
            json.dumps(
                {
                    "eligible": len(json.loads(source.read_text())),
                    "review": len(rows),
                    "flagged": sum(bool(r["flags"]) for r in rows),
                }
            )
        )
        output.replace(BASE / "review.jsonl")


if __name__ == "__main__":
    run()
