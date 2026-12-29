import argparse
import json
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import yaml

from sca.models import Meeting
from sca.sources.ri import (
    BASE,
    agenda_url,
    details,
    fetch,
    listings,
)
from sca.upcoming import annual_calendar


def collect(monday, folder, client, now=None):
    """Save the week's state listings. With `now`, refresh a week under way.

    The state lists only upcoming meetings, so a refresh keeps saved meetings
    that have already started and replaces the rest with the current listing.
    """
    towns = yaml.safe_load(Path("config/towns.yaml").read_text())
    raw = folder / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    errors = []
    meetings = []
    url = BASE + "/openmeetings"
    try:
        path = raw / "upcoming.html"
        page = fetch(client, path, url)
        entries = list(listings(page, monday, towns, errors))
    except (httpx.HTTPError, ValueError) as exc:
        errors.append({"source": url, "error": str(exc)})
    else:
        for town, body, start, source, mid in entries:
            location = agenda = None
            cancelled = annual = False
            verified = False
            stamp = path.stat().st_mtime
            try:
                detail = details(client, raw, mid)
                stamp = (raw / f"detail-{mid}.html").stat().st_mtime
                cancelled = bool(detail.select_one('#HdnCancelMeetingFlag[value="1"]'))
                cell = detail.select_one("#trMeetingAddress td:nth-of-type(2)")
                location = cell.get_text(" ", strip=True) if cell else None
                agenda = agenda_url(detail)
                annual = annual_calendar(detail, mid)
                if not cancelled and (not agenda or not location):
                    missing = [
                        k
                        for k, v in (("agenda", agenda), ("location", location))
                        if not v
                    ]
                    raise ValueError("Missing or unrecognized " + ", ".join(missing))
                verified = True
            except (httpx.HTTPError, ValueError) as exc:
                errors.append({"source": source, "body": body, "error": str(exc)})
            meetings.append(
                asdict(
                    Meeting(
                        town,
                        body,
                        start.date().isoformat(),
                        start.strftime("%H:%M"),
                        location,
                        agenda,
                        None,
                        source,
                        datetime.fromtimestamp(stamp, UTC).isoformat(),
                        cancelled,
                    )
                )
            )
            if annual:
                # Saved only when set, so other rows stay as they were.
                meetings[-1]["annual_calendar"] = True
            meetings[-1]["verified_at"] = (
                meetings[-1]["fetched_at"] if verified else None
            )
        output = folder / "meetings.json"
        if output.exists():
            # Replaying the list should not erase text for unchanged filings.
            previous = json.loads(output.read_text())
            existing = {row["source"]: row for row in previous}
            for row in meetings:
                old = existing.get(row["source"])
                if (
                    old
                    and not row["verified_at"]
                    and all(old[k] == row[k] for k in ("date", "time", "body"))
                ):
                    row["verified_at"] = old.get("verified_at")
                if old and {**old, "agenda_text": None} == row:
                    row["agenda_text"] = old["agenda_text"]
            if now:
                # Meetings that have started are history. Keep them as saved.
                started = [
                    row for row in previous if f"{row['date']}T{row['time']}" <= now
                ]
                done = {row["source"] for row in started}
                listed = {row["source"] for row in meetings}
                for row in previous:
                    if row["source"] not in done | listed:
                        errors.append(
                            {
                                "source": row["source"],
                                "body": row["body"],
                                "error": "No longer listed by the state, omitted",
                            }
                        )
                meetings = started + [
                    row for row in meetings if row["source"] not in done
                ]
            if previous != meetings:
                (folder / "agendas.json").unlink(missing_ok=True)
        save(output, meetings)
    save(folder / "failures.json", errors)
    return len(meetings), len(errors)


def save(path, data):
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def main():
    today = datetime.now(ZoneInfo("America/New_York")).date()
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--week",
        type=date.fromisoformat,
        default=today + timedelta(days=7 - today.weekday()),
    )
    stages = parser.add_mutually_exclusive_group()
    stages.add_argument(
        "--site",
        action="store_true",
        help="Build the latest saved digest and all archives",
    )
    parser.add_argument(
        "--base-url", help="Public site root for canonical and RSS links"
    )
    stages.add_argument(
        "--summaries",
        action="store_true",
        help="Build or recheck the saved weekly digest",
    )
    stages.add_argument(
        "--agendas",
        action="store_true",
        help="Extract agendas from an existing weekly list",
    )
    args = parser.parse_args()
    if args.site:
        from sca.build.site import DEFAULT_BASE, build_site

        count = build_site(base=args.base_url or DEFAULT_BASE)
        print(f"Built site/index.html and {count} archived issues")
        return
    if args.week.weekday():
        parser.error("--week must be a Monday")
    folder = Path("data") / args.week.isoformat()
    if args.summaries:
        from sca.summaries import build

        if not (folder / "meetings.json").exists():
            parser.error("Run the weekly list and agenda extraction first")
        ready, issues = build(folder)
        print(f"{folder}: {ready} summaries, {issues} need review")
        if issues:
            raise SystemExit(1)
        return
    with httpx.Client(timeout=20, follow_redirects=True) as client:
        if args.agendas:
            from sca.agendas import enrich

            if not (folder / "meetings.json").exists():
                parser.error("Run the weekly list first")
            total, failures = enrich(folder, client)
        else:
            total, failures = collect(args.week, folder, client)
    print(f"{folder}: {total} meetings, {failures} failures")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
