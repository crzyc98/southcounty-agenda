"""Verified community events from library, recreation and land trust feeds (#33)."""

import re
from datetime import UTC, date, datetime, time, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from defusedxml import ElementTree

EASTERN = ZoneInfo("America/New_York")
MAX_AGE = timedelta(days=2)
HORIZON = timedelta(days=30)  # some feeds list events seven months ahead
CATEGORIES = ("library", "recreation", "land-trust")
CATEGORY_LABELS = {
    "library": "Library",
    "recreation": "Recreation",
    "land-trust": "Land trust",
}
CANCELED = re.compile(r"\bcancell?ed\b", re.IGNORECASE)
# Public meetings have their own listings, checked against the state notice.
MEETING = re.compile(
    r"\b(?:trustees|board|council|commission|committee)\b.*\bmeeting\b", re.IGNORECASE
)
HTML_TAGS = re.compile(r"<[^>]+>")
CAL_NS = {
    "nk": "https://www.northkingstownri.gov/Calendar.aspx",
    "narr": "https://www.narragansettri.gov/Calendar.aspx",
    "sk": "https://www.southkingstownri.gov/Calendar.aspx",
}

# Verified feeds audited against robots.txt. Keep organizer links on the feed's own host.
FEEDS = (
    {
        "id": "sk-library-peacedale",
        "town": "South Kingstown",
        "category": "library",
        "organizer": "South Kingstown Public Library",
        "url": "https://skpl.libcal.com/ical_subscribe.php?src=p&cid=18616",
        "organizer_url": "https://skpl.libcal.com/calendar?cid=18616",
        "format": "ics",
    },
    {
        "id": "nk-events",
        "town": "North Kingstown",
        "category": "recreation",
        "organizer": "Town of North Kingstown",
        "url": "https://www.northkingstownri.gov/RSSFeed.aspx?ModID=58&CID=Events-68",
        "organizer_url": "https://www.northkingstownri.gov/Calendar.aspx",
        "format": "civicplus_rss",
    },
    {
        "id": "nk-recreation",
        "town": "North Kingstown",
        "category": "recreation",
        "organizer": "North Kingstown Recreation",
        "url": "https://www.northkingstownri.gov/RSSFeed.aspx?ModID=58&CID=Recreation-31",
        "organizer_url": "https://www.northkingstownri.gov/Calendar.aspx",
        "format": "civicplus_rss",
    },
    {
        "id": "narr-recreation",
        "town": "Narragansett",
        "category": "recreation",
        "organizer": "Narragansett Parks & Recreation",
        "url": "https://www.narragansettri.gov/RSSFeed.aspx?ModID=58&CID=Parks-Recreation-33",
        "organizer_url": "https://www.narragansettri.gov/Calendar.aspx",
        "format": "civicplus_rss",
    },
    {
        "id": "sk-recreation",
        "town": "South Kingstown",
        "category": "recreation",
        "organizer": "South Kingstown Recreation Center",
        "url": "https://www.southkingstownri.gov/RSSFeed.aspx?ModID=58&CID=Recreation-Center-58",
        "organizer_url": "https://www.southkingstownri.gov/Calendar.aspx",
        "format": "civicplus_rss",
    },
    {
        "id": "ri-land-trust-council",
        "town": "Washington County",
        "category": "land-trust",
        "organizer": "Rhode Island Land Trust Council",
        "url": "https://rilandtrusts.org/events/?ical=1",
        "organizer_url": "https://rilandtrusts.org/events/",
        "format": "ics",
    },
)


def instant(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Event timestamp requires an offset")
    return stamp.astimezone(EASTERN)


def _clean_text(value):
    text = HTML_TAGS.sub(" ", value or "")
    return " ".join(text.split())


def _unescape_ics(value):
    return (
        value.replace("\\n", " ")
        .replace("\\N", " ")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
    )


def _parse_ics_time(params, value):
    raw = value.strip()
    if "VALUE=DATE" in params.upper() or re.fullmatch(r"\d{8}", raw):
        day = datetime.strptime(raw[:8], "%Y%m%d").date()
        return datetime.combine(day, time.min, EASTERN), True
    if raw.endswith("Z"):
        dt = datetime.strptime(raw, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        return dt.astimezone(EASTERN), False
    zone = EASTERN
    if match := re.search(r"TZID=([^;:]+)", params):
        try:
            zone = ZoneInfo(match.group(1).strip('"'))
        except Exception as exc:
            raise ValueError(f"Unknown timezone: {match.group(1)}") from exc
    dt = datetime.strptime(raw, "%Y%m%dT%H%M%S").replace(tzinfo=zone)
    return dt.astimezone(EASTERN), False


def parse_ics(text, feed):
    """Parse RFC 5545 VEVENT blocks into normalized event dictionaries."""
    unfolded = re.sub(r"\r?\n[ \t]", "", text)
    if "BEGIN:VCALENDAR" not in unfolded:
        raise ValueError("Expected an iCalendar feed")
    blocks = unfolded.split("BEGIN:VEVENT")[1:]
    items = []
    for block in blocks:
        body = block.split("END:VEVENT", 1)[0]
        props = {}
        for line in body.splitlines():
            if ":" not in line:
                continue
            head, val = line.split(":", 1)
            name, _, params = head.partition(";")
            props[name.strip().upper()] = (params, val.strip())
        if "SUMMARY" not in props or "DTSTART" not in props:
            continue
        title = _clean_text(_unescape_ics(props["SUMMARY"][1]))
        status = props.get("STATUS", ("", ""))[1].upper()
        if status in {"CANCELLED", "CANCELED"} or CANCELED.search(title):
            continue
        start, all_day = _parse_ics_time(*props["DTSTART"])
        if "DTEND" in props:
            end, end_all_day = _parse_ics_time(*props["DTEND"])
            if end_all_day and end == start:
                end = datetime.combine(start.date(), time(23, 59), EASTERN)
        elif all_day:
            end = datetime.combine(start.date(), time(23, 59), EASTERN)
        else:
            end = start
        if end < start:
            continue
        location = _clean_text(_unescape_ics(props.get("LOCATION", ("", ""))[1]))
        url = props.get("URL", ("", ""))[1].strip() or feed["organizer_url"]
        uid = (
            props.get("UID", ("", ""))[1].strip()
            or f"{feed['id']}:{start.isoformat()}:{title}"
        )
        items.append(
            {
                "id": uid,
                "title": title,
                "town": feed["town"],
                "category": feed["category"],
                "organizer": feed["organizer"],
                "starts": start.isoformat(),
                "ends": end.isoformat(),
                "all_day": all_day,
                "location": location or None,
                "url": url,
            }
        )
    return items


def _parse_date_word(text):
    clean = _clean_text(text)
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(clean, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date: {text!r}")


def _parse_clock(text):
    clean = _clean_text(text).upper()
    for fmt in ("%I:%M %p", "%I:%M%p", "%I %p"):
        try:
            return datetime.strptime(clean, fmt).time()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized time: {text!r}")


def _child_local(node, local_name):
    for child in node:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == local_name:
            return child.text or ""
    return ""


def _civicplus_location(node):
    """The location field runs address lines together. The description keeps them."""
    _, found, rest = (node.findtext("description") or "").partition("Location:")
    if found:
        block = rest.removeprefix("</strong>").split("<strong>", 1)[0]
        lines = [_clean_text(line) for line in re.split(r"<br\s*/?>", block)]
        if text := ", ".join(line for line in lines if line):
            return text
    return _clean_text(_child_local(node, "Location"))


def parse_civicplus_rss(text, feed):
    """Parse CivicPlus ModID=58 calendarEvent RSS items."""
    root = ElementTree.fromstring(text)
    channel = root.find("channel")
    if channel is None:
        raise ValueError("Missing RSS channel")
    items = []
    for node in channel.findall("item"):
        title = _clean_text(node.findtext("title"))
        if not title or CANCELED.search(title):
            continue
        raw_dates = _clean_text(_child_local(node, "EventDates"))
        if not raw_dates:
            continue
        if " - " in raw_dates:
            start_day_str, end_day_str = raw_dates.split(" - ", 1)
            start_day = _parse_date_word(start_day_str)
            end_day = _parse_date_word(end_day_str)
        else:
            start_day = end_day = _parse_date_word(raw_dates)

        raw_times = _clean_text(_child_local(node, "EventTimes"))
        all_day = False
        if not raw_times or raw_times.lower() == "all day":
            all_day = True
            start = datetime.combine(start_day, time.min, EASTERN)
            end = datetime.combine(end_day, time(23, 59), EASTERN)
        elif " - " in raw_times:
            t_start, t_end = raw_times.split(" - ", 1)
            start = datetime.combine(start_day, _parse_clock(t_start), EASTERN)
            end = datetime.combine(end_day, _parse_clock(t_end), EASTERN)
        else:
            start = datetime.combine(start_day, _parse_clock(raw_times), EASTERN)
            end = start
        if end < start:
            continue
        location = _civicplus_location(node)
        link = _clean_text(node.findtext("link")) or feed["organizer_url"]
        guid = _clean_text(node.findtext("guid")) or link
        items.append(
            {
                "id": guid,
                "title": title,
                "town": feed["town"],
                "category": feed["category"],
                "organizer": feed["organizer"],
                "starts": start.isoformat(),
                "ends": end.isoformat(),
                "all_day": all_day,
                "location": location or None,
                "url": link,
            }
        )
    return items


def validate(item, feed):
    """Validate organizer URL, category, timestamps and plain text fields."""
    if item.get("category") not in CATEGORIES:
        raise ValueError("Unsupported event category")
    url = item.get("url")
    if not isinstance(url, str) or any(c.isspace() or c == "\\" for c in url):
        raise ValueError("Invalid event URL")
    parsed = urlsplit(url)
    allowed_hosts = {
        urlsplit(feed["url"]).hostname.removeprefix("www."),
        urlsplit(feed["organizer_url"]).hostname.removeprefix("www."),
    }
    host = (parsed.hostname or "").removeprefix("www.")
    if parsed.scheme != "https" or host not in allowed_hosts:
        raise ValueError("Event link must stay on the verified organizer host")
    start, end = instant(item["starts"]), instant(item["ends"])
    if end < start:
        raise ValueError("Event ends before it starts")
    title = _clean_text(item.get("title"))
    if not title or CANCELED.search(title) or any(c in title for c in "<>"):
        raise ValueError("Missing, canceled or unsafe event title")
    organizer = _clean_text(item.get("organizer"))
    town = _clean_text(item.get("town"))
    if not organizer or not town:
        raise ValueError("Missing organizer or town")
    location = _clean_text(item.get("location")) if item.get("location") else None
    return {
        "id": str(item["id"]),
        "title": title,
        "town": town,
        "category": item["category"],
        "organizer": organizer,
        "starts": start.isoformat(),
        "ends": end.isoformat(),
        "all_day": bool(item.get("all_day")),
        "location": location,
        "url": url,
    }


def parse_feed(text, feed):
    if feed["format"] == "ics":
        rows = parse_ics(text, feed)
    elif feed["format"] == "civicplus_rss":
        rows = parse_civicplus_rss(text, feed)
    else:
        raise ValueError(f"Unknown feed format: {feed['format']}")
    return [validate(row, feed) for row in rows if not MEETING.search(row["title"])]


def refresh(feeds, previous, get, now=None):
    """Fetch each verified feed independently. Drop expired/canceled entries."""
    state = {}
    for feed in feeds:
        fid = feed["id"]
        try:
            text = get(feed["url"])
            rows = parse_feed(text, feed)
            checked = now or datetime.now(EASTERN).replace(microsecond=0)
            active = [
                row
                for row in rows
                if instant(row["ends"]) > checked
                and instant(row["starts"]) < checked + HORIZON
            ]
            state[fid] = {
                "checked": checked.isoformat(),
                "failed": False,
                "items": active,
            }
        except (
            httpx.HTTPError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            ElementTree.ParseError,
        ) as exc:
            print(f"Event check failed for {fid}: {type(exc).__name__}")
            state[fid] = {
                "checked": (previous or {}).get(fid, {}).get("checked"),
                "failed": True,
                "items": [],
            }
    return state


def format_when(start, end, all_day):
    day = f"{start:%a, %b} {start.day}, {start.year}"
    if all_day:
        return f"{day} · All day"
    start_clock = f"{start.hour % 12 or 12}:{start:%M %p}"
    if end == start:
        return f"{day} · {start_clock}"
    if end.date() == start.date():
        end_clock = f"{end.hour % 12 or 12}:{end:%M %p}"
        return f"{day} · {start_clock}–{end_clock}"
    return f"{day} · {start_clock}"


def active_events(state, now, *, feeds=FEEDS, max_age=MAX_AGE):
    """Return unexpired, non-canceled events from fresh, non-failed feeds."""
    current = now.astimezone(EASTERN)
    items = []
    sources = []
    for feed in feeds:
        entry = (state or {}).get(feed["id"], {})
        checked_raw = entry.get("checked")
        checked = None
        if checked_raw:
            try:
                checked = instant(checked_raw)
            except (ValueError, TypeError):
                checked = None
        stale = checked is None or current - checked > max_age
        failed = bool(entry.get("failed")) or stale
        sources.append(
            {
                "id": feed["id"],
                "organizer": feed["organizer"],
                "town": feed["town"],
                "category": feed["category"],
                "category_label": CATEGORY_LABELS[feed["category"]],
                "url": feed["organizer_url"],
                "checked": f"{checked:%b} {checked.day}, {checked.year}"
                if checked
                else None,
                "failed": failed,
            }
        )
        if failed:
            continue
        for raw in entry.get("items", []):
            try:
                row = validate(raw, feed)
            except (ValueError, TypeError, KeyError):
                continue
            start, end = instant(row["starts"]), instant(row["ends"])
            if end <= current:
                continue
            items.append(
                {
                    **row,
                    "date": start.date().isoformat(),
                    "when": format_when(start, end, row["all_day"]),
                    "expires": end.isoformat(),
                    "category_label": CATEGORY_LABELS[row["category"]],
                }
            )
    items.sort(key=lambda e: (e["starts"], e["town"], e["title"].lower()))
    return items, sources


def filter_events(
    items,
    *,
    town=None,
    category=None,
    on_date=None,
    date_from=None,
    date_to=None,
):
    """Filter active community events by town, category and date or date range."""
    if category is not None and category not in CATEGORIES:
        raise ValueError(f"Unsupported category: {category}")
    exact = date.fromisoformat(on_date) if isinstance(on_date, str) else on_date
    start_day = (
        date.fromisoformat(date_from) if isinstance(date_from, str) else date_from
    )
    end_day = date.fromisoformat(date_to) if isinstance(date_to, str) else date_to
    result = []
    for item in items:
        if town and item["town"] != town:
            continue
        if category and item["category"] != category:
            continue
        day = date.fromisoformat(item["date"])
        if exact and day != exact:
            continue
        if start_day and day < start_day:
            continue
        if end_day and day > end_day:
            continue
        result.append(item)
    return result
