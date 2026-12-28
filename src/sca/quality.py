"""Measure how quickly and accurately previews reach readers (#38).

Covers agendas first posted in the last four weeks, for every body with previews
switched on. An agenda counts as on time when the live site was confirmed with
its first approved preview within 24 hours of posting. A missing posting time
counts against the result. This only reports. It never holds back a page.
"""

import argparse
import json
import os
from datetime import date, datetime, time, timedelta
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
BUDGET_USD = 30.0  # monthly operating cost must stay below this


def load_costs(path):
    """Read recurring operating charges from YAML, or None if no file exists."""
    if not path or not path.exists():
        return None
    data = yaml.safe_load(path.read_text())
    if data is None:
        return None
    if not isinstance(data, dict):
        raise TypeError("Expected a mapping in operating costs config")
    return data


def summarize_costs(costs, today):
    """Compute active monthly operating charges as of `today`.

    Returns budget_usd, monthly_cost_usd (None when no active charges are
    recorded so unrecorded costs never falsely pass) and active item breakdown.
    """
    if not costs:
        return {"budget_usd": BUDGET_USD, "monthly_cost_usd": None, "items": []}
    budget = costs.get("budget_usd", BUDGET_USD)
    if isinstance(budget, bool) or not isinstance(budget, int | float) or budget <= 0:
        raise ValueError("Operating cost budget_usd must be a positive number")
    budget = round(float(budget), 2)
    raw_items = costs.get("items", [])
    if not isinstance(raw_items, list):
        raise TypeError("Operating cost items must be a list")

    active = []
    total = 0.0
    for entry in raw_items:
        if not isinstance(entry, dict):
            raise TypeError("Each operating cost item must be a mapping")
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Each operating cost item needs a non-empty name")
        has_monthly = "monthly_usd" in entry
        has_annual = "annual_usd" in entry
        if has_monthly == has_annual:
            raise ValueError(
                f"Cost item {name!r} must set exactly one of monthly_usd or annual_usd"
            )
        raw_amount = entry["monthly_usd"] if has_monthly else entry["annual_usd"]
        if (
            isinstance(raw_amount, bool)
            or not isinstance(raw_amount, int | float)
            or raw_amount < 0
        ):
            raise ValueError(f"Cost item {name!r} amount must be non-negative")
        since = entry.get("since")
        until = entry.get("until")
        if since is not None and today < date.fromisoformat(str(since)):
            continue
        if until is not None and today > date.fromisoformat(str(until)):
            continue
        monthly = float(raw_amount) if has_monthly else float(raw_amount) / 12.0
        total += monthly
        item = {"name": name.strip(), "monthly_usd": round(monthly, 2)}
        if has_annual:
            item["annual_usd"] = round(float(raw_amount), 2)
        active.append(item)

    return {
        "budget_usd": budget,
        "monthly_cost_usd": round(total, 2) if active else None,
        "items": active,
    }


def posted(doc):
    """Posting time in Eastern. Town and state stamps without an offset are local."""
    value = doc.get("first_posted") or doc.get("posted_at")
    if not value:
        return None
    stamp = datetime.fromisoformat(value)
    return stamp.astimezone(EASTERN) if stamp.tzinfo else stamp.replace(tzinfo=EASTERN)


def owner_work(costs, start, today):
    """Count routine minutes on completed Eastern dates in the reporting window."""
    entries = (costs or {}).get("routine_owner_minutes", {})
    if not isinstance(entries, dict):
        raise TypeError("routine_owner_minutes must map dates to minutes")
    recorded = {}
    for key, minutes in entries.items():
        day = date.fromisoformat(str(key))
        if day in recorded or type(minutes) is not int or not 0 <= minutes <= 1440:
            raise ValueError(f"Invalid or duplicate routine owner minutes for {day}")
        recorded[day] = minutes
    values = [m for day, m in recorded.items() if start <= day < today]
    return {
        "minutes": sum(values) if values else None,
        "recorded_days": len(values),
        "days": max(0, (today - start).days),
    }


def evaluate(documents, reviews, corrections, settings, github, now, *, costs=None):
    now = now.astimezone(EASTERN)
    start = max(
        datetime.combine(FIRST_WEEK, time.min, EASTERN), now - timedelta(days=DAYS)
    )
    runs = github.weekly_runs()
    check = live_checker(github)

    versions = {}
    first = {}
    for review in reviews:
        if approved(review):
            stamp = instant(review["reviewed_at"])
            key = review["meeting_id"]
            version = (key, review.get("sha256"))
            versions[version] = min(stamp, versions.get(version, stamp))
            first[key] = min(stamp, first.get(key, stamp))

    def live(meeting):
        """When the first site build after approval was confirmed live."""
        if meeting not in versions:
            return None
        return next(
            (
                instant(check(run))
                for run in runs
                if instant(run["created_at"]) >= versions[meeting] and check(run)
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
        meeting = subject(doc)["meeting_id"]
        shown = live((meeting, doc.get("sha256")))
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
                "meeting_id": meeting,
                "sha256": doc.get("sha256"),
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
    cost_summary = summarize_costs(costs, now.date())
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
        "budget_usd": cost_summary["budget_usd"],
        "monthly_cost_usd": cost_summary["monthly_cost_usd"],
        "cost_items": cost_summary["items"],
        "owner_work": owner_work(costs, start.date(), now.date()),
        "agendas": agendas,
    }


def report(result):
    def verdict(value, met):
        return "no data yet" if value is None else "met" if met else "not met"

    percent, rate = result["percent"], result["errors_per_100"]
    late = result["late_corrections"]
    budget = result.get("budget_usd", BUDGET_USD)
    cost = result.get("monthly_cost_usd")
    cost_items = result.get("cost_items", [])
    work = result.get("owner_work")
    owner_label, owner_status = "not recorded", "no data yet"
    if work and work["minutes"] is not None:
        owner_label = f"{work['minutes']} min ({work['recorded_days']} of {work['days']} days recorded)"
        if work["minutes"]:
            owner_status = "not met"
        elif work["recorded_days"] == work["days"]:
            owner_status = "met"
        else:
            owner_status = "incomplete"
    budget_label = f"${int(budget)}" if float(budget).is_integer() else f"${budget:.2f}"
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
        (
            "| Monthly operating cost | "
            + ("not recorded" if cost is None else f"${cost:.2f}")
            + f" | under {budget_label} | "
            + f"{verdict(cost, (cost if cost is not None else budget) < budget)} |"
        ),
        f"| Routine owner work | {owner_label} | 0 min | {owner_status} |",
        "",
        (
            f"Missing posting times: {result['missing_times']}, counted as not on time. "
            f"Still inside {HOURS} hours: {result['pending']}."
        ),
    ]
    if cost_items:
        breakdown = ", ".join(
            f"{item['name']} (${item['monthly_usd']:.2f}/mo)" for item in cost_items
        )
        lines += ["", f"Recorded monthly costs: {breakdown}."]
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
    cost_note = "Drafting and review make no paid model calls. "
    if cost is None:
        cost_note += "Record domain and email charges in config/costs.yaml. "
    cost_note += (
        "Record routine owner minutes for completed Eastern dates in config/costs.yaml."
    )
    lines += [
        "",
        cost_note,
        "",
        f"Updated automatically. Last checked {instant(result['checked']):%Y-%m-%d %H:%M %Z}.",
    ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--costs", type=Path, default=Path("config/costs.yaml"))
    args = parser.parse_args()
    root = Path("pilot")
    result = evaluate(
        load(root / "state.json", {"documents": {}})["documents"],
        load(root / "reviews.json", []),
        load(root / "corrections.json", []),
        yaml.safe_load(Path("config/pilot.yaml").read_text()),
        GitHub(os.environ["GITHUB_REPOSITORY"]),
        datetime.now(EASTERN).replace(microsecond=0),
        costs=load_costs(args.costs),
    )
    (root / "quality.json").write_text(json.dumps(result, indent=2) + "\n")
    args.report.write_text(report(result))
    print(report(result))


if __name__ == "__main__":
    main()
