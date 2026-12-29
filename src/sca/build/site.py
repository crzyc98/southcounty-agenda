"""Render saved weekly digests without contacting any meeting source."""

import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from sca.build.public import ANNUAL, CONFLICT, event_graph, public_record
from sca.summaries import fingerprint, meeting_id
from sca.upcoming import coming_up

DEFAULT_BASE = "https://southcountyagenda.org/"
LATER = re.compile(r"schedul|advertis|later hearing", re.IGNORECASE)
EASTERN = ZoneInfo("America/New_York")
PORTAL = "https://opengov.sos.ri.gov/openmeetings"
SUBCOMMITTEE = re.compile(
    r"^(.+?) - (.+?) (?:Advisory )?Sub-?Committee$", re.IGNORECASE
)
# A label needs the summary's flag and matching wording in the agenda and preview.
LABELS = [
    ("budget", "Budget", re.compile(r"budget", re.IGNORECASE)),
    ("money", "Proposed spending", re.compile(r"\$\s?\d")),
    (
        "vote",
        "Possible vote",
        re.compile(r"\bvot(?:e|ing)\b|\baction\b", re.IGNORECASE),
    ),
]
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


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def short_name(body):
    """Trim a long subcommittee name. The filing name stays in the row's title."""
    match = SUBCOMMITTEE.match(body)
    return f"{match[1]} {match[2].lower()} subcommittee" if match else body


def street(location):
    match = re.search(r"\d+\s+\w+", location or "")
    return match and match[0].lower()


def join_sessions(meetings, texts):
    """One row for a joint session. Both filings keep their IDs and links.

    Two boards are grouped only when they meet at the same time and street
    address and each agenda names the other board and calls the session joint.
    """
    for key, first in list(meetings.items()):
        for other, second in list(meetings.items()):
            if key not in meetings or other == key or other not in meetings:
                continue
            same = all(first[k] == second[k] for k in ("town", "day", "time"))
            place_ = street(first["location"])
            agendas = (texts[key].lower(), texts[other].lower())
            if (
                not same
                or first["full"] == second["full"]
                or second["cancelled"]
                or not first["bullets"]
                or not place_
                or place_ != street(second["location"])
                or "joint" not in agendas[0]
                or "joint" not in agendas[1]
                or second["body"].lower() not in agendas[0]
                or first["body"].lower() not in agendas[1]
            ):
                continue
            first["also"].append(
                {
                    k: second[k]
                    for k in (
                        "id",
                        "body",
                        "url",
                        "link",
                        "source",
                        "verified_at",
                        "checked",
                    )
                }
            )
            first["body"] = f"{first['body']} and {second['body']}"
            first["full"] = f"{first['full']} and {second['full']}"
            first["hot"] = first["hot"] or second["hot"]
            del meetings[other]
    return meetings


def escape_ics(text):
    return re.sub(r"([\\;,])", r"\\\1", text).replace("\n", "\\n")


def calendar(events, base, name, single=False):
    """An iCalendar file. Meetings without a filed start time are left out."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//South County Agenda//Unofficial meeting list//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape_ics(name)}",
    ]
    for m in events:
        if m["start"].time().isoformat() == "00:00:00":
            continue
        note = (
            "Unofficial listing from South County Agenda. Times and agendas can"
            " change. Notices give no end time, so the one-hour length is a"
            f" placeholder. Check the meeting notice: {m['source']}"
        )
        if single:
            note += " This saved copy will not update."
        title = m["full"] if m["names_town"] else f"{m['town']} {m['full']}"
        if m["cancelled"]:
            title = "Canceled: " + title
            note = f"The state notice marks this meeting canceled. {m['source']}"
        elif m["caution"]:
            title = "Date unconfirmed: " + title
            note = f"{m['caution']} {m['source']}"
            if single:
                note += " This saved copy will not update."
        lines += [
            "BEGIN:VEVENT",
            f"UID:meeting-{m['id']}@southcounty-agenda",
            f"DTSTAMP:{m['stamp']:%Y%m%dT%H%M%SZ}",
            f"DTSTART:{m['start'].astimezone(UTC):%Y%m%dT%H%M%SZ}",
            f"DTEND:{m['start'].astimezone(UTC) + timedelta(hours=1):%Y%m%dT%H%M%SZ}",
            f"SUMMARY:{escape_ics(title)}",
            *(["STATUS:CANCELLED"] if m["cancelled"] else []),
            *(["STATUS:TENTATIVE"] if m["caution"] else []),
            *([f"LOCATION:{escape_ics(m['location'])}"] if m["location"] else []),
            f"DESCRIPTION:{escape_ics(note)}",
            f"URL:{m['source']}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    folded = []
    for line in lines:  # lines longer than 75 octets are folded
        raw = line.encode()
        while len(raw) > 75:
            cut = 75
            while raw[cut] & 0xC0 == 0x80:
                cut -= 1
            folded.append(raw[:cut].decode())
            raw = b" " + raw[cut:]
        folded.append(raw.decode())
    return "\r\n".join(folded) + "\r\n"


def listing(names):
    """A, B and C."""
    names = list(names)
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def filing_id(source):
    query = urlsplit(source or "").query
    ids = parse_qs(query, keep_blank_values=True).get("MeetingID", [])
    return ids[0] if len(ids) == 1 and ids[0].isdecimal() else None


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
    report = path.parent / "agendas.json"
    filings = json.loads(report.read_text()) if report.exists() else []
    conflicts = {
        (item["source"], item["date"], error.get("url"))
        for item in filings
        if not item.get("platform")
        for error in item["errors"]
        if error["error"].startswith("First date in document")
    }
    saved = digest["meetings"]
    by_id = {meeting_id(row["source"]): row for row in rows}
    if len(by_id) != len(rows) or set(saved) != set(by_id):
        raise ValueError(f"Rebuild summaries for {week} before rendering")
    meetings = {}
    texts = {}
    stamp = datetime.combine(start, datetime.min.time(), UTC)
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
        ready = entry["status"] == "ready" and not row.get("cancelled")
        if ready and entry["fingerprint"] != fingerprint(row):
            raise ValueError(f"Stale summary for {key}")
        when = datetime.fromisoformat(row["date"] + "T" + row["time"])
        offset = (when.date() - start).days
        if not 0 <= offset < 7 or not key.isdecimal():
            raise ValueError(f"Invalid meeting {key} in {week}")
        town = row["town"]
        full = row["body"].removeprefix(town + " ")
        body = short_name(full)
        agenda = row.get("agenda_text") or ""
        texts[key] = agenda
        bullets = entry["bullets"] if ready else []
        notice = row.get("cancelled") or not row["agenda_url"]
        # The badge needs a bullet about a hearing at this meeting, not a later one.
        about = next(
            (b for b in bullets if "hearing" in b.lower() and not LATER.search(b)),
            None,
        )
        hearing = ready and "hearing" in entry["flags"] and about is not None
        # A hearing badge sits above the bullet about the hearing.
        lead = about or (bullets[0] if bullets else None)
        conflict = (
            not notice
            and entry["status"] == "unavailable"
            and (row["source"], row["date"], row["agenda_url"]) in conflicts
        )
        annual = bool(row.get("annual_calendar"))
        # Call the document a schedule only on the state's mark, and only when
        # no agenda for this date could be read from it.
        schedule = annual and not notice and entry["status"] == "unavailable"
        if notice:
            doc = "meeting notice"
        elif schedule:
            doc = "posted schedule"
        else:
            doc = "posted document" if conflict else "agenda"
        meetings[key] = {
            "id": key,
            "town": town,
            "body": body,
            "full": full,
            "week": week,
            "start": when.replace(tzinfo=EASTERN),
            "stamp": stamp,
            "source": web_url(row["source"]),
            "verified_at": row.get("verified_at"),
            "checked": datetime.fromisoformat(row["verified_at"])
            .astimezone(EASTERN)
            .strftime("%b %-d, %Y at %-I:%M %p %Z")
            if row.get("verified_at")
            else None,
            "also": [],
            "labels": [
                name
                for flag, name, proof in LABELS
                # The agenda and the preview a reader sees must both support it.
                if ready
                and flag in entry["flags"]
                and proof.search(agenda)
                and proof.search(" ".join(bullets))
            ],
            "location": place(row["location"]),
            "url": web_url(notice and row["source"] or row["agenda_url"]),
            "doc": doc,
            "link": "View " + doc,
            "day": offset,
            "time": when.strftime("%-I:%M %p"),
            "when": when.strftime("%a, %b %-d · %-I:%M %p"),
            "date_conflict": conflict,
            "annual_calendar": annual,
            "caution": ANNUAL if schedule else CONFLICT if conflict else None,
            "pending": entry["status"] == "review",
            "cancelled": bool(row.get("cancelled")),
            "bullets": bullets,
            "lead": lead,
            "rest": [b for b in bullets if b is not lead],
            "ai_label": None,
            "names_town": town in body,
            "hot": ready and key in digest["worth_watching"],
            "date": when.strftime("%a, %b %-d, %Y"),
            "hearing": hearing,
        }
    join_sessions(meetings, texts)
    merged = {o["id"]: key for key, m in meetings.items() for o in m["also"]}
    picks = dict.fromkeys(merged.get(k, k) for k in digest["worth_watching"])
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
            "label": f"{day:%A, %B %-d, %Y}",
        }
        for i in range(7)
        if i < 5 or any(m["day"] == i for m in meetings.values())
        for day in [start + timedelta(days=i)]
    ]
    return {
        "week": week,
        "label": label,
        "listed_from": f"{datetime.fromisoformat(digest['listed_from']):%A, %B %-d at %-I:%M %p} Eastern"
        if digest.get("listed_from")
        else None,
        "schedules": sum(bool(item.get("schedule")) for item in filings),
        "days": days,
        "meetings": list(meetings.values()),
        "counts": {t: sum(m["town"] == t for m in meetings.values()) for t in COLORS},
        "quiet": [
            t for t in COLORS if not any(m["town"] == t for m in meetings.values())
        ],
        "watch": [meetings[k] for k in picks if k in meetings and meetings[k]["hot"]],
    }


# Councils with reviewed archive highlights: Narragansett, North and South Kingstown.
HIGHLIGHT_BODIES = ("2104", "2296", "3354")


def archive_recaps(history, pages, meetings):
    """Project only verified, public council copy from this build."""
    eligible = {
        (fid, day, history["bodies"][entity][0])
        for day, _, entity, fid, status, *_ in history["rows"]
        if fid in pages and status not in ("Canceled", "Annual calendar")
    }
    result = {}
    for day, _, entity, fid, status, _, minutes in history["rows"]:
        items = history.get("highlights", {}).get(fid)
        if items and entity in HIGHLIGHT_BODIES and status == "Listing" and minutes:
            result[fid] = {
                "label": "Selected decisions · AI highlights independently checked against posted minutes · May contain errors",
                "lines": [
                    f"{item['action']} · {item['summary']} (PDF p. {item['page']})"
                    for item in items
                ],
                "url": "https://opengov.sos.ri.gov/Common/DownloadMeetingFiles?FilePath="
                + quote(minutes.replace("/", chr(92)), safe=""),
            }
    for meeting in meetings:
        fid = meeting.get("id")
        recap = meeting.get("recap") or {}
        if (fid, meeting["date"], meeting["body"]) not in eligible:
            continue
        if recap.get("status") != "verified":
            early = recap.get("early")
            if early and early.get("items"):
                result[fid] = {
                    "early": True,
                    "label": "Early AI recap from the town’s overview · Official minutes pending · May contain errors",
                    "lines": [item["summary"] for item in early["items"]],
                    "url": early["url"],
                }
            continue
        lines = [
            item["action_label"] + " · " + item["summary"]
            for item in recap["items"]
            if item.get("summary")
        ]
        if lines:
            result[fid] = {
                "label": recap["label"],
                "lines": lines,
                "url": recap["minutes_url"],
            }
    return result


def build_site(
    data=Path("data"),
    output=Path("site"),
    base=DEFAULT_BASE,
    councils=False,
    *,
    published=None,
    council_previews=None,
    council_meetings=(),
    email_signup=None,
    now=None,
):
    base = web_url(base).rstrip("/") + "/"
    weeks = [
        load_week(p)
        for p in sorted(data.glob("????-??-??/summaries.json"), reverse=True)
    ]
    if not weeks:
        raise ValueError("No saved weekly digests")
    latest = weeks[0]
    now = now or datetime.now(EASTERN)
    today = now.date()
    latest_start = date.fromisoformat(latest["week"])
    latest_end = latest_start + timedelta(days=6)
    if latest_start > today:
        week_label, week_phrase = "Next week", "next week"
    elif today > latest_end:
        week_label, week_phrase = "Latest week", "that week"
    else:
        week_label, week_phrase = "This week", "this week"
    env = Environment(
        loader=FileSystemLoader("templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["listing"] = listing
    env.filters["slug"] = slug
    history_file = data / "history.json"
    pages = published if councils and published else {}
    reviewed = council_previews if councils and council_previews else {}
    council_towns = set()
    if councils:
        for m in council_meetings:
            if m.get("town"):
                council_towns.add(m["town"])
        slug_to_town = {slug(t): t for t in COLORS}
        for rel in pages.values():
            head = rel.split("/", 1)[0]
            if head in slug_to_town:
                council_towns.add(slug_to_town[head])
    history = None
    summaries = {}
    highlights = {}
    if history_file.is_file():
        history = json.loads(history_file.read_text())
        summaries = archive_recaps(history, pages, council_meetings)
        highlights = history.pop("highlights", {})
    env.globals.update(
        has_history=history is not None,
        recap_count=len(summaries),
        filing_count=len(history["rows"]) if history else 0,
        council_towns=sorted(council_towns),
        event_graph=event_graph,
        base=base,
        webcal=re.sub(r"^https?:", "webcal:", base),
        portal=PORTAL,
        town_names=list(COLORS),
        weeks=weeks,
        week_label=week_label,
        week_phrase=week_phrase,
        councils=councils,
        email_signup=web_url(email_signup) if email_signup else None,
    )
    everything = [m for issue in weeks for m in issue["meetings"]]
    # Only this build's council pages qualify. A joint row can carry the
    # council filing under the other board's primary ID.
    for m in everything:
        matched = [
            filing["id"]
            for filing in (m, *m["also"])
            if not m["cancelled"]
            and filing["id"] in pages
            and filing_id(filing["source"]) == filing["id"]
        ]
        m["council_pages"] = [pages[key] for key in matched]
        if not m["bullets"] and not m["cancelled"] and not m["caution"]:
            fallback = next(
                (reviewed[key] for key in matched if reviewed.get(key)), None
            )
            if fallback and fallback.get("overview"):
                m["bullets"] = list(fallback["overview"])
                m["lead"] = m["bullets"][0]
                m["rest"] = m["bullets"][1:]
                m["ai_label"] = fallback.get("label")
                m["pending"] = False
        m["public"] = public_record(m, base)
        m["ics"] = m["start"].time().isoformat() != "00:00:00"

    paths = {"council/" + path.removesuffix("index.html") for path in pages.values()}

    def write(target, text):
        if target.endswith("/index.html"):
            paths.add(target.removesuffix("index.html"))
        file = output / target
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, newline="" if target.endswith(".ics") else None)

    # Weeks are newest first. A rescheduled filing keeps its ID and URL.
    rendered = set()
    detail = env.get_template("meeting.html")
    for m in everything:
        for filing in (m, *m["also"]):
            key = filing["id"]
            if key in rendered:
                continue
            rendered.add(key)
            target = f"meetings/{key}/"
            write(target + "index.html", detail.render(m=m, root="../../"))
            if key != m["id"]:
                paths.discard(
                    target
                )  # Joint aliases point to the primary canonical page.

    page = env.get_template("index.html")
    for idx, issue in enumerate(weeks):
        prev_week = weeks[idx + 1] if idx + 1 < len(weeks) else None
        next_week = weeks[idx - 1] if idx > 0 else None
        export = (
            json.dumps(
                {
                    "week": issue["week"],
                    "meetings": [m["public"] for m in issue["meetings"]],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
        write(f"archive/{issue['week']}/meetings.json", export)
        if issue is weeks[0]:
            write("meetings.json", export)
        write(
            f"archive/{issue['week']}/index.html",
            page.render(
                **issue,
                root="../../",
                archive=True,
                prev_week=prev_week,
                next_week=next_week,
            ),
        )
    write(
        "archive/index.html",
        env.get_template("archive.html").render(root="../"),
    )
    write(
        "index.html",
        page.render(
            **weeks[0],
            root="",
            archive=False,
            prev_week=weeks[1] if len(weeks) > 1 else None,
            next_week=None,
        ),
    )
    for name in ["feed.xml", "favicon.svg"]:
        write(name, env.get_template(name).render())
    # Calendar files: one per meeting, one to subscribe to per town and one for all.
    for m in everything:
        if m["ics"]:
            write(f"cal/{m['id']}.ics", calendar([m], base, "Meeting", single=True))
    write("calendar.ics", calendar(everything, base, "South County public meetings"))
    upcoming, checked = coming_up(data / latest["week"], latest["meetings"], now)
    write(
        "coming-up/index.html",
        env.get_template("upcoming.html").render(
            root="../",
            items=upcoming,
            checked=checked,
            now=now,
            end=now + timedelta(days=29),
        ),
    )
    write(
        "towns/index.html", env.get_template("towns.html").render(**latest, root="../")
    )
    for town in COLORS:
        mine = [m for m in everything if m["town"] == town]
        folder = f"towns/{slug(town)}/"
        write(
            folder + "index.html",
            env.get_template("town.html").render(
                **{
                    **latest,
                    "meetings": [m for m in mine if m["week"] == latest["week"]],
                },
                town=town,
                root="../../",
                past=[
                    {
                        **issue,
                        "meetings": [m for m in issue["meetings"] if m["town"] == town],
                    }
                    for issue in weeks[1:]
                    if any(m["town"] == town for m in issue["meetings"])
                ],
            ),
        )
        write(
            folder + "feed.xml",
            env.get_template("town-feed.xml").render(town=town, items=mine[:60]),
        )
        write(folder + "calendar.ics", calendar(mine, base, f"{town} public meetings"))
    if history is not None:
        for day, clock, entity, fid, *_ in history["rows"]:
            if (
                fid in highlights
                and fid in summaries
                and fid.isascii()
                and fid.isdigit()
                and fid not in pages
            ):
                summaries[fid]["detail"] = f"{fid}/index.html"
                body_towns = history["bodies"][entity][1]
                write(
                    f"history/{fid}/index.html",
                    env.get_template("history_meeting.html").render(
                        root="../../",
                        body=history["bodies"][entity][0],
                        town=body_towns[0] if len(body_towns) == 1 else None,
                        day=day,
                        clock=clock,
                        items=highlights[fid],
                        recap=summaries[fid],
                    ),
                )
        write(
            "history/index.html",
            env.get_template("history.html").render(
                root="../",
                history=history,
                coverage=pages,
                recaps=summaries,
            ),
        )
    # Search reads one static file. It holds only text already on the pages.
    write("search/index.html", env.get_template("search.html").render(root="../"))
    write(
        "search.json",
        json.dumps(
            [
                {
                    "url": f"archive/{m['week']}/index.html#meeting-{m['id']}",
                    "title": m["full"]
                    if m["names_town"]
                    else f"{m['town']} {m['full']}",
                    "when": f"{m['date']} · {m['time']}",
                    # The warning is shown but is not searchable text.
                    "text": m["caution"] or " ".join(m["bullets"]),
                    "find": " ".join([m["town"], m["full"], *m["bullets"]]).lower(),
                }
                for m in everything
            ],
            ensure_ascii=False,
        ),
    )
    # The home page declares the latest archive as its canonical URL.
    write("404.html", env.get_template("404.html").render(root=base))
    write("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {base}sitemap.xml\n")
    write("sitemap.xml", env.get_template("sitemap.xml").render(paths=paths))
    write(
        "llms.txt",
        f"""# South County Agenda

> Unofficial weekly listings for nine towns in Washington County, Rhode Island.
> Times are Eastern. Check the linked state notice for changes and cancellations.
> AI previews may contain errors. A missing listing does not rule out a meeting.

## Meetings
- [Latest week]({base})
- [Coming up over 30 days]({base}coming-up/)
- [Past meetings archive]({base}archive/)
- [Browse by town]({base}towns/)
- [Current weekly JSON]({base}meetings.json)
- [Weekly RSS]({base}feed.xml)
- [Calendar]({base}calendar.ics)
- [Archive and town URLs]({base}sitemap.xml)
""",
    )
    return len(weeks)
