"""Render council pages from the reviewed pipeline state. Offline and unpublished.

Only previews that passed independent review are shown. Every other meeting
links to the agenda the town posted.
"""

import argparse
import json
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from sca.build.site import filing_id, listing, place, web_url


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def long_date(value):
    day = date.fromisoformat(value[:10])
    return f"{day:%A, %B} {day.day}, {day.year}"


def short_date(value):
    day = date.fromisoformat(value[:10])
    return f"{day:%b}. {day.day}" if len(f"{day:%B}") > 5 else f"{day:%B} {day.day}"


def meeting(doc):
    clock = (doc.get("state") or {}).get("time") or doc.get("time")
    when = long_date(doc["date"])
    if clock:
        hour, minute = map(int, clock.split(":"))
        when += f" · {hour % 12 or 12}:{minute:02} {'AM' if hour < 12 else 'PM'}"
    shown = doc.get("preview") if doc.get("status") == "reviewed" else None
    # Only reviewed sentences are shown. Agenda titles can name private residents,
    # so items left as titles are counted, never printed.
    items = shown["items"] if shown else []
    label = None
    if shown:
        label = (
            f"AI preview · written {short_date(shown['generated_on'])} from the agenda"
            f" retrieved {short_date(doc['versions'][-1]['seen'])}"
            f" (version {doc['sha256'][:8]}) · may contain errors"
            " · not a record of what happened"
        )
    town = slug(doc["town"])
    return {
        "town": doc["town"],
        "town_slug": town,
        "body": doc["body"],
        "date": doc["date"],
        "day": long_date(doc["date"]),
        "month": f"{date.fromisoformat(doc['date'][:10]):%b}",
        "dom": date.fromisoformat(doc["date"][:10]).day,
        "when": when,
        "path": f"{town}/{doc['date']}-{(clock or 'agenda').replace(':', '')}/",
        "url": web_url(doc["url"]),
        "state_url": web_url(doc["state"]["source"]) if doc.get("state") else None,
        "revised": doc.get("revised", False),
        "preview": shown,
        "summaries": [i["line"] for i in items if i["kind"] == "summary"],
        "unsummarized": sum(
            i["kind"] != "summary" and not i["line"].rstrip().endswith("None")
            for i in items
        ),
        "clock": clock or "",
        "label": label,
    }


def notice_venues(data):
    """Use the newest saved notice for each filing, even if its venue was removed."""
    venues = {}
    for summary in sorted(data.glob("????-??-??/summaries.json")):
        for row in json.loads(summary.with_name("meetings.json").read_text()):
            if key := filing_id(row["source"]):
                venues[key] = None if row.get("cancelled") else row.get("location")
    return venues


def build(
    root=Path("pilot"),
    output=Path("site-council"),
    today=None,
    settings=None,
    digest=False,
    *,
    venues=None,
    published=None,
):
    today = (today or datetime.now(ZoneInfo("America/New_York")).date()).isoformat()
    settings = settings or yaml.safe_load(Path("config/pilot.yaml").read_text())
    documents = json.loads((root / "state.json").read_text())["documents"]
    path = root / "corrections.json"
    corrections = json.loads(path.read_text()) if path.exists() else []
    meetings = sorted(
        (meeting(doc) for doc in documents.values()),
        key=lambda m: (m["date"], m["clock"], m["path"]),
    )
    # A town can have several meetings on one day. Never infer a match from
    # the town, date, clock or page slug alone.
    paths = Counter(m["path"] for m in meetings)
    for m in meetings:
        m["id"] = filing_id(m["state_url"])
        m["corrections"] = [c for c in corrections if c["url"] == m["url"]]
    filings = Counter(m["id"] for m in meetings)
    for m in meetings:
        key = m["id"]
        if not key or filings[key] > 1 or paths[m["path"]] > 1:
            m["id"] = None
            continue
        if venue := place((venues or {}).get(key)):
            m["when"] += f" · {venue}"
    env = Environment(
        loader=FileSystemLoader("templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["listing"] = listing
    env.globals.update(
        town_links=[(town, slug(town)) for town in settings["towns"]],
        digest=digest,  # link back to the weekly digest when published beside it
    )

    def write(target, template, root_path, **context):
        file = output / target / "index.html"
        file.parent.mkdir(parents=True, exist_ok=True)
        page = env.get_template(f"council/{template}.html")
        file.write_text(page.render(root=root_path, **context))

    def split(rows):
        upcoming = [m for m in rows if m["date"] >= today]
        return {
            "meetings": upcoming,
            "past": [m for m in rows if m["date"] < today][::-1],
        }

    write("", "home", "", **split(meetings))
    write("about", "about", "../")
    for town in settings["towns"]:
        local = [m for m in meetings if m["town"] == town]
        write(slug(town), "town", "../", town=town, **split(local))
    if published is not None:
        published.clear()
    for m in meetings:
        write(m["path"], "meeting", "../../", m=m)
        if published is not None and m["id"]:
            published[m["id"]] = m["path"] + "index.html"
    (output / "favicon.svg").write_text(env.get_template("favicon.svg").render())
    return len(meetings)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("site-council"))
    count = build(output=parser.parse_args().out, venues=notice_venues(Path("data")))
    print(f"Built {count} council meeting pages. Not published.")
