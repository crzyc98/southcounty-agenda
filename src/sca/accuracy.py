"""Count clean live weeks before events and the Sunday email can start (#32).

A week runs Monday to Sunday, Eastern. It counts when it published a reviewed
preview, a check confirmed the live site, the report form was working, every
reader report was settled and every correction was live within 48 hours of its
report. Weeks need not be consecutive. Once the gate passes it stays passed.
"""

import argparse
import base64
import json
import os
import subprocess
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from sca.panel import approved

EASTERN = ZoneInfo("America/New_York")
FIRST_WEEK = date(2026, 12, 14)  # the first reviewed previews went live that Monday
WEEKS = 4
LIMIT_HOURS = 48
INBOX_GAP = 24 * 3600  # seconds, checks normally run three times a day
LIVE_CHECK = "Check the live site serves this build"
SWITCHES = ("digest", "events", "audio_briefing")


def load(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def enabled(settings, name, root=Path("pilot")):
    """A switch counts only after the gate has passed."""
    if name not in SWITCHES:
        raise ValueError(f"Unknown switch: {name}")
    wanted = settings.get("content", {}).get(name) is True
    return wanted and bool(load(root / "accuracy.json", {}).get("passed_on"))


def instant(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Evidence needs a time with an offset")
    return stamp.astimezone(EASTERN)


class GitHub:
    """Evidence from this repository, through the gh CLI.

    Reader reports are in a separate private repository with its own token.
    Only `close_report` changes anything. The gate never calls it.
    """

    def __init__(self, repo, inbox=None, inbox_token=None):
        self.repo = repo
        self.inbox = inbox
        self.inbox_token = inbox_token

    def _get(self, path, *options):
        return self._api(f"repos/{self.repo}/{path}", *options)

    def _api(self, path, *options, token=None):
        result = subprocess.run(
            ["gh", "api", path, *options],
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, "GH_TOKEN": token} if token else None,
        )
        return json.loads(result.stdout)

    def inbox_issues(self):
        """Every open issue in the inbox, or an error if it is unusable."""
        if not (self.inbox and self.inbox_token):
            raise RuntimeError("The reader report inbox is not configured")
        repo = f"repos/{self.inbox}"
        # Otherwise the form cannot file reports, so silence would prove nothing.
        details = self._api(repo, token=self.inbox_token)
        if (
            details.get("private") is not True
            or details.get("archived") is not False
            or details.get("has_issues") is not True
        ):
            raise RuntimeError("The reader report inbox cannot take private reports")
        pages = self._api(
            f"{repo}/issues?state=open&per_page=100",
            "--paginate",
            "--slurp",
            token=self.inbox_token,
        )
        return [i for page in pages for i in page if "pull_request" not in i]

    def open_reports(self):
        return [{"created_at": i["created_at"]} for i in self.inbox_issues()]

    def close_report(self, number):
        saved = self._api(
            f"repos/{self.inbox}/issues/{number}",
            "-X",
            "PATCH",
            "-f",
            "state=closed",
            token=self.inbox_token,
        )
        if saved["state"] != "closed":
            raise RuntimeError("The test report could not be closed")

    def weekly_runs(self):
        """Successful runs on main, oldest first."""
        pages = self._get(
            "actions/workflows/weekly.yml/runs?branch=main&status=success"
            f"&created=>={FIRST_WEEK}&per_page=100",
            "--paginate",
            "--slurp",
        )
        runs = [run for page in pages for run in page["workflow_runs"]]
        return sorted(runs, key=lambda run: run["created_at"])

    def live_check(self, run):
        """When this run confirmed the public site, or None if it did not."""
        for job in self._get(f"actions/runs/{run['id']}/jobs")["jobs"]:
            for step in job["steps"]:
                if step["name"] == LIVE_CHECK and step["conclusion"] == "success":
                    return step["completed_at"]
        return None

    def corrections(self, run):
        """The corrections log in the commit that this run published."""
        folder = self._get(f"contents/pilot?ref={run['head_sha']}")
        if not any(entry["name"] == "corrections.json" for entry in folder):
            return []
        saved = self._get(f"contents/pilot/corrections.json?ref={run['head_sha']}")
        return json.loads(base64.b64decode(saved["content"]))


def live_checker(github):
    """Look up each run's live check once."""
    checks = {}

    def check(run):
        if run["id"] not in checks:
            checks[run["id"]] = github.live_check(run)
        return checks[run["id"]]

    return check


def settle(corrections, github, runs, check):
    """When each correction reached the live site."""
    fixes = []
    for entry in corrections:
        reported, withdrawn = (
            instant(entry["reported_at"]),
            instant(entry["withdrawn_at"]),
        )
        live = next(
            (
                instant(check(run))
                for run in runs
                if instant(run["created_at"]) >= withdrawn
                and check(run)
                and entry in github.corrections(run)
            ),
            None,
        )
        fixes.append(
            {
                "meeting_id": entry["meeting_id"],
                "reported_at": reported.isoformat(),
                "withdrawn_at": withdrawn.isoformat(),
                "live_at": live.isoformat() if live else None,
                "hours": round((live - reported).total_seconds() / 3600, 1)
                if live
                else None,
                "on_time": bool(
                    live and live - reported <= timedelta(hours=LIMIT_HOURS)
                ),
            }
        )
    return fixes


def evaluate(reviews, corrections, github, now, saved=None):
    now = now.astimezone(EASTERN)
    reports = github.open_reports()
    # Silence counts only while the inbox was known to work: not before the first
    # successful check, and not across a long gap between successful checks.
    saved = saved or {}
    since, gaps = now, []
    if saved.get("reports_since"):
        since, gaps = instant(saved["reports_since"]), list(saved["inbox_gaps"])
        # Real elapsed time, whatever the clocks did in between.
        if now.timestamp() - instant(saved["checked"]).timestamp() > INBOX_GAP:
            gaps.append([saved["checked"], now.isoformat()])
    runs = github.weekly_runs()
    check = live_checker(github)
    fixes = settle(corrections, github, runs, check)

    weeks = []
    monday = FIRST_WEEK
    while monday <= now.date():
        start = datetime.combine(monday, time.min, EASTERN)
        end = datetime.combine(monday + timedelta(days=7), time.min, EASTERN)

        def during(stamp, start=start, end=end):
            return start <= instant(stamp) < end

        approvals = [
            r
            for r in reviews
            if start.date() <= date.fromisoformat(r["date"]) < end.date()
            and approved(r)
            # An approval after the meeting never served as a preview.
            and instant(r["reviewed_at"]).date() <= date.fromisoformat(r["date"])
        ]
        previews = {r["meeting_id"] for r in approvals}
        # A check from before the first approval saw none of these previews.
        first = min((instant(r["reviewed_at"]) for r in approvals), default=end)
        live = next(
            (
                r
                for r in runs
                if during(r["created_at"])
                and instant(r["created_at"]) >= first
                and check(r)
            ),
            None,
        )
        mine = [f for f in fixes if during(f["reported_at"])]
        waiting = sum(during(r["created_at"]) for r in reports)
        if waiting:
            result = "open report"
        elif any(not f["live_at"] for f in mine):
            result = "correction not live"
        elif any(not f["on_time"] for f in mine):
            result = "late correction"
        elif start < since or any(
            instant(a) < end and instant(b) > start for a, b in gaps
        ):
            result = "no report form"
        elif now < end:
            result = "in progress"
        elif not previews:
            result = "no previews"
        elif not live:
            result = "no live check"
        else:
            result = "clean"
        weeks.append(
            {
                "week": monday.isoformat(),
                "result": result,
                "previews": len(previews),
                "live_check": live and live["html_url"],
                "corrections": mine,
                "open_reports": waiting,
            }
        )
        monday += timedelta(days=7)

    clean = sum(w["result"] == "clean" for w in weeks)
    unresolved = len(reports) + sum(not f["live_at"] for f in fixes)
    passed = clean >= WEEKS and not unresolved
    return {
        "checked": now.isoformat(),
        "reports_since": since.isoformat(),
        "inbox_gaps": gaps,
        "clean_weeks": clean,
        "needed": WEEKS,
        "unresolved": unresolved,
        "passed_on": now.date().isoformat() if passed else None,
        "weeks": weeks,
    }


def report(result):
    checked = instant(result["checked"])
    lines = [
        "### Accuracy gate",
        "",
        f"**{result['clean_weeks']} of {result['needed']} clean weeks.** "
        + (
            f"Passed on {result['passed_on']}."
            if result["passed_on"]
            else f"Not passed. Unresolved reports or corrections: {result['unresolved']}."
        ),
        "",
        "| Week of | Result | Previews | Live check | Corrections |",
        "| --- | --- | --- | --- | --- |",
    ]
    for week in result["weeks"]:
        fixes = (
            "; ".join(
                f"{f['meeting_id']}: reported {f['reported_at'][:16]}, "
                + (f"live after {f['hours']} h" if f["live_at"] else "not live yet")
                for f in week["corrections"]
            )
            or "none"
        )
        check = f"[run]({week['live_check']})" if week["live_check"] else "none"
        lines.append(
            f"| {week['week']} | {week['result']} | {week['previews']} | {check} | {fixes} |"
        )
    lines += ["", f"Updated automatically. Last checked {checked:%Y-%m-%d %H:%M %Z}."]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    recorder = commands.add_parser("record", help="Update the gate from live evidence")
    recorder.add_argument("--report", type=Path, required=True)
    switch = commands.add_parser("enabled", help="Print whether a switch is live")
    switch.add_argument("name", choices=SWITCHES)
    args = parser.parse_args()
    root = Path("pilot")
    if args.command == "enabled":
        settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
        print(str(enabled(settings, args.name, root)).lower())
        return
    path = root / "accuracy.json"
    saved = load(path, {})
    github = GitHub(
        os.environ["GITHUB_REPOSITORY"],
        os.environ.get("FEEDBACK_REPO"),
        os.environ.get("FEEDBACK_GITHUB_TOKEN"),
    )
    if saved.get("passed_on"):
        github.open_reports()  # still fail when the inbox stops working
        print("The accuracy gate has already passed.")
        return
    result = evaluate(
        load(root / "reviews.json", []),
        load(root / "corrections.json", []),
        github,
        datetime.now(EASTERN).replace(microsecond=0),
        saved,
    )
    path.write_text(json.dumps(result, indent=2) + "\n")
    args.report.write_text(report(result))
    print(report(result))


if __name__ == "__main__":
    main()
