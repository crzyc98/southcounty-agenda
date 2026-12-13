"""Render saved weekly digests without contacting any meeting source."""

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from sca.summaries import fingerprint, meeting_id

DEFAULT_BASE = "https://southcounty-agenda.pages.dev/"
LATER = re.compile(r"schedul|advertis|later hearing", re.IGNORECASE)
COLORS = {
    "Charlestown": "#2e7d4f",
    "Exeter": "#5b6b2a",
    "Hopkinton": "#8a5a2b",
    "Narragansett": "#1f6fb2",
    "New Shoreham": "#b23a6b",
    "North Kingstown": "#0a7f8c",
    "Richmond": "#c9721b",
    "South Kingstown": "#3d4fa8",
    "Westerly": "#a33b2b",
}


def listing(names):
    """A, B and C."""
    names = list(names)
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def place(location):
    """A venue and street, without the state, ZIP code or stray portal fragments."""
    if not location:
        return None
    parts = [p.strip() for p in re.sub(r"\b\d{5}(-\d{4})?\b", "", location).split(",")]
    return ", ".join(p for p in parts if len(p) > 1 and p.upper() != "RI") or None


def web_url(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise ValueError(f"Expected a web URL, got {url!r}")
    return url


def load_week(path):
    digest = json.loads(path.read_text())
    week = path.parent.name
    start = date.fromisoformat(week)
    if digest["week"] != week or start.weekday() != 0:
        raise ValueError(f"Invalid digest week {week}")
    rows = json.loads((path.parent / "meetings.json").read_text())
    saved = digest["meetings"]
    by_id = {meeting_id(row["source"]): row for row in rows}
    if len(by_id) != len(rows) or set(saved) != set(by_id):
        raise ValueError(f"Rebuild summaries for {week} before rendering")
    meetings = {}
    for row in sorted(rows, key=lambda r: (r["date"], r["time"])):
        key = meeting_id(row["source"])
        entry = saved[key]
        if entry["status"] == "duplicate":
            original = entry["duplicate_of"]
            if saved[original]["status"] == "duplicate" or fingerprint(
                by_id[original]
            ) != fingerprint(row):
                raise ValueError(f"Duplicate changed for {key}")
            continue
        ready = entry["status"] == "ready"
        if ready and entry["fingerprint"] != fingerprint(row):
            raise ValueError(f"Stale summary for {key}")
        when = datetime.fromisoformat(row["date"] + "T" + row["time"])
        offset = (when.date() - start).days
        if not 0 <= offset < 7 or not key.isdecimal():
            raise ValueError(f"Invalid meeting {key} in {week}")
        town = row["town"]
        body = row["body"].removeprefix(town + " ")
        bullets = entry["bullets"] if ready else []
        # The badge needs a bullet about a hearing at this meeting, not a later one.
        about = next(
            (b for b in bullets if "hearing" in b.lower() and not LATER.search(b)),
            None,
        )
        hearing = ready and "hearing" in entry["flags"] and about is not None
        # A hearing badge sits above the bullet about the hearing.
        lead = about or (bullets[0] if bullets else None)
        meetings[key] = {
            "id": key,
            "town": town,
            "body": body,
            "location": place(row["location"]),
            "url": web_url(row["agenda_url"] or row["source"]),
            "link": "View agenda" if row["agenda_url"] else "View meeting notice",
            "day": offset,
            "time": when.strftime("%-I:%M %p"),
            "when": when.strftime("%a, %b %-d · %-I:%M %p"),
            "pending": entry["status"] == "review",
            "bullets": bullets,
            "lead": lead,
            "rest": [b for b in bullets if b is not lead],
            "names_town": town in body,
            "hot": ready and key in digest["worth_watching"],
            "hearing": hearing,
        }
    end = start + timedelta(days=6)
    if start.year != end.year:
        label = f"{start:%B %-d, %Y} – {end:%B %-d, %Y}"
    elif start.month != end.month:
        label = f"{start:%B %-d} – {end:%B %-d, %Y}"
    else:
        label = f"{start:%B %-d}–{end:%-d, %Y}"
    days = [
        {
            "offset": i,
            "iso": day.isoformat(),
            "num": day.day,
            "name": f"{day:%A}",
            "short": f"{day:%a}",
            "month": f"{day:%b}",
        }
        for i in range(7)
        if i < 5 or any(m["day"] == i for m in meetings.values())
        for day in [start + timedelta(days=i)]
    ]
    return {
        "week": week,
        "label": label,
        "days": days,
        "meetings": list(meetings.values()),
        "counts": {t: sum(m["town"] == t for m in meetings.values()) for t in COLORS},
        "quiet": [
            t for t in COLORS if not any(m["town"] == t for m in meetings.values())
        ],
        "watch": [
            meetings[k]
            for k in digest["worth_watching"]
            if k in meetings and meetings[k]["hot"]
        ],
    }


def build_site(
    data=Path("data"), output=Path("site"), base=DEFAULT_BASE, councils=False
):
    base = web_url(base).rstrip("/") + "/"
    weeks = [
        load_week(p)
        for p in sorted(data.glob("????-??-??/summaries.json"), reverse=True)
    ]
    if not weeks:
        raise ValueError("No saved weekly digests")
    env = Environment(
        loader=FileSystemLoader("templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["listing"] = listing
    env.globals.update(
        base=base, town_names=list(COLORS), weeks=weeks, councils=councils
    )
    page = env.get_template("index.html")
    for issue in weeks:
        directory = output / "archive" / issue["week"]
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "index.html").write_text(
            page.render(**issue, root="../../", archive=True)
        )
    (output / "index.html").write_text(page.render(**weeks[0], root="", archive=False))
    for name in ["feed.xml", "favicon.svg"]:
        (output / name).write_text(env.get_template(name).render())
    return len(weeks)
