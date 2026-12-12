import re
import time
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

BASE = "https://opengov.sos.ri.gov"
USER_AGENT = "SouthCountyAgenda/0.1 (independent weekly meeting digest; https://github.com/crzyc98/southcounty-agenda)"


def fetch(client, path, url):
    if not path.exists():
        for attempt in range(3):
            time.sleep(2**attempt)
            try:
                response = client.get(url, headers={"User-Agent": USER_AGENT})
                response.raise_for_status()
            except httpx.HTTPError as exc:
                if attempt == 2 or (
                    isinstance(exc, httpx.HTTPStatusError)
                    and exc.response.status_code < 500
                    and exc.response.status_code not in (408, 429)
                ):
                    raise
                continue
            path.write_bytes(response.content)
            break
    return BeautifulSoup(path.read_bytes(), "html.parser", from_encoding="utf-8")


def listings(page, monday, towns, errors):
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
            if not monday <= start.date() < monday + timedelta(days=7):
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
