"""Run the Saturday pipeline and report partial failures to Actions."""

import json
import os
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import httpx
import yaml

from sca import accuracy, digest
from sca.__main__ import collect
from sca.agendas import enrich
from sca.build import council
from sca.build.site import build_site, load_week
from sca.delivery import deliver
from sca.panel import gate
from sca.summaries import build, fingerprint, meeting_id
from sca.upcoming import save_upcoming


def council_gate_passed(root=Path("pilot")):
    """Council pages publish themselves once the automated review gate passes."""
    status = root / "status.json"
    if not status.exists():
        return False
    saved = json.loads(status.read_text())["gate"]
    if not (root / "reviews.json").exists():
        return False
    reviews = read(root, "reviews.json")
    return saved == gate(reviews) and saved["passed"]


def next_monday(today: date) -> date:
    return today + timedelta(days=7 - today.weekday())


def expected_monday(today: date) -> date:
    """The week a refresh should cover. On Sunday that is the coming week."""
    if today.weekday() == 6:
        return next_monday(today)
    return today - timedelta(days=today.weekday())


def read(folder, filename):
    return json.loads((folder / filename).read_text())


def warnings(folder):
    problems = []
    for failure in read(folder, "failures.json"):
        problems.append(f"{failure.get('body', 'State listing')}: {failure['error']}")
    try:
        meetings = read(folder, "meetings.json")
    except (FileNotFoundError, KeyError):
        meetings = []
    annual = {row["source"] for row in meetings if row.get("annual_calendar") is True}
    handled = set()
    for entry in read(folder, "agendas.json"):
        for failure in entry["errors"]:
            # ClerkBase may list two sessions on one date. Rejecting one while
            # finding the correct session is expected.
            if entry["platform"] == "ClerkBase" and failure["error"].startswith(
                "agenda does not start at"
            ):
                continue
            handled.add(entry["source"])
            date_conflict = failure["error"].startswith("First date in document")
            # An annual schedule can start on another date. Keep the site caution
            # without alerting again for the unavailable summary.
            if date_conflict and entry["source"] in annual:
                continue
            problem = f"{entry['body']}: {failure['error']}"
            if not entry["platform"] and date_conflict:
                problem += (
                    f" — summary withheld. Check official filing {entry['source']}"
                )
            problems.append(problem)
    for item in read(folder, "summaries.json")["meetings"].values():
        if item["status"] == "review" or (
            item["status"] == "unavailable" and item["source"] not in handled
        ):
            problems.append(f"{item['body']}: {item['error']}")
    return problems


def refresh(folder, client, now=None):
    """Collect a week. With `now`, update a saved week or recover a missed one."""
    monday = date.fromisoformat(folder.name)
    saved = (folder / "summaries.json").exists()
    # The state lists only upcoming meetings, so a week first collected after it
    # began may lack its earlier ones. Record that for the pages.
    listed_from = now if now and not saved and now[:10] >= folder.name else None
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
        # Without saved summaries, every upcoming filing still needs a draft.
        versions = (
            {meeting_id(row["source"]): fingerprint(row) for row in previous.values()}
            if saved
            else {}
        )
        # Fetch everything again, but leave meetings that have started alone.
        shutil.rmtree(folder / "raw", ignore_errors=True)
        if saved:
            kept = {
                entry["source"]: entry
                for entry in read(folder, "agendas.json")
                if f"{entry['date']}T{entry['time']}" <= now
            }
    count, failures = collect(monday, folder, client, now)
    # A week under way can run out of meetings. Any failure means we cannot tell.
    if not count and (failures or not now):
        raise RuntimeError(
            "No meetings collected. Check the state portal before publishing."
        )
    enrich(folder, client, kept, previous)
    build(folder, now=now, versions=versions, listed_from=listed_from)
    return warnings(folder) + save_upcoming(
        folder, client, datetime.now(ZoneInfo("America/New_York"))
    )


def awaiting_previews(folder):
    """Whether a recovered week is still waiting for its first drafts."""
    digest_data = read(folder, "summaries.json")
    return bool(digest_data.get("midweek")) and not any(
        item["status"] == "ready" for item in digest_data["meetings"].values()
    )


def sunday_edition(folder, collected, public, base, now, store=None):
    """Save today's edition in `store`, or rehearse it privately without one.

    Returns a report line and any problem. The weekly site must publish either way.
    """
    with TemporaryDirectory() as scratch:
        target = store or Path(scratch)
        try:
            edition = digest.prepare_edition(
                load_week(folder / "summaries.json"),
                collected,
                store=target,
                site_root=public,
                base_url=base,
                now=now,
            )
            if edition is None:
                return "Delivery has started. The saved edition is unchanged.", []
            email = (target / edition["date"] / "email.html").read_text()
            result = deliver(
                edition,
                email,
                ledger_path=target / "sends.json",
                now=now,
                simulate=True,
            )
            if result["status"] != "simulated":
                raise ValueError(f"Delivery check returned {result['status']}")
        except (ValueError, KeyError, TypeError, OSError) as exc:
            return "Not built.", [f"Sunday edition: {type(exc).__name__}: {exc}"]
    counts = ", ".join(
        f"{len(edition[name])} {name}"
        for name in ("decisions", "deadlines", "outcomes", "events")
    )
    return f"{'Saved' if store else 'Rehearsed privately'}: {counts}.", []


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
        if mode == "refresh":
            # A failed Saturday build leaves no folder for this week. Collect it
            # now instead of refreshing or republishing the week before.
            folder = max(folder, data / expected_monday(now.date()).isoformat())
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
    councils = council_gate_passed()
    published = {}
    collected = {}
    if councils:
        council.build(
            output=public / "council",
            digest=True,
            venues=council.notice_venues(data),
            published=published,
            collected=collected,
        )
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    enabled = accuracy.enabled(settings, "digest")
    base = os.environ["SITE_URL"]
    build_site(
        data,
        public,
        base,
        councils,
        published=published,
        council_meetings=collected.get("meetings", []),
        council_previews={
            m["id"]: m["preview"]
            for m in collected.get("meetings", [])
            if m.get("id") and m.get("preview")
        },
        email_signup=settings["email"]["subscribe_url"] if enabled else None,
    )
    if enabled and not accuracy.enabled(settings, "events"):
        collected["events"] = []
    store = Path("pilot/digest")
    sunday = None
    today = datetime.now(ZoneInfo("America/New_York"))
    if mode == "refresh" and today.weekday() == 6:
        if awaiting_previews(folder):
            # An edition can be sent only once, so never build it without previews.
            # The midweek runbook starts another refresh after drafting.
            sunday = "Waiting for previews. Refresh again after they are merged."
        else:
            sunday, failed = sunday_edition(
                folder, collected, public, base, today, store if enabled else None
            )
            problems = problems + failed
    if enabled:
        digest.publish_archive(
            store,
            public,
            base,
            audio_enabled=accuracy.enabled(settings, "audio_briefing"),
        )
    report = f"## Week of {folder.name}\n\n{len(problems)} source or review warnings\n"
    for problem in problems:
        report += "    " + " ".join(problem.split())[:400] + "\n"
    if sunday:
        report += f"\nSunday edition: {sunday}\n"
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
