import argparse
import json
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import yaml

from sca.models import Meeting
from sca.sources.ri import BASE, agenda_url, details, fetch, listings


def collect(monday, folder, client):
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
            stamp = path.stat().st_mtime
            try:
                detail = details(client, raw, mid)
                stamp = (raw / f"detail-{mid}.html").stat().st_mtime
                if detail.select_one('#HdnCancelMeetingFlag[value="1"]'):
                    errors.append(
                        {"source": source, "body": body, "error": "Cancelled, omitted"}
                    )
                    continue
                cell = detail.select_one("#trMeetingAddress td:nth-of-type(2)")
                location = cell.get_text(" ", strip=True) if cell else None
                agenda = agenda_url(detail)
                if not agenda or not location:
                    missing = [
                        k
                        for k, v in (("agenda", agenda), ("location", location))
                        if not v
                    ]
                    raise ValueError("Missing or unrecognized " + ", ".join(missing))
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
                    )
                )
            )
        output = folder / "meetings.json"
        if output.exists():
            # Replaying the list should not erase text for unchanged filings.
            previous = json.loads(output.read_text())
            existing = {row["source"]: row for row in previous}
            for row in meetings:
                old = existing.get(row["source"])
                if old and {**old, "agenda_text": None} == row:
                    row["agenda_text"] = old["agenda_text"]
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
    parser.add_argument(
        "--claude", action="store_true", help="Use Claude for missing summaries only"
    )
    stages.add_argument(
        "--agendas",
        action="store_true",
        help="Extract agendas from an existing weekly list",
    )
    args = parser.parse_args()
    if args.claude and not args.summaries:
        parser.error("--claude requires --summaries")
    if args.site:
        from sca.build.site import DEFAULT_BASE, build_site

        count = build_site(base=args.base_url or DEFAULT_BASE)
        print(f"Built site/index.html and {count} archived issues")
        return
    if args.week.weekday():
        parser.error("--week must be a Monday")
    folder = Path("data") / args.week.isoformat()
    if args.summaries:
        from functools import partial

        from sca.summaries import build, claude

        if not (folder / "meetings.json").exists():
            parser.error("Run the weekly list and agenda extraction first")
        with httpx.Client() as client:
            ready, issues = build(
                folder, partial(claude, client) if args.claude else None
            )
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
