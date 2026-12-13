"""Dated notices from the three towns' CivicPlus News Flash feeds.

An RSS publication date is neither a hearing date nor a closure start. Accept
only self-contained descriptions with an explicit affected area. Do not copy
headlines, application details, meeting locations or free text into the site.
"""

import re
from datetime import datetime
from urllib.parse import urljoin
from xml.etree.ElementTree import ParseError
from zoneinfo import ZoneInfo

from defusedxml import ElementTree

SOURCES = {
    town: [
        f"https://www.{town.lower().replace(' ', '')}ri.gov/RSSFeed.aspx?ModID=1&CID=All-0"
    ]
    for town in ("North Kingstown", "Narragansett", "South Kingstown")
}
EASTERN = ZoneInfo("America/New_York")
_DAY = r"[a-z]+ [0-9]{1,2}, [0-9]{4}"
_CLOCK = r"[0-9]{1,2}(?::[0-9]{2})? [ap]\.?m\.?"
_ROAD = r"(?:[a-z'-]+ ){1,5}(?:road|street|avenue|drive|lane|boulevard|way)|route [0-9]{1,3}[a-z]?"
_HEARING = re.compile(
    r"(?:The )?(?P<body>Town Council|Planning Board|Planning Commission|Zoning Board of Review)"
    r" will hold a public hearing (?:on|regarding) (?:a |the )?"
    rf"(?P<area>town[- ]?wide|{_ROAD})"
    r"(?: (?:budget|ordinance|plan|improvements|zoning amendment))?"
    rf" on (?P<day>{_DAY}),? at (?P<start>{_CLOCK})\.?",
    re.IGNORECASE | re.ASCII,
)
_CLOSURE = re.compile(
    rf"(?P<area>{_ROAD}) will be closed (?:on )?(?P<day>{_DAY}),? from "
    rf"(?P<start>{_CLOCK}) (?:to|until) (?P<end>{_CLOCK})\.?",
    re.IGNORECASE | re.ASCII,
)


def _local(day, clock):
    clock = clock.replace(".", "")
    fmt = "%B %d, %Y %I:%M %p" if ":" in clock else "%B %d, %Y %I %p"
    value = datetime.strptime(f"{day} {clock}", fmt).replace(tzinfo=EASTERN)
    if value.utcoffset() != value.replace(fold=1).utcoffset():
        raise ValueError("Ambiguous or missing Eastern time")
    return value


def _notice(town, title, description):
    heading, _, area = title.partition(" - ")
    if heading.casefold() == "public hearing":
        kind = "hearing"
        match = _HEARING.fullmatch(description)
    elif re.fullmatch(r"(?:Temporary )?Road Closure", heading, re.IGNORECASE):
        kind = "road closure"
        match = _CLOSURE.fullmatch(description)
    else:
        return None
    if not match or (area and area.casefold() != match["area"].casefold()):
        return None
    try:
        start = _local(match["day"], match["start"])
        if kind == "hearing":
            end = start
            issuer = f"{town} {match['body']}"
        else:
            end = _local(match["day"], match["end"])
            if end <= start:
                return None
            issuer = f"Town of {town}"
    except ValueError:
        return None
    return {
        "kind": kind,
        "issuer": issuer,
        "area": match["area"],
        "starts": start.isoformat(),
        "ends": end.isoformat(),
    }


def fetch_notices(town, url, get):
    if url not in SOURCES.get(town, ()):
        raise ValueError("Unknown town feed")
    try:
        feed = ElementTree.fromstring(get(url))
    except ParseError as exc:
        raise ValueError("Invalid News Flash XML") from exc
    channel = feed.find("channel")
    listing = urljoin(url, "/CivicAlerts.aspx")
    if (
        feed.tag != "rss"
        or channel is None
        or channel.findtext("link") != listing
        or channel.findtext("title")
        not in (f"{town} - News Flash", f"{town}, RI - News Flash")
        or not channel.findtext("lastBuildDate")
    ):
        raise ValueError("Missing town News Flash channel")
    notices = []
    for item in channel.findall("item"):
        title = item.findtext("title")
        link = item.findtext("link")
        if not title or not link:
            raise ValueError("Unexpected News Flash item")
        description = " ".join((item.findtext("description") or "").split())
        if notice := _notice(town, title.strip(), description):
            if not re.fullmatch(
                re.escape(listing) + r"\?aid=[0-9]+", link, re.IGNORECASE
            ):
                raise ValueError("Unexpected town notice link")
            notices.append({**notice, "url": link})
    return notices
