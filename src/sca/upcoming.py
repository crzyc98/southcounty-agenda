"""Supplement weekly rows with dated state filings and official council calendars."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import yaml
from bs4 import BeautifulSoup

from sca.events import EASTERN, parse_ics
from sca.pilot_http import Fetcher
from sca.sources.ri import BASE, agenda_url, details, listings

CALENDARS = {
    "Narragansett": ("www.narragansettri.gov", 21),
    "North Kingstown": ("www.northkingstownri.gov", 34),
}


def council_dates(get, town, host, category):
    calendar = f"https://{host}/Calendar.aspx"
    url = f"https://{host}/common/modules/iCalendar/iCalendar.aspx?catID={category}&feed=calendar"
    feed = {
        "id": town,
        "town": town,
        "category": "government",
        "organizer": town,
        "organizer_url": calendar,
    }
    for item in parse_ics(get(url).decode("utf-8-sig"), feed):
        if item["all_day"] or item["title"].casefold() not in {
            "town council",
            "town council meeting",
            "regular town council meeting",
        }:
            continue
        if item["id"].isdecimal():
            yield {
                "town": town,
                "body": "Town Council",
                "start": item["starts"],
                "source": f"{calendar}?EID={item['id']}",
                "agenda": None,
                "cancelled": False,
            }


def annual_calendar(detail, mid):
    # Richmond Planning Board marked No, but its entire agenda reads
    # "Publishing the 2027 Annual Calendar." Do not suppress other Jan 1 dates.
    field = detail.select_one("#trMeetingAnnualCalendar")
    return mid == 1097058 or bool(
        field and field.get_text(" ", strip=True).casefold().endswith("yes")
    )


def save_upcoming(folder, client, now):
    """Reuse the state listing already downloaded by the weekly refresh."""
    raw = folder / "raw"
    page = BeautifulSoup(
        (raw / "upcoming.html").read_bytes(), "html.parser", from_encoding="utf-8"
    )
    towns = yaml.safe_load(Path("config/towns.yaml").read_text())
    errors = []
    rows = []
    known = {
        row["source"] for row in json.loads((folder / "meetings.json").read_text())
    }
    seen = set()
    for town, body, start, source, mid in listings(
        page, now.date(), towns, errors, days=30
    ):
        if source in known or mid in seen or start.replace(tzinfo=EASTERN) <= now:
            continue
        if not source.startswith(BASE + "/"):
            continue
        seen.add(mid)
        try:
            detail = details(client, raw, mid)
            if annual_calendar(detail, mid):
                continue
            if not detail.select_one("#trMeetingAddress, #HdnCancelMeetingFlag"):
                raise ValueError("Unrecognized notice")
            rows.append(
                {
                    "town": town,
                    "body": body.removeprefix(town + " "),
                    "start": start.replace(tzinfo=EASTERN).isoformat(),
                    "source": source,
                    "agenda": agenda_url(detail),
                    "cancelled": bool(
                        detail.select_one('#HdnCancelMeetingFlag[value="1"]')
                    ),
                }
            )
        except (ValueError, httpx.HTTPError) as exc:
            errors.append({"error": f"State meeting {mid}: {exc}"})
    get = Fetcher(client, raw / "calendar", ttl=0)
    calendars = []
    for town, (host, category) in CALENDARS.items():
        try:
            calendars.extend(council_dates(get, town, host, category))
        except (ValueError, httpx.HTTPError) as exc:
            errors.append({"error": f"{town} calendar: {exc}"})
    end = now.date() + timedelta(days=30)
    snapshot = {
        "checked": now.isoformat(),
        "state": rows,
        "towns": [
            r
            for r in calendars
            if now < datetime.fromisoformat(r["start"])
            and datetime.fromisoformat(r["start"]).date() < end
        ],
    }
    (folder / "upcoming.json").write_text(json.dumps(snapshot, indent=2) + "\n")
    return [f"Coming up: {e['error']}" for e in errors]


def coming_up(folder, meetings, now):
    path = folder / "upcoming.json"
    snapshot = json.loads(path.read_text()) if path.exists() else None
    checked = datetime.fromisoformat(snapshot["checked"]) if snapshot else None
    fresh = checked and timedelta(0) <= now - checked <= timedelta(days=2)
    rows = [{**m["public"], "cancelled": m["cancelled"]} for m in meetings]
    if fresh:
        rows.extend(snapshot["state"])
    # A state cancellation or changed start time overrides a town calendar.
    council_days = {
        (r["town"], r["start"][:10])
        for r in rows
        if "town council" in r["body"].casefold()
    }
    if fresh:
        rows.extend(
            r
            for r in snapshot["towns"]
            if (r["town"], r["start"][:10]) not in council_days
        )
    found = {}
    for row in rows:
        start = datetime.fromisoformat(row["start"]).astimezone(EASTERN)
        if (
            row["cancelled"]
            or start <= now
            or start.date() >= now.date() + timedelta(days=30)
        ):
            continue
        if not row["source"].startswith("https://"):
            continue
        found.setdefault(
            row["source"],
            {
                # Only weekly listings have a posted document checked for its date.
                "date_conflict": False,
                **row,
                "when": start.strftime("%A, %B %-d, %Y · %-I:%M %p"),
            },
        )
    return sorted(found.values(), key=lambda r: r["start"]), checked if fresh else None
