"""Render council pages from the reviewed pipeline state. Offline and unpublished.

Only previews that passed independent review are shown. Every other meeting
links to the agenda the town posted.
"""

import argparse
import json
import re
from collections import Counter
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from sca import (
    accuracy,
    beaches,
    budget_guides,
    budgets,
    closures,
    developments,
    events,
    notices,
    overview,
    panel,
    recaps,
    topics,
    video_context,
    voting,
)
from sca.build.site import COLORS, PORTAL, filing_id, listing, place, web_url
from sca.discovery import BOARD
from sca.editorial import BOARD_IDENTIFIER, sensitive_item
from sca.participation import instructions

EASTERN = ZoneInfo("America/New_York")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def long_date(value):
    day = date.fromisoformat(value[:10])
    return f"{day:%A, %B} {day.day}, {day.year}"


def short_date(value):
    day = date.fromisoformat(value[:10])
    month = f"{day:%b}." if len(f"{day:%B}") > 5 else f"{day:%B}"
    return f"{month} {day.day}, {day.year}"


def public_preview(doc, root, *, now, start):
    """Build a public view without exposing private titles or evidence to templates."""
    preview = doc.get("preview")
    versions = doc.get("versions")
    if (
        doc.get("status") != "reviewed"
        or not preview
        or not versions
        or not doc.get("sha256")
        or preview.get("source_version") != doc["sha256"]
        or versions[-1].get("sha256") != doc["sha256"]
        or not preview.get("overview")
    ):
        return None
    try:
        written = short_date(preview["generated_on"])
        retrieved = short_date(versions[-1]["seen"])
        source = root / "text" / f"{doc['sha256']}.json"
        titles = json.loads(source.read_text())["items"]
    except (OSError, ValueError, KeyError, TypeError):
        return None

    items = preview.get("items", [])
    if not isinstance(titles, list) or not titles or len(titles) != len(items):
        return None
    # Recheck stored copy against current exclusions, including older reviews.
    evidence = preview.get("evidence", [])
    if len(evidence) != len(preview["overview"]):
        return None
    for title in titles:
        if sensitive_item(doc["body"], title) and any(
            quote in title or title in quote for quote in evidence
        ):
            return None

    def unsafe(line):
        return sensitive_item(doc["body"], line) or (
            not doc["body"].endswith(" Town Council") and BOARD_IDENTIFIER.search(line)
        )

    terms = preview.get("terms", {})
    if any(
        unsafe(line)
        for line in [
            *preview["overview"],
            *evidence,
            *terms,
            *terms.values(),
        ]
    ):
        return None
    summaries = []
    participation = []
    omitted = 0
    for title, item in zip(titles, items, strict=True):
        if (
            item.get("kind") == "summary"
            and not sensitive_item(doc["body"], title)
            and item.get("line")
            and not unsafe(item["line"])
            and item["line"] != title
        ):
            summaries.append(item["line"])
            # Match by source position before omissions can shift the item numbers.
            if start is not None:
                info = instructions(title, doc["date"])
                if info and not now < datetime.fromisoformat(info["expires"]) <= start:
                    info = None
                participation.append(info)
        elif not title.rstrip().endswith(" None"):
            omitted += 1
    return {
        "overview": preview["overview"],
        "terms": terms,
        "summaries": summaries,
        "participation": participation,
        "unsummarized": omitted,
        "label": (
            f"AI preview · written {written} from the agenda retrieved {retrieved}"
            f" (version {doc['sha256'][:8]}) · may contain errors"
            " · not a record of what happened"
        ),
    }


def meeting(doc, root, previews, now, expanded):
    clock = (doc.get("state") or {}).get("time") or doc.get("time")
    when = long_date(doc["date"])
    if clock:
        hour, minute = map(int, clock.split(":"))
        when += f" · {hour % 12 or 12}:{minute:02} {'AM' if hour < 12 else 'PM'}"
    start = None
    if expanded:
        start = datetime.combine(
            date.fromisoformat(doc["date"]),
            time(hour, minute) if clock else time.min,
            EASTERN,
        )
    town = slug(doc["town"])
    path = f"{town}/{doc['date']}-{(clock or 'agenda').replace(':', '')}"
    # Council addresses stay as they were. Another board adds its own name,
    # since two boards in one town can meet at the same time.
    board = doc["body"].removeprefix(doc["town"] + " ")
    if board != BOARD:
        path += "-" + slug(board)
    return {
        "town": doc["town"],
        "town_slug": town,
        "body": doc["body"],
        "date": doc["date"],
        "day": long_date(doc["date"]),
        "month": f"{date.fromisoformat(doc['date'][:10]):%b}",
        "dom": date.fromisoformat(doc["date"][:10]).day,
        "when": when,
        "path": path + "/",
        "url": web_url(doc["url"]),
        "state_url": web_url(doc["state"]["source"]) if doc.get("state") else None,
        "revised": doc.get("revised", False),
        "preview": public_preview(doc, root, now=now, start=start)
        if previews
        else None,
        "recap": None,
        "clock": clock or "",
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
    collected=None,
    previews=True,
    now=None,
):
    now = now or datetime.now(EASTERN)
    today = (today or now.astimezone(EASTERN).date()).isoformat()
    settings = settings or yaml.safe_load(Path("config/pilot.yaml").read_text())
    documents = json.loads((root / "state.json").read_text())["documents"]
    path = root / "reviews.json"
    reviews = json.loads(path.read_text()) if path.exists() else []
    path = root / "corrections.json"
    corrections = json.loads(path.read_text()) if path.exists() else []
    path = root / "notices.json"
    checks = json.loads(path.read_text()) if previews and path.exists() else {}
    recap_enabled = bool(previews and settings.get("content", {}).get("recap"))
    path = root / "recaps.json"
    recap_records = (
        json.loads(path.read_text()) if recap_enabled and path.exists() else {}
    )
    path = root / "recap-gate.json"
    gate_state = json.loads(path.read_text()) if recap_enabled and path.exists() else {}
    video_context_enabled = bool(
        recap_enabled and settings.get("content", {}).get("video_context")
    )
    path = root / "video-context.json"
    video_records = (
        json.loads(path.read_text()) if video_context_enabled and path.exists() else {}
    )
    urls = Counter(doc["url"] for doc in documents.values())
    events_enabled = previews and accuracy.enabled(settings, "events", root)
    path = root / "events.json"
    event_state = json.loads(path.read_text()) if previews and path.exists() else {}
    event_items, event_sources = events.active_events(event_state, now)
    meetings = sorted(
        (
            meeting(
                doc,
                root,
                previews
                and settings["towns"].get(doc["town"], {}).get("enabled")
                and panel.matches(doc, reviews),
                now,
                settings["towns"].get(doc["town"], {}).get("coverage"),
            )
            for doc in documents.values()
        ),
        key=lambda m: (m["date"], m["clock"], m["path"]),
    )
    # A town can have several meetings on one day. Never infer a match from
    # the town, date, clock or page slug alone.
    paths = Counter(m["path"] for m in meetings)
    for m in meetings:
        m["id"] = filing_id(m["state_url"])
        m["corrections"] = [
            c
            for c in corrections
            if (
                c["meeting_id"] == m["id"]
                if c.get("meeting_id")
                else c["url"] == m["url"]
            )
        ]
    filings = Counter(m["id"] for m in meetings)
    for m in meetings:
        key = m["id"]
        if not key or filings[key] > 1 or paths[m["path"]] > 1:
            m["id"] = None
            continue
        if venue := place((venues or {}).get(key)):
            m["when"] += f" · {venue}"
    if recap_enabled and recap_records:
        for m in meetings:
            if not settings["towns"].get(m["town"], {}).get("enabled"):
                continue
            filing = filing_id(m["state_url"])
            record = recap_records.get(filing) if filing else None
            if record is None:
                record = recap_records.get(m["url"])
            if record is None:
                continue
            if paths[m["path"]] > 1 or urls[m["url"]] > 1 or (filing and not m["id"]):
                record = {}  # Ambiguous filing, page or agenda. Never retry by clock.
            doc = {**m, "time": m["clock"], "state": {"source": m["state_url"]}}
            m["recap"] = recaps.public_recap(
                doc, record, gate_state, meeting_id=m["id"]
            )
        # A later disagreement or changed layout invalidates earlier results too.
        for m in meetings:
            if m["recap"] and m["body"] not in gate_state:
                m["recap"] = recaps.index_only(m["town"])
        for m in meetings:
            record = recap_records.get(m["id"]) if m["id"] else None
            if m["recap"] and m["recap"]["status"] != "verified" and record:
                doc = {**m, "time": m["clock"], "state": {"source": m["state_url"]}}
                m["recap"]["early"] = overview.public(doc, record, m["id"])
            elif (
                video_context_enabled
                and m["recap"]
                and m["recap"]["status"] == "verified"
                and record
                and m["id"] in video_records
            ):
                doc = {**m, "time": m["clock"], "state": {"source": m["state_url"]}}
                vctx = video_context.public_context(
                    doc, record, video_records.get(m["id"]), meeting_id=m["id"]
                )
                if vctx:
                    if vctx["url"]:
                        m["recap"]["video"] = {"url": vctx["url"]}
                    by_passage = vctx["notes_by_passage"]
                    for item in m["recap"]["items"]:
                        if note := by_passage.get(item.get("passage")):
                            item["video_note"] = note
                    for group in m["recap"]["groups"]:
                        for item in group["items"]:
                            if note := by_passage.get(item.get("passage")):
                                item["video_note"] = note
    env = Environment(
        loader=FileSystemLoader("templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["listing"] = listing
    env.filters["slug"] = slug
    env.filters["long_day"] = budget_guides.long_day
    active_towns = [
        town
        for town, cfg in settings["towns"].items()
        if cfg.get("enabled") or any(m["town"] == town for m in meetings)
    ]
    meeting_paths = {m["url"]: m["path"] for m in meetings if m.get("url")}
    topics_requested = bool(previews and settings.get("content", {}).get("topics"))
    topic_data = (
        topics.collect(documents, reviews, settings, meeting_paths)
        if topics_requested
        else None
    )
    topics_enabled = bool(topic_data and topic_data["ready"])
    developments_enabled = bool(
        previews and settings.get("content", {}).get("developments")
    )
    dev_data = None
    if developments_enabled:
        path = root / "developments.json"
        raw_devs = (
            json.loads(path.read_text())
            if path.exists()
            else developments.from_documents(documents, root, settings, meeting_paths)
        )
        dev_data = developments.collect(
            raw_devs, settings, today=date.fromisoformat(today)
        )
    budgets_enabled = bool(previews and settings.get("content", {}).get("budgets"))
    budget_data = None
    guides = []
    if budgets_enabled:
        path = root / "budgets.json"
        raw_budgets = json.loads(path.read_text()) if path.exists() else []
        budget_data = budgets.collect(raw_budgets, settings)
        path = root / "budget-guides.json"
        raw_guides = json.loads(path.read_text()) if path.exists() else []
        guides = budget_guides.public(raw_guides, settings, date.fromisoformat(today))
    voting_enabled = bool(previews and settings.get("content", {}).get("voting"))
    voting_data = None
    if voting_enabled:
        roster_path = root / "rosters.json"
        rosters = json.loads(roster_path.read_text()) if roster_path.exists() else []
        voting_data = voting.collect(
            recap_records, rosters, settings, gate_state=gate_state
        )
    beach_passes_enabled = bool(
        previews and settings.get("content", {}).get("beach_passes")
    )
    beach_data = None
    if beach_passes_enabled:
        path = root / "beach-passes.json"
        raw_passes = json.loads(path.read_text()) if path.exists() else []
        beach_data = beaches.collect(
            raw_passes, settings, today=date.fromisoformat(today)
        )
    closures_enabled = bool(previews and settings.get("content", {}).get("closures"))
    closure_data = None
    if closures_enabled:
        path = root / "closures.json"
        raw_closures = json.loads(path.read_text()) if path.exists() else []
        closure_data = closures.evaluate(raw_closures, now=now)
    env.globals.update(
        town_links=[(town, slug(town)) for town in sorted(active_towns)],
        all_town_names=list(COLORS),
        portal=PORTAL,
        digest=digest,  # link back to the weekly digest when published beside it
        expanded=any(
            t.get("enabled") and t.get("coverage") for t in settings["towns"].values()
        ),
        events_enabled=events_enabled,
        topics_enabled=topics_enabled,
        developments_enabled=developments_enabled,
        budgets_enabled=budgets_enabled,
        voting_enabled=voting_enabled,
        beach_passes_enabled=beach_passes_enabled,
        closures_enabled=closures_enabled,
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
    if events_enabled:
        write(
            "events",
            "events",
            "../",
            events=event_items,
            event_sources=event_sources,
            event_towns=sorted({e["town"] for e in event_items}),
            event_categories=[
                (slug_name, events.CATEGORY_LABELS[slug_name])
                for slug_name in events.CATEGORIES
            ],
        )
    if topics_enabled:
        write("topics", "topics", "../", topic_data=topic_data)
        for topic in topic_data["topics"]:
            write(
                f"topics/{topic['slug']}",
                "topic",
                "../../",
                topic=topic,
                topic_data=topic_data,
            )
    if developments_enabled:
        write("developments", "developments", "../", dev_data=dev_data)
    if budgets_enabled:
        write(
            "budgets",
            "budgets",
            "../",
            budget_data=budget_data,
            guides={(g["town"], g["fiscal_year"]): g["slug"] for g in guides},
        )
        for guide in guides:
            write(f"budgets/{guide['slug']}", "budget_guide", "../../", guide=guide)
    if voting_enabled:
        write("voting", "voting", "../", voting_data=voting_data)
    if beach_passes_enabled:
        write("beaches", "beaches", "../", beach_data=beach_data)
    if closures_enabled:
        write("closures", "closures", "../", closure_data=closure_data)
    town_notices = {}
    for town in active_towns:
        local = [m for m in meetings if m["town"] == town]
        boards = settings["towns"][town].get("coverage", [])
        town_notices[town] = (
            notices.for_town(checks, town, now)
            if boards and settings["towns"][town].get("enabled")
            else []
        )
        write(
            slug(town),
            "town",
            "../",
            town=town,
            boards=boards,
            notices=town_notices[town],
            guide=next((g for g in guides if g["town"] == town), None),
            **split(local),
        )
    if collected is not None:
        # The Sunday edition reuses what these pages show. Events are included
        # even while their page is off, so private rehearsals can cover them.
        collected.update(meetings=meetings, notices=town_notices, events=event_items)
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
