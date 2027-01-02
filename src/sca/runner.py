"""Local queue inspector, draft validator and PR submitter for the Mac Studio (#221).

Queue and draft checks read saved files without making model calls so scheduled
local tasks can exit immediately when no work is pending. Only `submit-pr` and
`status` contact GitHub. `status` does so only when council or recap work is
queued, to leave out work that an open PR already holds.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

from sca import midweek, panel, summaries, video_context

EASTERN = ZoneInfo("America/New_York")
DEFAULT_DRAFTER = "claude-opus-5-6"
RECAP_REVIEWER = "gemini-4-neon"
ISSUES = (231, 221)
COUNCIL_FILES = {
    f"pilot/{name}"
    for name in (
        "state.json",
        "status.json",
        "queue.json",
        "reviews.json",
        "REVIEW.md",
        "recaps.json",
        "recap-gate.json",
        "recap-queue.json",
        "video-context.json",
        "corrections.json",
    )
}
COUNCIL_FOLDERS = {"pilot/drafts", "pilot/recap-drafts"}
CHECKS = (
    ("uv", "run", "ruff", "check", "."),
    ("uv", "run", "ruff", "format", "--check", "."),
    ("uv", "run", "pytest", "-q"),
)


def _load(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def _model_id(name: str) -> str:
    return (name or "").partition("(")[0].strip().casefold()


def validate_drafter(model: str, *, for_recap: bool = False) -> str:
    """Verify a drafter model is independent of the required reviewers."""
    cleaned = _model_id(model)
    if not cleaned:
        raise ValueError("Drafter model ID must be non-empty")
    if for_recap:
        if cleaned == RECAP_REVIEWER:
            raise ValueError(
                f"Recap drafter {model!r} cannot match reviewer {RECAP_REVIEWER!r}"
            )
    elif cleaned in panel.MODELS:
        raise ValueError(
            f"Council drafter {model!r} cannot be one of panel judges {panel.MODELS}"
        )
    return cleaned


def latest_week(data_root: Path) -> Path | None:
    weeks = sorted(data_root.glob("????-??-??/summaries.json"))
    return weeks[-1].parent if weeks else None


def inspect_queues(
    *,
    root: Path = Path("pilot"),
    data_root: Path = Path("data"),
    now: datetime | None = None,
) -> dict:
    """Inspect council, review, recap, and midweek queues offline."""
    now = (now or datetime.now(EASTERN)).astimezone(EASTERN).replace(microsecond=0)

    raw_queue = _load(root / "queue.json", [])
    council_drafts = [
        {
            "sha12": entry["sha256"][:12],
            "sha256": entry["sha256"],
            "town": entry.get("town"),
            "body": entry.get("body"),
            "date": entry.get("date"),
            "attempt": len(entry.get("rejections", [])) + 1,
            "input": entry.get("input"),
            "output": entry.get("output"),
        }
        for entry in raw_queue
    ]

    state = _load(root / "state.json", {"documents": {}})
    council_reviews = []
    for doc in state.get("documents", {}).values():
        if doc.get("status") != "awaiting_manual_review" or not doc.get("sha256"):
            continue
        entry = panel.subject(doc)
        drafter = doc.get("drafter") or ""
        try:
            validate_drafter(drafter)
            independent = True
        except ValueError:
            independent = False
        council_reviews.append(
            {
                "sha12": doc["sha256"][:12],
                "sha256": doc["sha256"],
                "town": doc.get("town"),
                "body": doc.get("body"),
                "date": doc.get("date"),
                "meeting_id": entry.get("meeting_id"),
                "drafter": drafter,
                "drafter_independent": independent,
                "token": panel.token(entry),
            }
        )
    council_reviews.sort(key=lambda item: (item["date"] or "", item["body"] or ""))

    raw_recaps = _load(root / "recap-queue.json", [])
    recaps = [
        {
            "filing": entry.get("filing"),
            "kind": entry.get("kind", "minutes"),
            "town": entry.get("town"),
            "body": entry.get("body"),
            "date": entry.get("date"),
            "input": entry.get("input"),
            "output": entry.get("output"),
        }
        for entry in raw_recaps
    ]

    week_dir = latest_week(data_root)
    midweek_items = []
    if week_dir and (week_dir / "meetings.json").exists():
        stamp = now.isoformat(timespec="minutes")
        for item in midweek.pending(week_dir, stamp):
            meeting = item["meeting"]
            midweek_items.append(
                {
                    "id": item["id"],
                    "town": meeting.get("town"),
                    "body": meeting.get("body"),
                    "date": meeting.get("date"),
                    "time": meeting.get("time"),
                    "fingerprint": item["fingerprint"],
                }
            )

    counts = {
        "council_drafts": len(council_drafts),
        "council_reviews": len(council_reviews),
        "recaps": len(recaps),
        "midweek": len(midweek_items),
    }
    return {
        "checked_at": now.isoformat(),
        "week": week_dir.name if week_dir else None,
        "has_work": any(counts.values()),
        "counts": counts,
        "queues": {
            "council_drafts": council_drafts,
            "council_reviews": council_reviews,
            "recaps": recaps,
            "midweek": midweek_items,
        },
    }


def combine_ballots(
    ballot_objects: list[dict], *, expected_token: str | None = None
) -> dict:
    """Validate and merge independent judge ballots into one panel dict."""
    combined: dict[str, dict] = {}
    allowed = set(panel.MODELS)
    for obj in ballot_objects:
        if not isinstance(obj, dict) or not obj:
            raise ValueError("Each ballot input must be a non-empty JSON object")
        for model, vote in obj.items():
            if model not in allowed:
                raise ValueError(f"Unknown panel judge {model!r}")
            if model in combined:
                raise ValueError(f"Duplicate ballot for judge {model!r}")
            if not isinstance(vote, dict):
                raise TypeError(f"Invalid ballot payload for {model!r}")
            tok = vote.get("token")
            if not isinstance(tok, str) or not tok.strip():
                raise ValueError(f"Missing ballot token for {model!r}")
            if expected_token and tok != expected_token:
                raise ValueError(f"Token mismatch for judge {model!r}")
            scores = vote.get("scores")
            if (
                not isinstance(scores, list)
                or len(scores) != 5
                or any(type(s) is not int or not 0 <= s <= 2 for s in scores)
            ):
                raise ValueError(f"Expected five integer scores (0-2) for {model!r}")
            for field in ("violations", "notes"):
                lines = vote.get(field)
                if not isinstance(lines, list) or any(
                    not isinstance(x, str) or not x.strip() for x in lines
                ):
                    raise ValueError(f"Invalid {field} list for {model!r}")
            combined[model] = vote

    missing = sorted(allowed - set(combined))
    if missing:
        raise ValueError(f"Missing ballots from: {', '.join(missing)}")
    tokens = {vote["token"] for vote in combined.values()}
    if len(tokens) != 1:
        raise ValueError("Judges returned ballots for different preview tokens")
    return combined


def validate_midweek(week_dir: Path, drafts: dict, now: str) -> dict:
    """Check every draft against the queue and the agenda it was written from."""
    if not isinstance(drafts, dict):
        raise TypeError("Expected a mapping of filing IDs to drafts")
    queue = {item["id"]: item for item in midweek.pending(week_dir, now)}
    valid, invalid, stale, unknown = [], [], [], []
    for key, draft in drafts.items():
        item = queue.get(key)
        if item is None:
            unknown.append(key)
        elif not isinstance(draft, dict):
            invalid.append({"id": key, "error": "Expected a draft object"})
        elif draft.get("fingerprint") != item["fingerprint"]:
            stale.append(
                {
                    "id": key,
                    "expected": item["fingerprint"],
                    "found": draft.get("fingerprint"),
                }
            )
        else:
            try:
                summaries.validate(draft, item["meeting"]["agenda_text"])
                valid.append(key)
            except ValueError as exc:
                invalid.append({"id": key, "error": str(exc)})
    return {
        "week": week_dir.name,
        "ok": not (invalid or stale or unknown),
        "valid": valid,
        "invalid": invalid,
        "stale": stale,
        "unknown": unknown,
        "undrafted": [key for key in queue if key not in drafts],
        "applied": False,
    }


def _format_validation(report: dict) -> str:
    lines = [f"Midweek drafts for {report['week']}"]
    lines += [f"  valid: {key}" for key in report["valid"]]
    lines += [f"  invalid: {x['id']}: {x['error']}" for x in report["invalid"]]
    lines += [
        f"  stale: {x['id']}: expected {x['expected']}, found {x['found']}"
        for x in report["stale"]
    ]
    lines += [f"  unknown: {key}: not in the queue" for key in report["unknown"]]
    lines += [f"  undrafted: {key}" for key in report["undrafted"]]
    lines.append(f"  applied: {report['applied']}")
    return "\n".join(lines)


def _call(run, cmd, root: Path) -> str:
    """Run one command unattended and return its output, or raise with the reason."""
    try:
        proc = run(
            list(cmd),
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1"},
        )
    except OSError as exc:
        raise ValueError(f"Could not run {cmd[0]}: {exc}") from exc
    if proc.returncode != 0:
        detail = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()[-2000:]
        raise ValueError(f"`{' '.join(cmd[:4])}` failed:\n{detail}")
    return proc.stdout or ""


def _open_prs(root: Path, run) -> list[dict]:
    """List open PRs from this repository with their paths. Forks cannot claim work."""
    fields = "number,url,headRefOid,isCrossRepository,changedFiles,files"
    cmd = ("gh", "pr", "list", "--state", "open", "--base", "main")
    listed = json.loads(_call(run, (*cmd, "--limit", "500", "--json", fields), root))
    prs = []
    for pr in listed:
        if pr["isCrossRepository"]:
            continue
        paths = {item["path"] for item in pr["files"]}
        if len(paths) < pr["changedFiles"]:  # The list stops at 100 files per PR.
            api = f"repos/{{owner}}/{{repo}}/pulls/{pr['number']}/files?per_page=100"
            cmd_files = ("gh", "api", "--paginate", api, "--jq", ".[].filename")
            paths = set(_call(run, cmd_files, root).splitlines())
        prs.append({"url": pr["url"], "head": pr["headRefOid"], "paths": paths})
    return prs


def skip_covered(report: dict, *, root: Path = Path("."), run=subprocess.run) -> dict:
    """Move council and recap work that an open PR already holds to `covered`.

    A draft or recap is held when a PR changes its output file. A review is held
    when a PR's `reviews.json` records that exact preview. Raises ValueError when
    GitHub cannot answer, because the queues alone cannot rule out duplicate work.
    """
    report = {**report, "queues": dict(report["queues"]), "covered": []}
    queues = report["queues"]
    names = ("council_drafts", "council_reviews", "recaps")
    if not any(queues[name] for name in names):
        return report
    prs = _open_prs(root, run)
    holders = {path: pr["url"] for pr in prs for path in pr["paths"]}
    reviewed = {}
    if queues["council_reviews"]:
        for pr in prs:
            if "pilot/reviews.json" not in pr["paths"]:
                continue
            api = (
                f"repos/{{owner}}/{{repo}}/contents/pilot/reviews.json?ref={pr['head']}"
            )
            accept = "Accept: application/vnd.github.raw"
            saved = json.loads(_call(run, ("gh", "api", api, "-H", accept), root))
            reviewed.update({panel.token(entry): pr["url"] for entry in saved})
    for name in names:
        kept = []
        for item in queues[name]:
            if name == "council_reviews":
                url = reviewed.get(item["token"])
            else:
                url = holders.get(item["output"])
            if url:
                report["covered"].append({"queue": name, "pr": url, **item})
            else:
                kept.append(item)
        queues[name] = kept
    report["counts"] = {name: len(items) for name, items in queues.items()}
    report["has_work"] = any(report["counts"].values())
    return report


def changed_files(root: Path, *, run=subprocess.run) -> dict[str, str]:
    """Map each changed path to its two-letter git status, untracked files included."""
    cmd = ("git", "status", "--porcelain=v1", "-z", "--untracked-files=all")
    fields = iter(_call(run, cmd, root).split("\0"))
    changes = {}
    for field in fields:
        if not field:
            continue
        status, path = field[:2], field[3:]
        changes[path] = status
        if "R" in status or "C" in status:  # The original path is its own field.
            changes[next(fields)] = status
    return changes


def _scope_of(path: str, week_file: str | None) -> str | None:
    if path == week_file:
        return "midweek"
    pure = PurePosixPath(path)
    if path in COUNCIL_FILES or (
        str(pure.parent) in COUNCIL_FOLDERS and pure.suffix == ".json"
    ):
        return "council"
    return None


def check_scope(changes: dict[str, str], scope: str, root: Path) -> str:
    """Return the one scope that covers every change, or refuse the whole set."""
    if not changes:
        raise ValueError("No changed files to submit")
    week = latest_week(root / "data")
    week_file = f"data/{week.name}/summaries.json" if week else None
    scopes = {path: _scope_of(path, week_file) for path in changes}
    outside = sorted(p for p, s in scopes.items() if s is None)
    if outside:
        raise ValueError(f"Files outside the allowlist: {', '.join(outside)}")
    found = set(scopes.values())
    if len(found) > 1:
        raise ValueError(f"Mixed midweek and council changes: {', '.join(scopes)}")
    (actual,) = found
    if scope not in ("auto", actual):
        raise ValueError(f"Expected {scope} changes only, found {', '.join(scopes)}")
    # A preview edits a week the refresh already saved. Nothing is moved or removed.
    allowed = {" M", "M ", "MM"}
    if actual == "council":
        allowed |= {"??", "A ", "AM"}
    for path, status in changes.items():
        if status not in allowed or (root / path).is_symlink():
            raise ValueError(f"Unexpected change type {status!r} for {path}")
    return actual


def _remote_refs(root: Path, branch: str, run) -> dict[str, str]:
    """Read main and the topic branch from GitHub without updating local refs."""
    refs = ("refs/heads/main", f"refs/heads/{branch}")
    lines = _call(run, ("git", "ls-remote", "origin", *refs), root).splitlines()
    return {ref: sha for sha, ref in (line.split("\t") for line in lines)}


def _check_base(root: Path, branch: str, skip: bool, run) -> None:
    if not re.fullmatch(r"[A-Za-z0-9][\w./-]*", branch) or (
        branch.casefold() in ("main", "head") or branch.startswith("refs/")
    ):
        raise ValueError(f"Refusing to push to branch {branch!r}")
    _call(run, ("git", "check-ref-format", "--branch", branch), root)
    if skip:
        return
    refs = _remote_refs(root, branch, run)
    head = _call(run, ("git", "rev-parse", "HEAD"), root).strip()
    if refs.get("refs/heads/main") != head:
        raise ValueError("HEAD does not match origin/main. Start from a fresh checkout")
    if f"refs/heads/{branch}" in refs:
        raise ValueError(f"Branch {branch!r} already exists on origin")


def submit_pr(
    *,
    scope: str = "auto",
    branch: str | None = None,
    issues: tuple[int, ...] = ISSUES,
    dry_run: bool = False,
    skip_base_check: bool = False,
    root: Path = Path("."),
    now: datetime | None = None,
    run=subprocess.run,
) -> dict:
    """Check the working tree, then commit it to a topic branch and open one PR."""
    root = Path(_call(run, ("git", "rev-parse", "--show-toplevel"), root).strip())
    changes = changed_files(root, run=run)
    scope = check_scope(changes, scope, root)
    files = sorted(changes)
    origin = _call(run, ("git", "remote", "get-url", "origin"), root).strip()
    match = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", origin)
    if not match:
        raise ValueError("origin is not a GitHub repository")
    repo = match[1]

    def content_ids():
        return _call(run, ("git", "hash-object", "--", *files), root).splitlines()

    checked = content_ids()
    # Fresh checkouts of the same work must compete for the same remote ref.
    digest = hashlib.sha256(json.dumps([files, checked]).encode()).hexdigest()
    branch = branch or f"mac-studio/{scope}-{digest[:24]}"
    _check_base(root, branch, skip_base_check, run)
    for cmd in CHECKS:
        _call(run, cmd, root)
    # The checks take a while. Nothing may have moved underneath them.
    if changed_files(root, run=run) != changes or content_ids() != checked:
        raise ValueError("The working tree changed while the checks ran")
    _check_base(root, branch, skip_base_check, run)

    refs = ", ".join(f"#{number}" for number in issues)
    if scope == "midweek":
        title = f"Update midweek previews for {PurePosixPath(files[0]).parent.name}"
    else:
        title = "Update council reviews and recaps from the Mac Studio"

    def body(ref: str) -> str:
        return "\n".join(
            [
                f"Prepared by the Mac Studio runner ({scope}). Refs {refs}.",
                "",
                "Updated files:",
                *(
                    f"- [`{path}`](https://github.com/{repo}/blob/{ref}/{path})"
                    for path in files
                ),
                "",
                "Passed locally before the push:",
                *(f"- `{' '.join(cmd)}`" for cmd in CHECKS),
            ]
        )

    plan = {
        "scope": scope,
        "files": files,
        "branch": branch,
        "title": title,
        "commit_message": f"{title}\n\nRefs {refs}",
        "body": body(branch),
        "dry_run": dry_run,
    }
    if dry_run:
        return plan

    identity = ()
    try:
        for role in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
            _call(run, ("git", "var", role), root)
    except ValueError:
        account = json.loads(
            _call(run, ("gh", "api", "--hostname", "github.com", "user"), root)
        )
        login, uid = account.get("login"), account.get("id")
        if (
            not isinstance(uid, int)
            or not isinstance(login, str)
            or not re.fullmatch(r"[A-Za-z0-9-]+", login)
        ):
            raise ValueError("Missing GitHub account identity")
        email = f"{uid}+{login}@users.noreply.github.com"
        identity = ("-c", f"user.name={login}", "-c", f"user.email={email}")

    _call(run, ("git", "switch", "-c", branch), root)
    _call(run, ("git", "add", "--", *files), root)
    staged = _call(run, ("git", "diff", "--cached", "--name-only", "-z"), root)
    if sorted(filter(None, staged.split("\0"))) != files:
        raise ValueError("Staged files differ from the allowlisted changes")
    _call(run, ("git", *identity, "commit", "-m", plan["commit_message"]), root)
    sha = _call(run, ("git", "rev-parse", "HEAD"), root).strip()
    blobs = _call(run, ("git", "rev-parse", *(f"{sha}:{path}" for path in files)), root)
    if blobs.splitlines() != checked:
        raise ValueError("Committed files differ from the checked contents")
    ref = f"refs/heads/{branch}"
    _call(run, ("git", "push", "origin", f"{ref}:{ref}"), root)
    # Links pin the commit so they outlive the topic branch.
    plan.update(commit=sha, body=body(sha))
    create = ("gh", "pr", "create", "--repo", repo, "--base", "main")
    create += ("--head", branch, "--title", title, "--body", plan["body"])
    try:
        plan["url"] = _call(run, create, root).strip()
    except ValueError as exc:
        raise ValueError(f"Pushed {branch} at {sha} but opened no PR. {exc}") from None
    return plan


def _format_plan(plan: dict) -> str:
    return "\n".join(
        [
            f"{'Planned' if plan['dry_run'] else 'Opened'} {plan['scope']} PR",
            *([f"URL: {plan['url']}"] if "url" in plan else []),
            f"Branch: {plan['branch']}",
            *([f"Commit: {plan['commit']}"] if "commit" in plan else []),
            f"Files: {', '.join(plan['files'])}",
            f"Commit message:\n{plan['commit_message']}",
            f"PR title: {plan['title']}",
            f"PR body:\n{plan['body']}",
        ]
    )


def _format_status(report: dict) -> str:
    counts = report["counts"]
    lines = [
        f"Mac Studio queue status ({report['checked_at']})",
        f"  council_drafts: {counts['council_drafts']}",
        f"  council_reviews: {counts['council_reviews']}",
        f"  recaps: {counts['recaps']}",
        f"  midweek ({report['week'] or 'none'}): {counts['midweek']}",
        f"  has_work: {report['has_work']}",
    ]
    for item in report.get("covered", []):
        lines.append(
            f"  waiting on {item['pr']}: {item['queue']}, {item['body']} {item['date']}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    st = sub.add_parser("status", help="Inspect pending draft, review and recap queues")
    st.add_argument("--root", type=Path, default=Path("pilot"))
    st.add_argument("--data", type=Path, default=Path("data"))
    st.add_argument("--json", action="store_true", dest="as_json")
    st.add_argument(
        "--exit-code",
        action="store_true",
        help="Exit 0 when work is pending, 2 when idle, 1 when GitHub cannot be read",
    )
    st.add_argument(
        "--offline",
        action="store_true",
        help="Read saved queues only, including work an open PR already holds",
    )

    comb = sub.add_parser(
        "combine-ballots",
        help="Validate and combine three judge ballot JSON files for sca.daily review",
    )
    comb.add_argument("files", nargs="+", type=Path)
    comb.add_argument("--token", help="Expected ballot token from pilot/REVIEW.md")
    comb.add_argument("--out", type=Path, required=True)

    plan = sub.add_parser(
        "panel-plan",
        help="Print independent model assignments for local Mac Studio orchestration",
    )
    plan.add_argument("--drafter", default=DEFAULT_DRAFTER)

    val = sub.add_parser(
        "validate-midweek",
        help="Check midweek drafts against the queue and their agendas",
    )
    val.add_argument("drafts", type=Path, help="JSON drafts keyed by MeetingID")
    val.add_argument("--data", type=Path, default=Path("data"))
    val.add_argument("--json", action="store_true", dest="as_json")
    val.add_argument(
        "--strict",
        action="store_true",
        help="Also fail when a queued meeting has no draft",
    )
    val.add_argument(
        "--apply",
        action="store_true",
        help="Save the drafts to the weekly digest when every one passes",
    )

    pr = sub.add_parser(
        "submit-pr", help="Check allowlisted changes and open a PR against main"
    )
    pr.add_argument("--scope", choices=("auto", "midweek", "council"), default="auto")
    pr.add_argument("--branch", help="Topic branch, default mac-studio/<scope>-<time>")
    pr.add_argument(
        "--issue",
        type=int,
        action="append",
        help="Issue to reference, repeatable. Default #231 and #221",
    )
    pr.add_argument(
        "--dry-run",
        action="store_true",
        help="Run every check and print the plan without changing git or GitHub",
    )
    pr.add_argument(
        "--skip-base-check",
        action="store_true",
        help="Do not compare HEAD with origin/main. For isolated tests only",
    )
    pr.add_argument("--json", action="store_true", dest="as_json")

    scan_local = sub.add_parser(
        "scan-local-videos",
        help="Scan ~/South County Agenda Videos/ for dated recordings matching posted recaps",
    )
    scan_local.add_argument("--root", type=Path, default=Path("pilot"))
    scan_local.add_argument(
        "--videos-dir", type=Path, default=video_context.DEFAULT_VIDEOS_DIR
    )
    scan_local.add_argument(
        "--private-dir", type=Path, default=video_context.DEFAULT_PRIVATE_DIR
    )
    scan_local.add_argument("--dry-run", action="store_true")
    scan_local.add_argument("--json", action="store_true", dest="as_json")

    args = parser.parse_args(argv)
    if args.command == "validate-midweek":
        now = datetime.now(EASTERN).isoformat(timespec="minutes")
        try:
            week_dir = latest_week(args.data)
            if week_dir is None:
                raise ValueError(f"No saved week in {args.data}")
            drafts = json.loads(args.drafts.read_text())
            report = validate_midweek(week_dir, drafts, now)
        except (OSError, TypeError, ValueError) as exc:
            print(f"Cannot validate drafts: {exc}", file=sys.stderr)
            return 1
        passed = report["ok"] and not (args.strict and report["undrafted"])
        if args.apply and passed and drafts:
            summaries.build(week_dir, now=now, drafts=drafts)
            report["applied"] = True
        if args.as_json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(_format_validation(report))
        return 0 if passed else 1

    if args.command == "submit-pr":
        try:
            plan = submit_pr(
                scope=args.scope,
                branch=args.branch,
                issues=tuple(args.issue or ISSUES),
                dry_run=args.dry_run,
                skip_base_check=args.skip_base_check,
            )
        except ValueError as exc:
            print(f"Not submitted: {exc}", file=sys.stderr)
            return 1
        if args.as_json:
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        else:
            print(_format_plan(plan))
        return 0

    if args.command == "status":
        report = inspect_queues(root=args.root, data_root=args.data)
        if not args.offline:
            try:
                report = skip_covered(report)
            except ValueError as exc:
                print(
                    f"Cannot check open PRs, so do not start work: {exc}",
                    file=sys.stderr,
                )
                return 1
        if args.as_json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(_format_status(report))
        if args.exit_code and not report["has_work"]:
            return 2
        return 0

    if args.command == "combine-ballots":
        loaded = [json.loads(path.read_text()) for path in args.files]
        merged = combine_ballots(loaded, expected_token=args.token)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n")
        print(f"Combined {len(merged)} ballots to {args.out}")
        return 0

    if args.command == "scan-local-videos":
        report = video_context.scan_local_videos(
            videos_dir=args.videos_dir,
            recaps_path=args.root / "recaps.json",
            state_path=args.root / "video-context.json",
            private_dir=args.private_dir,
            dry_run=args.dry_run,
        )
        if args.as_json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(
                f"Processed {len(report['processed'])} local video(s); "
                f"skipped {len(report['skipped'])}; errors {len(report['errors'])}"
            )
        return 1 if report["errors"] else 0

    if args.command == "panel-plan":
        drafter = validate_drafter(args.drafter)
        validate_drafter(args.drafter, for_recap=True)
        print(
            json.dumps(
                {
                    "council_drafter": drafter,
                    "council_panel": list(panel.MODELS),
                    "recap_drafter": drafter,
                    "recap_reviewer": RECAP_REVIEWER,
                },
                indent=2,
            )
        )
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
