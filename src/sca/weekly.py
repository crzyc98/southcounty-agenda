"""Run the Saturday pipeline and report partial failures to Actions."""

import json
import os
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from sca.__main__ import collect
from sca.agendas import enrich
from sca.build import council
from sca.build.site import build_site
from sca.daily import gate
from sca.summaries import build, fingerprint, meeting_id
from sca.upcoming import save_upcoming


def council_gate_passed(root=Path("pilot"), *, historical=False):
    """Council pages publish themselves once the automated review gate passes."""
    status = root / "status.json"
    if not status.exists():
        return False
    saved = json.loads(status.read_text())["gate"]
    if not (root / "reviews.json").exists():
        return False
    reviews = read(root, "reviews.json")
    return saved == gate(reviews) and (
        saved["passed"] or (historical and gate(reviews, historical=True)["passed"])
    )


def next_monday(today: date) -> date:
    return today + timedelta(days=7 - today.weekday())


def read(folder, filename):
    return json.loads((folder / filename).read_text())


def warnings(folder):
    problems = []
    for failure in read(folder, "failures.json"):
        problems.append(f"{failure.get('body', 'State listing')}: {failure['error']}")
    reported = set()
    for entry in read(folder, "agendas.json"):
        for failure in entry["errors"]:
            # ClerkBase may list two sessions on one date. Rejecting one while
            # finding the correct session is expected.
            if entry["platform"] == "ClerkBase" and failure["error"].startswith(
                "agenda does not start at"
            ):
                continue
            reported.add(entry["source"])
            problem = f"{entry['body']}: {failure['error']}"
            if not entry["platform"] and failure["error"].startswith(
                "First date in document"
            ):
                problem += (
                    f" — summary withheld. Check official filing {entry['source']}"
                )
            problems.append(problem)
    for item in read(folder, "summaries.json")["meetings"].values():
        if item["status"] == "review" or (
            item["status"] == "unavailable" and item["source"] not in reported
        ):
            problems.append(f"{item['body']}: {item['error']}")
    return problems


def refresh(folder, client, now=None):
    """Collect a week. With `now`, update a saved week that is under way."""
    monday = date.fromisoformat(folder.name)
    kept = {}
    versions = None
    # Collection replaces rows (and removes the old agenda report). Keep the
    # previous verified scans until we can compare the downloaded bytes.
    previous = (
        {row["source"]: row for row in read(folder, "meetings.json")}
        if (folder / "meetings.json").exists()
        else {}
    )
    if now:
        versions = {
            meeting_id(row["source"]): fingerprint(row) for row in previous.values()
        }
        # Fetch everything again, but leave meetings that have started alone.
        shutil.rmtree(folder / "raw", ignore_errors=True)
        kept = {
            entry["source"]: entry
            for entry in read(folder, "agendas.json")
            if f"{entry['date']}T{entry['time']}" <= now
        }
    count, _ = collect(monday, folder, client, now)
    if not count:
        raise RuntimeError(
            "No meetings collected. Check the state portal before publishing."
        )
    enrich(folder, client, kept, previous)
    build(folder, now=now, versions=versions)
    return warnings(folder) + save_upcoming(
        folder, client, datetime.now(ZoneInfo("America/New_York"))
    )


def main():
    mode = os.environ["MODE"]
    data = Path("data")
    if mode == "weekly":
        monday = next_monday(datetime.now(ZoneInfo("America/New_York")).date())
        folder = data / monday.isoformat()
        with httpx.Client(follow_redirects=True, timeout=25) as client:
            problems = refresh(folder, client)
    elif mode in {"test", "publish_saved", "refresh"}:
        folder = max(data.glob("????-??-??/summaries.json")).parent
        now = datetime.now(ZoneInfo("America/New_York"))
        last = date.fromisoformat(folder.name) + timedelta(days=6)
        problems = None
        if mode == "refresh" and now.date() <= last:
            with httpx.Client(follow_redirects=True, timeout=25) as client:
                problems = refresh(folder, client, now.strftime("%Y-%m-%dT%H:%M"))
        if problems is None:
            problems = warnings(folder)
    else:
        raise ValueError("Unknown workflow mode")
    if folder != max(data.glob("????-??-??/summaries.json")).parent:
        raise RuntimeError(
            "A newer digest exists. Refusing to publish a different week."
        )
    public = Path(os.environ["PUBLISH_DIR"])
    previews = council_gate_passed()
    # Preserve source links and correction notices after a post-launch reset.
    councils = previews or council_gate_passed(historical=True)
    published = {}
    if councils:
        council.build(
            output=public / "council",
            digest=True,
            venues=council.notice_venues(data),
            published=published,
            previews=previews,
        )
    build_site(data, public, os.environ["SITE_URL"], councils, published=published)
    report = f"## Week of {folder.name}\n\n{len(problems)} source or review warnings\n"
    for problem in problems:
        report += "    " + " ".join(problem.split())[:400] + "\n"
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write(report)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        print(f"week={folder.name}", file=output)
        # Only queued drafts are expected. A refresh must still report
        # conflicting dates, missing sources and failed validation.
        count = len(problems)
        if mode == "refresh":
            saved = read(folder, "summaries.json")
            count -= sum(
                item["status"] == "review"
                and item.get("error") == "Summary pending editorial review."
                and key in saved.get("midweek", {})
                for key, item in saved["meetings"].items()
            )
        print(f"warnings={count}", file=output)


if __name__ == "__main__":
    main()
