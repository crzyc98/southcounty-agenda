"""CivicPlus municipal bid postings, using only sites stated in bid titles."""

import re
from datetime import datetime
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

SOURCES = {
    town: [f"https://www.{town.lower().replace(' ', '')}ri.gov/Bids.aspx"]
    for town in ("North Kingstown", "Narragansett", "South Kingstown")
}
# A purchasing office, pre-bid meeting or contact address need not be the
# project location. Emit only recognized public sites, never a raw bid title.
SITES = ("Town Hall", "Public Library", "Senior Center", "DPW Building", "Town Beach")


def _area(town, title):
    if re.search(
        r"\b(?:cancel\w*|withdraw\w*|postpon\w*|pre[- ]?bid|meeting|submit\w*|"
        r"drop[- ]?off|except|excluding|not)\b",
        title,
        re.IGNORECASE,
    ):
        return None
    sites = (*SITES, "NKGC Clubhouse") if town == "North Kingstown" else SITES
    matches = [s for s in sites if re.search(rf"\b{s}\b", title, re.IGNORECASE)]
    if re.search(r"\btown[- ]?wide\b", title, re.IGNORECASE):
        matches.append(town)
    return matches[0] if len(matches) == 1 else None


def _timestamp(value):
    stamp = datetime.strptime(value, "%m/%d/%Y %I:%M %p").replace(
        tzinfo=ZoneInfo("America/New_York")
    )
    if stamp.utcoffset() != stamp.replace(fold=1).utcoffset():
        raise ValueError("Ambiguous or nonexistent bid time")
    return stamp


def _detail(data, url, title, closes):
    page = BeautifulSoup(data, "html.parser")
    canonical = page.select_one('meta[property="og:url"]')
    if not canonical or canonical.get("content") != url:
        raise ValueError("Unexpected bid detail URL")

    fields = {}
    for label in page.select(".BidDetail strong, .BidListHeader"):
        key = label.get_text(strip=True)
        if key not in {
            "Status:",
            "Bid Title:",
            "Publication Date/Time:",
            "Closing Date/Time:",
        }:
            continue
        row = label.find_parent("tr")
        header = "BidListHeader" in label.get("class", [])
        if row and header:
            row = row.find_next_sibling("tr")
        value = (
            row.select_one(".BidDetail" if header else ".BidDetailSpec")
            if row
            else None
        )
        if not value or key in fields:
            raise ValueError("Missing or repeated bid field")
        fields[key] = value.get_text(strip=True)
    if (
        fields.get("Bid Title:") != title
        or fields.get("Status:") != "Open"
        or fields.get("Closing Date/Time:") != closes
        or not fields.get("Publication Date/Time:")
    ):
        raise ValueError("Incomplete bid or changed since listing")
    start = _timestamp(fields["Publication Date/Time:"])
    end = _timestamp(closes)
    if start >= end:
        raise ValueError("Invalid bid interval")
    return start.isoformat(), end.isoformat()


def fetch_notices(town, url, get):
    if url not in SOURCES.get(town, ()):
        raise ValueError("Unknown bid source")
    page = BeautifulSoup(get(url), "html.parser")
    listing = page.select_one(".bidItems")
    if not listing or not page.title or town not in page.title.get_text():
        raise ValueError("Unexpected town bid listing")
    if listing.get_text(strip=True) == "There are no open bid postings at this time.":
        return []
    rows = listing.select(".listItemsRow.bid")
    counts = [
        s.get_text(strip=True) for s in listing.select(".bidsHeader span:last-child")
    ]
    if (
        not rows
        or not all(re.fullmatch(r"\d+ Bids?", c) for c in counts)
        or sum(int(c.split()[0]) for c in counts) != len(rows)
    ):
        raise ValueError("Incomplete town bid listing")
    notices = []
    for row in rows:
        link = row.select_one(".bidTitle a[href]")
        status = row.select(".bidStatus div:last-child span")
        if (
            not link
            or not re.fullmatch(r"bids\.aspx\?bidID=\d+", link["href"], re.IGNORECASE)
            or len(status) != 2
            or status[0].get_text(strip=True) != "Open"
        ):
            raise ValueError("Unexpected bid row")
        title = link.get_text(strip=True)
        area = _area(town, title)
        if not area:
            continue
        detail = urljoin(url, link["href"])
        start, end = _detail(get(detail), detail, title, status[1].get_text(strip=True))
        notices.append(
            {
                "kind": "bid",
                "issuer": f"Town of {town}",
                "area": area,
                "starts": start,
                "ends": end,
                "url": detail,
            }
        )
    return notices
