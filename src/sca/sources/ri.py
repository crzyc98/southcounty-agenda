import re
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup

from sca.download import cached

BASE = "https://opengov.sos.ri.gov"


def fetch(client, path, url):
    return BeautifulSoup(
        cached(client, path, url), "html.parser", from_encoding="utf-8"
    )


def listings(page, monday, towns, errors, *, days=7):
    rows = page.select("#lstUpcomingMeetings tbody tr")
    if not rows:
        raise ValueError("Missing or empty upcoming meetings table")
    for row in rows:
        try:
            stamp = row.select_one("#hdnCompletedDateSeq")
            link = row.select_one('a[href*="OpenMeetingDashboard"]')
            if not stamp or not link:
                raise ValueError("Missing date or dashboard")
            start = datetime.strptime(stamp.get_text(strip=True), "%Y%m%d%H%M%S")
            if not monday <= start.date() < monday + timedelta(days=days):
                continue
            source = urljoin(BASE, link["href"])
            params = parse_qs(urlsplit(source).query)
            entity = int(params["EntityID"][0])
            mid = int(params["MeetingID"][0])
            body = " ".join(link.stripped_strings)
            if not body:
                raise ValueError("Missing body name")
            for town, config in towns.items():
                if entity in config.get("exclude_entities", []):
                    continue
                if entity in config.get("entities", []) or re.search(
                    rf"\b{re.escape(town)}\b", body, re.IGNORECASE
                ):
                    yield town, body, start, source, mid
                    break
        except (KeyError, ValueError) as exc:
            errors.append({"row": row.get_text(" ", strip=True), "error": str(exc)})


def details(client, raw, mid):
    url = f"{BASE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID={mid}"
    return fetch(client, raw / f"detail-{mid}.html", url)


def annual_calendar(page):
    """The state's own mark for a yearly list of regular meetings.

    Its help text: "A list of regularly scheduled meetings filed at the
    beginning of each calendar year. This is not a 48-hour public meeting
    posting or a notice of an annual meeting." See R.I. Gen. Laws 42-46-6(a).
    """
    field = page.select_one("#trMeetingAnnualCalendar")
    return bool(field and field.get_text(" ", strip=True).casefold().endswith("yes"))


def agenda_url(page):
    # The portal displays revisions newest first. Ignore minutes and attachments.
    for link in page.select("a[onclick]"):
        if not link.get_text(strip=True).startswith("Agenda filed"):
            continue
        match = re.fullmatch(r"DownloadMeetingFiles\('([^']+)'\)", link["onclick"])
        if not match:
            return None
        path = match[1].replace("\\\\", "\\")
        return BASE + "/Common/DownloadMeetingFiles?" + urlencode({"FilePath": path})
    return None


def first_filed(page):
    """When the agenda was first filed with the state, as local ISO time, or None."""
    found = []
    for link in page.select("a[onclick]"):
        label = " ".join(link.get_text(" ").split())
        if stamp := re.search(
            r"Agenda filed on (\w{3} \d{1,2} \d{4}, \d{2}:\d{2}[AP]M)", label
        ):
            found.append(datetime.strptime(stamp[1], "%b %d %Y, %I:%M%p"))
    return min(found).isoformat(timespec="minutes") if found else None
