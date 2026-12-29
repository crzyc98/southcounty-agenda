"""Supplement weekly rows with dated state filings and official council calendars."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import yaml
from bs4 import BeautifulSoup

from sca.build.public import CONFLICT
from sca.download import download
from sca.events import EASTERN, parse_ics
from sca.pilot_http import Fetcher
from sca.sources import docx, pdf, ri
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
    return mid == 1097058 or ri.annual_calendar(detail)


def document_problem(client, raw, url, day):
    """ "schedule" for a yearly schedule, "conflict" for another first date, or None.

    The same checks the weekly list uses. A document that cannot be fetched or
    read is left unflagged, since nothing is known about its date.
    """
    try:
        content = download(client, raw, url)
        extractor = docx.extract if docx.is_docx(content) else pdf.extract
        text = extractor(content, {"date": day})
    except pdf.DateConflict as exc:
        return "schedule" if pdf.yearly_schedule(exc.text, day) else "conflict"
    except Exception:  # noqa: BLE001 - PDF parsers raise many types
        return None
    return "schedule" if pdf.yearly_schedule(text, day) else None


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
    report = folder / "agendas.json"
    if report.exists():
        # The weekly list already left these out.
        known |= {
            r["source"] for r in json.loads(report.read_text()) if r.get("schedule")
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
            agenda = agenda_url(detail)
            cancelled = bool(detail.select_one('#HdnCancelMeetingFlag[value="1"]'))
            problem = (
                document_problem(client, raw, agenda, start.date().isoformat())
                if agenda and not cancelled
                else None
            )
            if problem == "schedule":
                continue
            rows.append(
                {
                    "town": town,
                    "body": body.removeprefix(town + " "),
                    "start": start.replace(tzinfo=EASTERN).isoformat(),
                    "source": source,
                    "agenda": agenda,
                    "cancelled": cancelled,
                    "date_conflict": problem == "conflict",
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
    rows = [
        {**m["public"], "cancelled": m["cancelled"], "doc": m["doc"]} for m in meetings
    ]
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
                # Rows from the 30-day listing carry only a date check.
                "doc": "posted document" if row.get("date_conflict") else "agenda",
                "caution": CONFLICT if row.get("date_conflict") else None,
                **row,
                "when": start.strftime("%A, %B %-d, %Y · %-I:%M %p"),
            },
        )
    return sorted(found.values(), key=lambda r: r["start"]), checked if fresh else None
