"""Find town council agenda documents at each town's own index, by meeting date.

discover() reads only the town source: no state filing is consulted. The
caller's get(url) owns identification, robots, rate limits and caching.
"""

import json
import re
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, quote, urljoin, urlsplit

from bs4 import BeautifulSoup

from sca.sources import iqm, ri
from sca.sources.clerk import TIME as CLERK_TIME

BOARD = "Town Council"
STAMP = "%b %d, %Y %I:%M %p"
CLERK_FILE = re.compile(r"/([a-z]{3})(\d{2})_(\d{2})[^/]*\.htm$", re.IGNORECASE)
CIVIC_FILE = re.compile(r"/AgendaCenter/ViewFile/Agenda/_(\d{2})(\d{2})(\d{4})-\d+$")
CIVIC_POSTED = re.compile(
    r"(?:Posted|Amended)\s+(\w+ \d{1,2}, \d{4} \d{1,2}:\d{2} [AP]M)"
)
IQM_POSTED = re.compile(r"Published on:\s*([^<]+?)\s*<")
STATE_FILED = re.compile(
    r"Agenda filed on (\w+)\s+(\d{1,2}) (\d{4}), (\d{2}:\d{2}[AP]M)"
)


def discover(town, config, get, start, end, board=BOARD):
    """One board's agenda documents for meetings dated start..end inclusive.

    Returns dicts sorted by date, time and url: date (ISO), time (HH:MM or
    None), url (absolute town document) and, where the index states it,
    posted_at (ISO 8601). Where a revised agenda gets a new address, key is
    the meeting's stable address, so a revision is not taken for a new meeting.
    """
    try:
        platform = PLATFORMS[config["platform"]]
    except KeyError:
        raise ValueError(f"No discovery for {town}: {config['platform']}") from None
    found = {}
    for row in platform({**config, "town": town, "board": board}, get, start, end):
        if start.isoformat() <= row["date"] <= end.isoformat():
            found.setdefault(row["url"], row)
    return sorted(found.values(), key=lambda r: (r["date"], r["time"] or "", r["url"]))


def _iqm(config, get, start, end):
    """IQM2 year calendars, with posting times from the recent-items feed."""
    feed = iqm._feed_url(config["agenda_url"], get)
    posted = {}
    for entry in get(feed).decode("utf-8", "replace").split("<h2>"):
        doc = re.search(r"Type=14&(?:amp;)?ID=(\d+)", entry)
        stamp = IQM_POSTED.search(entry)
        if doc and stamp:
            posted[doc[1]] = parsedate_to_datetime(stamp[1]).isoformat()
    for year in range(start.year, end.year + 1):
        url = urljoin(feed, f"/Citizens/Calendar.aspx?From=1/1/{year}&To=12/31/{year}")
        page = BeautifulSoup(get(url), "html.parser")
        if not page.select_one("[id$=pnlMeetings]"):
            raise ValueError(f"Missing IQM2 meeting list for {year}")
        for meeting in page.select(".MeetingRow"):
            details = meeting.select_one(".RowDetails")
            when = meeting.select_one(".RowLink a")
            if not details or not when:
                continue
            if details.get_text(" ", strip=True).split(" - ")[0] != config["board"]:
                continue
            held = datetime.strptime(when.get_text(" ", strip=True), STAMP)
            for link in meeting.select("a[href]"):
                parts = urlsplit(urljoin(url, link["href"]))
                query = {k.lower(): v[0] for k, v in parse_qs(parts.query).items()}
                if (
                    not parts.path.lower().endswith("/fileopen.aspx")
                    or query.get("type") != "14"
                ):
                    continue
                row = {
                    "date": held.date().isoformat(),
                    "time": f"{held:%H:%M}",
                    # Inline=True only changes how a browser presents the file.
                    "url": f"{parts.scheme}://{parts.netloc}{parts.path}?Type=14&ID={query['id']}",
                }
                if query["id"] in posted:
                    row["posted_at"] = posted[query["id"]]
                yield row


def _civic(config, get, start, end):
    """CivicPlus Agenda Center: the board's category, one request per earlier year."""
    base = config["agenda_url"]
    # The town's heading for a board can differ from the name filed with the state.
    heading = config.get("category", config["board"])
    page = BeautifulSoup(get(base), "html.parser")
    section = next(
        (
            div
            for div in page.select("div.listing[id^=cat]")
            if div.h2 and div.h2.get_text(" ", strip=True) == heading
        ),
        None,
    )
    if section is None:
        raise ValueError(f"Missing Agenda Center category: {heading}")
    category = section["id"].removeprefix("cat")
    listed = {int(y) for y in re.findall(r"changeYear\((\d{4}),", str(section))}
    current = section.select_one("ul.years li.current")
    shown = int(current.get_text(strip=True)) if current else None
    for year in range(start.year, end.year + 1):
        if year == shown:
            rows = section
        elif year in listed:
            rows = BeautifulSoup(
                get(
                    urljoin(
                        base,
                        f"/AgendaCenter/UpdateCategoryList?year={year}&catID={category}"
                        "&startDate=&endDate=&term=&prevVersionScreen=false",
                    )
                ),
                "html.parser",
            )
        else:
            continue
        for item in rows.select("tr.catAgendaRow"):
            for link in item.select("a[href]"):
                if match := CIVIC_FILE.search(link["href"]):
                    break
            else:
                continue
            month, day, held_year = match.groups()
            row = {
                "date": f"{held_year}-{month}-{day}",
                "time": None,  # the Agenda Center lists no meeting time
                "url": urljoin(base, link["href"]),
            }
            title = " ".join(item.h3.stripped_strings) if item.h3 else ""
            if stamp := CIVIC_POSTED.search(title):
                try:
                    row["posted_at"] = datetime.strptime(stamp[1], STAMP).isoformat(
                        timespec="minutes"
                    )
                except ValueError:
                    pass
            yield row


def _text(content):
    soup = BeautifulSoup(content.decode("utf-8-sig", "replace"), "html.parser")
    for tag in soup(["head", "script", "style"]):
        tag.decompose()
    return " ".join(soup.get_text(" ").split())


def _clerk(config, get, start, end):
    """ClerkBase: the current council agenda folder plus its archive, by year."""
    months = [f"{datetime(2000, m, 1):%b}".lower() for m in range(1, 13)]
    folders = 0

    def walk(url, depth):
        nonlocal folders
        for link in BeautifulSoup(get(url), "html.parser").select("a.js-doc-view"):
            href = link.get("href", "")
            title = link.get("title", "")
            toc = link.get("data-toc-url")
            if match := CLERK_FILE.search(href):
                if not depth or match[1].lower() not in months:
                    continue
                month = months.index(match[1].lower()) + 1
                day = f"20{match[3]}-{month:02}-{match[2]}"
                if not start.isoformat() <= day <= end.isoformat():
                    continue
                document = urljoin(url, href)
                # The index rarely states a time, and one date can hold two sessions.
                clock = CLERK_TIME.search(title) or CLERK_TIME.search(
                    _text(get(document))
                )
                yield {
                    "date": day,
                    "time": clock
                    and f"{int(clock[1]) % 12 + 12 * (clock[3].lower() == 'p'):02}"
                    f":{clock[2] or '00'}",
                    "url": document,
                }
            elif toc and depth < 2:
                if depth:
                    year = re.match(r"\d{4}", title)
                    if not year or not start.year <= int(year[0]) <= end.year:
                        continue
                elif not ("council" in title.lower() and "agenda" in title.lower()):
                    continue
                folders += 1
                yield from walk(urljoin(url, toc), depth + 1)

    yield from walk(config["agenda_url"], 0)
    if not folders:
        raise ValueError("Missing ClerkBase council agenda folder")


def _state(config, get, start, end):
    """The agenda a town files with the state, for towns whose own index bars robots."""
    town = config["town"]
    wanted = config.get("state_body", f"{town} {config['board']}").lower()
    page = BeautifulSoup(
        get(ri.BASE + "/openmeetings"), "html.parser", from_encoding="utf-8"
    )
    monday = start - timedelta(days=start.weekday())
    while monday <= end:
        rows = ri.listings(page, monday, {town: config}, [])
        for _, body, when, source, mid in rows:
            if body.lower() != wanted or not start <= when.date() <= end:
                continue
            if "entity" in config and parse_qs(urlsplit(source).query).get(
                "EntityID"
            ) != [str(config["entity"])]:
                continue
            detail = BeautifulSoup(
                get(
                    f"{ri.BASE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID={mid}"
                ),
                "html.parser",
                from_encoding="utf-8",
            )
            text = " ".join(detail.get_text(" ").split())
            url = ri.agenda_url(detail)
            if detail.select_one('#HdnCancelMeetingFlag[value="1"]'):
                continue
            # The yearly schedule is filed as a meeting. It is not an agenda.
            if not url or re.search(r"Annual Calendar:\s*Yes", text):
                continue
            row = {
                "date": when.date().isoformat(),
                "time": f"{when:%H:%M}",
                "url": url,
                "key": source,
            }
            if filed := STATE_FILED.search(text):
                row["posted_at"] = datetime.strptime(
                    " ".join(filed.groups()), "%b %d %Y %I:%M%p"
                ).isoformat(timespec="minutes")
            yield row
        monday += timedelta(days=7)


def _civicclerk(config, get, start, end):
    """CivicClerk: published council events and their newest agenda file."""
    api = config["agenda_url"].rstrip("/")
    query = (
        f"categoryName eq '{config['board']}' and startDateTime ge {start.isoformat()}"
        f" and startDateTime le {end.isoformat()}T23:59:59Z"
    )
    events = json.loads(
        get(f"{api}/v1/Events?$filter={quote(query)}&$orderby=startDateTime")
    )["value"]
    for event in events:
        agendas = [
            f for f in event.get("publishedFiles") or [] if f["type"] == "Agenda"
        ]
        if not agendas:
            continue
        newest = max(agendas, key=lambda f: f["publishOn"])
        yield {
            # The portal writes local times with a Z. The start can be a later
            # session than the one filed with the state, so it is left unset.
            "date": event["startDateTime"][:10],
            "time": None,
            "url": f"{api}/v1/Meetings/GetMeetingFileStream"
            f"(fileId={newest['fileId']},plainText=false)",
            "key": f"{api}/v1/Events({event['id']})",
            "posted_at": newest["publishOn"][:16],
        }


PLATFORMS = {
    "IQM2": _iqm,
    "CivicPlus": _civic,
    "ClerkBase": _clerk,
    "State": _state,
    "CivicClerk": _civicclerk,
}
