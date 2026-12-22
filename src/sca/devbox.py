"""Remote parallel dev-box utilities: worktree plans, 18-core CI/fuzzing, and status summaries (#228).

Turns the always-on Mac Studio into a parallel verification and multi-worktree
development runner reachable over T3 Connect or Tailscale.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import random
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from pdfplumber.utils.exceptions import PdfminerException

from sca import developments, events, extraction
from sca.sources import clerk, docx, pdf

EASTERN = ZoneInfo("America/New_York")
DEFAULT_MAX_PARALLEL = 4
DEFAULT_REVIEWER_MODEL = "gpt-6.3-astra"


def default_state_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return base / "southcounty-agenda" / "devbox"


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return cleaned[:32] or "task"


def build_worktree_plan(
    issues: list[dict],
    *,
    base_ref: str = "origin/main",
    max_parallel: int = DEFAULT_MAX_PARALLEL,
    reviewer_model: str = DEFAULT_REVIEWER_MODEL,
) -> dict:
    """Build an isolated per-issue worktree + independent review execution plan."""
    if max_parallel < 1:
        raise ValueError("max_parallel must be at least 1")
    planned: list[dict] = []
    seen_branches: set[str] = set()
    for item in issues:
        num = item.get("number")
        title = str(item.get("title") or "").strip()
        if not num or not title:
            raise ValueError("Each issue entry needs a non-empty number and title")
        branch = f"issue-{num}-{_slug(title)}"
        if branch in seen_branches:
            raise ValueError(f"Duplicate planned branch: {branch}")
        seen_branches.add(branch)
        planned.append(
            {
                "issue": int(num),
                "title": title,
                "branch": branch,
                "base_ref": base_ref,
                "isolation": "worktree",
                "independent_reviewer": reviewer_model,
            }
        )
    waves = [
        planned[i : i + max_parallel] for i in range(0, len(planned), max_parallel)
    ]
    return {
        "base_ref": base_ref,
        "max_parallel": max_parallel,
        "total_issues": len(planned),
        "waves": waves,
    }


def list_merged_worktrees(
    repo_root: Path = Path("."), *, base_branch: str = "main", runner=subprocess.run
) -> list[dict]:
    """Identify clean secondary git worktrees whose branches are merged into `base_branch`."""
    wt_proc = runner(
        ["git", "worktree", "list", "--porcelain"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if wt_proc.returncode != 0:
        raise ValueError(f"git worktree list failed: {wt_proc.stderr.strip()}")
    merged_proc = runner(
        ["git", "branch", "--merged", base_branch, "--format=%(refname:short)"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if merged_proc.returncode != 0:
        raise ValueError(f"git branch --merged failed: {merged_proc.stderr.strip()}")
    merged = {line.strip() for line in merged_proc.stdout.splitlines() if line.strip()}

    entries: list[dict] = []
    current: dict[str, str] = {}
    for raw in wt_proc.stdout.splitlines() + [""]:
        line = raw.strip()
        if not line:
            if current.get("worktree"):
                entries.append(current)
            current = {}
            continue
        key, _, val = line.partition(" ")
        current[key] = val.strip()

    root_resolved = str(repo_root.resolve())
    removable: list[dict] = []
    for entry in entries:
        wt_path = entry["worktree"]
        branch_ref = entry.get("branch", "")
        branch = branch_ref.removeprefix("refs/heads/")
        if (
            not branch
            or branch == base_branch
            or str(Path(wt_path).resolve()) == root_resolved
        ):
            continue
        if branch not in merged:
            continue
        st = runner(
            ["git", "status", "--porcelain"],
            cwd=wt_path,
            capture_output=True,
            text=True,
            check=False,
        )
        clean = st.returncode == 0 and not st.stdout.strip()
        removable.append({"worktree": wt_path, "branch": branch, "clean": clean})
    return removable


def fuzz_parsers(*, seed: int = 42, iterations: int = 120) -> dict:
    """Deterministically fuzz PDF, DOCX, HTML, ICS, splitter, and ID parsers.

    Verifies parsers only raise expected validation errors (ValueError, TypeError)
    and never leak unhandled crashes.
    """
    rng = random.Random(seed)
    alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 \n\t$.,:-/()[]{}\x00\ufffd"
    meeting = {"date": "2026-12-21", "time": "19:00", "body": "Town Council"}

    crashes: list[str] = []
    checks = 0
    t0 = time.perf_counter()

    samples: list[bytes] = [
        b"",
        b"%PDF-1.4\n%%EOF",
        b"PK\x03\x04corrupt-zip",
        b"<html><body><p>December 21, 2026 7:00 PM</p></body></html>",
        b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Test\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n",
    ]
    for _ in range(iterations):
        length = rng.randint(0, 400)
        text = "".join(rng.choice(alphabet) for _ in range(length))
        prefix = rng.choice(
            [b"", b"%PDF-1.4\n", b"PK\x03\x04", b"<html>", b"BEGIN:VCALENDAR\n"]
        )
        samples.append(prefix + text.encode("utf-8", errors="ignore"))

    def run_case(label: str, fn) -> None:
        nonlocal checks
        checks += 1
        try:
            fn()
        except (ValueError, TypeError, PdfminerException):
            pass
        except Exception as exc:  # noqa: BLE001 - fuzz harness intentionally catches unexpected crashes
            crashes.append(f"{label}: {type(exc).__name__}: {exc}")

    for idx, raw in enumerate(samples):
        text_sample = raw.decode("utf-8", errors="ignore")
        run_case(f"pdf[{idx}]", lambda r=raw: pdf.extract(r, meeting))
        run_case(f"docx[{idx}]", lambda r=raw: docx.extract(r, meeting))
        run_case(f"clerk[{idx}]", lambda r=raw: clerk.extract(r, meeting))
        run_case(
            f"split[{idx}]", lambda t=text_sample: extraction.split_items(t, meeting)
        )
        run_case(f"ics[{idx}]", lambda t=text_sample: events.parse_ics(t))
        run_case(f"dev_id[{idx}]", lambda t=text_sample: developments.extract_id(t))

    return {
        "seed": seed,
        "samples": len(samples),
        "checks": checks,
        "crashes": crashes,
        "ok": not crashes,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def _shard_files(files: list[Path], buckets: int) -> list[list[str]]:
    groups: list[list[str]] = [[] for _ in range(max(1, min(buckets, len(files))))]
    for idx, path in enumerate(sorted(files)):
        groups[idx % len(groups)].append(str(path))
    return [g for g in groups if g]


def run_parallel_ci(
    *,
    repo_root: Path = Path("."),
    workers: int | None = None,
) -> dict:
    """Run ruff, Node tests, and sharded pytest suites concurrently across CPU cores."""
    t0 = time.perf_counter()
    cpu = os.cpu_count() or 4
    shard_count = max(1, min(workers or min(cpu, 8), 18))
    test_files = sorted((repo_root / "tests").glob("test_*.py"))
    shards = _shard_files(test_files, shard_count)

    jobs: list[tuple[str, list[str]]] = [
        ("ruff-check", [sys.executable, "-m", "ruff", "check", "."]),
        ("ruff-format", [sys.executable, "-m", "ruff", "format", "--check", "."]),
    ]
    mjs_files = sorted(str(p) for p in (repo_root / "tests").glob("*.test.mjs"))
    if mjs_files:
        jobs.append(("node-test", ["node", "--test", *mjs_files]))
    for idx, shard in enumerate(shards, start=1):
        jobs.append(
            (f"pytest-shard-{idx}", [sys.executable, "-m", "pytest", "-q", *shard])
        )

    results: list[dict] = []

    def run_job(name: str, cmd: list[str]) -> dict:
        start = time.perf_counter()
        proc = subprocess.run(
            cmd, cwd=repo_root, capture_output=True, text=True, check=False
        )
        return {
            "name": name,
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "elapsed_ms": round((time.perf_counter() - start) * 1000, 1),
            "tail": (proc.stdout + "\n" + proc.stderr).strip().splitlines()[-3:],
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futs = [pool.submit(run_job, name, cmd) for name, cmd in jobs]
        for fut in futs:
            results.append(fut.result())

    results.sort(key=lambda r: r["name"])
    return {
        "ok": all(r["ok"] for r in results),
        "cpu_count": cpu,
        "pytest_shards": len(shards),
        "wall_ms": round((time.perf_counter() - t0) * 1000, 1),
        "jobs": results,
    }


def compare_baseline(
    metrics: dict[str, float],
    *,
    baseline_path: Path | None = None,
    max_regression_pct: float = 25.0,
    update_baseline: bool = False,
) -> dict:
    """Compare timing metrics (ms) against a saved baseline and flag regressions."""
    target = baseline_path or (default_state_dir() / "baseline.json")
    previous = json.loads(target.read_text()) if target.exists() else {}
    regressions: list[str] = []
    deltas: dict[str, dict] = {}
    for key, value in sorted(metrics.items()):
        old = previous.get(key)
        pct = round(100.0 * (value - old) / old, 1) if old and old > 0 else None
        deltas[key] = {"current_ms": value, "baseline_ms": old, "delta_pct": pct}
        if pct is not None and pct > max_regression_pct:
            regressions.append(f"{key}: {old:.1f}ms -> {value:.1f}ms (+{pct}%)")
    if update_baseline or not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": not regressions,
        "baseline_path": str(target),
        "deltas": deltas,
        "regressions": regressions,
    }


def format_remote_summary(tasks: list[dict], *, run_id: str | None = None) -> str:
    """Render a compact mobile-friendly status board for phone/laptop T3 Connect sessions."""
    stamp = datetime.now(EASTERN).strftime("%Y-%m-%d %H:%M %Z")
    done = sum(1 for t in tasks if t.get("status") in ("merged", "done"))
    blocked = sum(1 for t in tasks if t.get("status") in ("blocked", "failed"))
    header = (
        f"### Dev-box run{f' `{run_id}`' if run_id else ''} · {done}/{len(tasks)} done"
    )
    if blocked:
        header += f" · {blocked} blocked"
    lines = [
        header,
        f"Updated {stamp}.",
        "",
        "| Task | Branch | PR | Checks | Status |",
        "| --- | --- | --- | --- | --- |",
    ]
    for task in tasks:
        pr = task.get("pr_url") or "—"
        lines.append(
            f"| {task.get('title', 'Untitled')} | `{task.get('branch', '—')}` | "
            f"{pr} | {task.get('checks', '—')} | {task.get('status', 'pending')} |"
        )
    blockers = [
        f"- **{t.get('title')}**: {t['blocker']}" for t in tasks if t.get("blocker")
    ]
    if blockers:
        lines += ["", "**Open decisions / blockers:**", *blockers]
    return "\n".join(lines) + "\n"


def save_run_state(
    run_id: str, tasks: list[dict], *, state_dir: Path | None = None
) -> Path:
    """Persist run progress outside git so server restarts never lose worktree state."""
    root = (state_dir or default_state_dir()) / "runs"
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{_slug(run_id)}.json"
    payload = {
        "run_id": run_id,
        "updated_at": datetime.now(EASTERN).replace(microsecond=0).isoformat(),
        "tasks": tasks,
        "summary_md": format_remote_summary(tasks, run_id=run_id),
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    ci = sub.add_parser("ci", help="Run parallel ruff, Node tests, and sharded pytest")
    ci.add_argument("--workers", type=int)

    fz = sub.add_parser("fuzz", help="Run deterministic parser fuzzing sweep")
    fz.add_argument("--seed", type=int, default=42)
    fz.add_argument("--iterations", type=int, default=120)

    wt = sub.add_parser(
        "merged-worktrees", help="List clean merged secondary worktrees"
    )
    wt.add_argument("--base", default="main")

    args = parser.parse_args(argv)
    if args.command == "ci":
        res = run_parallel_ci(workers=args.workers)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if args.command == "fuzz":
        res = fuzz_parsers(seed=args.seed, iterations=args.iterations)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if args.command == "merged-worktrees":
        print(json.dumps(list_merged_worktrees(base_branch=args.base), indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
