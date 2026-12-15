"""Measure how quickly and accurately previews reach readers (#38).

Covers agendas first posted in the last four weeks, for every body with previews
switched on. An agenda counts as on time when the live site was confirmed with
its first approved preview within 24 hours of posting. A missing posting time
counts against the result. This only reports. It never holds back a page.
"""

import argparse
import json
import os
from datetime import datetime, time, timedelta
from pathlib import Path

import yaml

from sca.accuracy import (
    EASTERN,
    FIRST_WEEK,
    LIMIT_HOURS,
    GitHub,
    instant,
    live_checker,
    load,
    settle,
)
from sca.daily import covered
from sca.panel import approved, subject

DAYS = 28
HOURS = 24
TARGET = 95  # percent on time
ERRORS = 2  # reported errors per 100 previews must stay below this


def posted(doc):
    """Posting time in Eastern. Town and state stamps without an offset are local."""
    value = doc.get("first_posted") or doc.get("posted_at")
    if not value:
        return None
    stamp = datetime.fromisoformat(value)
    return stamp.astimezone(EASTERN) if stamp.tzinfo else stamp.replace(tzinfo=EASTERN)


def evaluate(documents, reviews, corrections, settings, github, now):
    now = now.astimezone(EASTERN)
    start = max(
        datetime.combine(FIRST_WEEK, time.min, EASTERN), now - timedelta(days=DAYS)
    )
    runs = github.weekly_runs()
    check = live_checker(github)

    first = {}
    for review in reviews:
        if approved(review):
            stamp = instant(review["reviewed_at"])
            key = review["meeting_id"]
            first[key] = min(stamp, first.get(key, stamp))

    def live(meeting):
        """When the first site build after approval was confirmed live."""
        if meeting not in first:
            return None
        return next(
            (
                instant(check(run))
                for run in runs
                if instant(run["created_at"]) >= first[meeting] and check(run)
            ),
            None,
        )

    agendas = []
    for doc in documents.values():
        stamp = posted(doc)
        if (
            doc.get("backfill")
            or not covered(doc, settings)
            or (stamp or instant(doc["first_seen"])) < start
        ):
            continue
        shown = live(subject(doc)["meeting_id"])
        hours = (
            round((shown - stamp).total_seconds() / 3600, 1)
            if shown and stamp
            else None
        )
        if not stamp:
            result = "no posting time"
        elif shown:
            result = "on time" if shown - stamp <= timedelta(hours=HOURS) else "late"
        elif now - stamp <= timedelta(hours=HOURS):
            result = "pending"
        else:
            result = "no preview"
        agendas.append(
            {
                "body": doc["body"],
                "date": doc["date"],
                "posted": stamp and stamp.isoformat(),
                "live": shown and shown.isoformat(),
                "hours": hours,
                "result": result,
            }
        )
    agendas.sort(key=lambda a: (a["date"], a["body"]))

    due = [a for a in agendas if a["result"] != "pending"]
    on_time = sum(a["result"] == "on time" for a in due)
    previews = sum(stamp >= start for stamp in first.values())
    recent = [c for c in corrections if instant(c["reported_at"]) >= start]
    fixes = settle(recent, github, runs, check)
    return {
        "checked": now.isoformat(),
        "since": start.date().isoformat(),
        "due": len(due),
        "pending": len(agendas) - len(due),
        "missing_times": sum(a["result"] == "no posting time" for a in due),
        "on_time": on_time,
        "percent": round(100 * on_time / len(due), 1) if due else None,
        "previews": previews,
        "errors": len(recent),
        "errors_per_100": round(100 * len(recent) / previews, 1) if previews else None,
        "late_corrections": sum(not f["on_time"] for f in fixes),
        "agendas": agendas,
    }


def report(result):
    def verdict(value, met):
        return "no data yet" if value is None else "met" if met else "not met"

    percent, rate = result["percent"], result["errors_per_100"]
    late = result["late_corrections"]
    lines = [
        "### Preview timeliness and quality",
        "",
        (
            f"Agendas posted since {result['since']}, for bodies that have previews "
            "switched on. This is a baseline, not the countywide gate."
        ),
        "",
        "| Measure | Result | Target | Status |",
        "| --- | --- | --- | --- |",
        (
            f"| Live within {HOURS} hours of posting | "
            + (
                f"{result['on_time']} of {result['due']} ({percent}%)"
                if result["due"]
                else "0 agendas due"
            )
            + f" | at least {TARGET}% | {verdict(percent, (percent or 0) >= TARGET)} |"
        ),
        (
            f"| Confirmed errors per 100 previews | {result['errors']} in "
            f"{result['previews']} previews | under {ERRORS} | "
            f"{verdict(rate, (rate or 0) < ERRORS)} |"
        ),
        (
            f"| Corrections not live within {LIMIT_HOURS} hours | {late} of "
            f"{result['errors']} | 0 | "
            f"{verdict(result['errors'] or None, not late)} |"
        ),
        "",
        (
            f"Missing posting times: {result['missing_times']}, counted as not on time. "
            f"Still inside {HOURS} hours: {result['pending']}."
        ),
    ]
    if result["agendas"]:
        lines += [
            "",
            "| Meeting | Posted | Hours to live | Result |",
            "| --- | --- | --- | --- |",
        ]
        for a in result["agendas"]:
            lines.append(
                f"| {a['body']}, {a['date']} | {(a['posted'] or 'unknown')[:16]} | "
                f"{'' if a['hours'] is None else a['hours']} | {a['result']} |"
            )
    lines += [
        "",
        (
            "Drafting and review make no paid model calls. Domain and email charges "
            "and owner time are not recorded here."
        ),
        "",
        f"Updated automatically. Last checked {instant(result['checked']):%Y-%m-%d %H:%M %Z}.",
    ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    root = Path("pilot")
    result = evaluate(
        load(root / "state.json", {"documents": {}})["documents"],
        load(root / "reviews.json", []),
        load(root / "corrections.json", []),
        yaml.safe_load(Path("config/pilot.yaml").read_text()),
        GitHub(os.environ["GITHUB_REPOSITORY"]),
        datetime.now(EASTERN).replace(microsecond=0),
    )
    (root / "quality.json").write_text(json.dumps(result, indent=2) + "\n")
    args.report.write_text(report(result))
    print(report(result))


if __name__ == "__main__":
    main()
