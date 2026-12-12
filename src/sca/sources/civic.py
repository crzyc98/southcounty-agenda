"""Match CivicPlus filings by body and meeting date, never by RSS publication date."""

import re
from datetime import date
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from defusedxml import ElementTree


def candidates(meeting, config, get):
    base = config["agenda_url"]
    body = meeting["body"].removeprefix(meeting["town"] + " ").casefold()
    day = date.fromisoformat(meeting["date"]).strftime("%m%d%Y")
    ids = set()
    if feed := config.get("rss"):
        channel = ElementTree.fromstring(get(feed)).find("channel")
        if channel is None:
            raise ValueError("Missing Agenda Center RSS channel")
        for item in channel.findall("item"):
            title = item.findtext("title") or ""
            if body in title.casefold():
                ids.add((item.findtext("link") or "").rstrip("/").split("/")[-1])
        if not ids:
            return []

    page = BeautifulSoup(get(base), "html.parser")
    rows = page.select("tr.catAgendaRow")
    if not rows:
        raise ValueError("Missing Agenda Center table")
    urls = set()
    for row in rows:
        if body not in " ".join(row.stripped_strings).casefold():
            continue
        for link in row.select("a[href]"):
            path = link["href"]
            match = re.fullmatch(rf"/AgendaCenter/ViewFile/Agenda/_{day}-(\d+)", path)
            if match and (not ids or match[1] in ids):
                urls.add(urljoin(base, path))
    if len(urls) > 1:
        raise ValueError("Ambiguous Agenda Center listings")
    return sorted(urls)
