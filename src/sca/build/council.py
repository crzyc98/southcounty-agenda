"""Render council pages from the reviewed pipeline state. Offline and unpublished.

Only previews that passed independent review are shown. Every other meeting
lists its agenda items as the town wrote them.
"""

import argparse
import json
import re
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from sca.build.site import COLORS, web_url


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def long_date(value):
    day = date.fromisoformat(value[:10])
    return f"{day:%A, %B} {day.day}, {day.year}"


def meeting(doc, root):
    clock = (doc.get("state") or {}).get("time") or doc.get("time")
    when = long_date(doc["date"])
    if clock:
        hour, minute = map(int, clock.split(":"))
        when += f" · {hour % 12 or 12}:{minute:02} {'AM' if hour < 12 else 'PM'}"
    shown = doc.get("preview") if doc.get("status") == "reviewed" else None
    text = root / "text" / f"{doc.get('sha256')}.json"
    titles = json.loads(text.read_text())["items"] if text.exists() else []
    rows = [{"kind": "title_only", "title": " ".join(t.split())} for t in titles]
    if shown:
        rows = [
            {**row, "kind": item["kind"], "line": item["line"]}
            for row, item in zip(rows, shown["items"], strict=True)
        ]
    town = slug(doc["town"])
    return {
        "town": doc["town"],
        "town_slug": town,
        "body": doc["body"],
        "color": COLORS[doc["town"]],
        "date": doc["date"],
        "day": long_date(doc["date"]),
        "when": when,
        "path": f"{town}/{doc['date']}-{(clock or 'agenda').replace(':', '')}/",
        "url": web_url(doc["url"]),
        "state_url": web_url(doc["state"]["source"]) if doc.get("state") else None,
        "revised": doc.get("revised", False),
        "preview": shown,
        "rows": rows,
        "version": doc.get("sha256", "")[:12],
        "generated": long_date(shown["generated_on"]) if shown else None,
        "retrieved": long_date(doc["versions"][-1]["seen"])
        if doc.get("versions")
        else None,
        "subject": f"Correction: {doc['body']}, {doc['date']}",
    }


def build(
    root=Path("pilot"),
    output=Path("site-council"),
    today=None,
    settings=None,
    digest=False,
):
    today = (today or datetime.now(ZoneInfo("America/New_York")).date()).isoformat()
    settings = settings or yaml.safe_load(Path("config/pilot.yaml").read_text())
    documents = json.loads((root / "state.json").read_text())["documents"]
    path = root / "corrections.json"
    corrections = json.loads(path.read_text()) if path.exists() else []
    meetings = sorted(
        (meeting(doc, root) for doc in documents.values()),
        key=lambda m: (m["date"], m["path"]),
    )
    for m in meetings:
        m["corrections"] = [c for c in corrections if c["url"] == m["url"]]
    env = Environment(
        loader=FileSystemLoader("templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.globals.update(
        town_links=[(town, slug(town)) for town in settings["towns"]],
        corrections_email=settings.get("corrections_email"),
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
    for m in meetings:
        write(m["path"], "meeting", "../../", m=m)
    (output / "favicon.svg").write_text(env.get_template("favicon.svg").render())
    return len(meetings)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("site-council"))
    count = build(output=parser.parse_args().out)
    print(f"Built {count} council meeting pages. Not published.")
