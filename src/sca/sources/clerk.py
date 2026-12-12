"""ClerkBase (clerkshq.com) town council agendas.

Agendas are Word exports at /Content/<site>/council/<yyyy>/<mon><dd>_<yy><suffix>.htm.
The suffix varies by town and by meeting (ag, dk, dk2), so the date-built
file name is matched against the town's table of contents, not guessed.
"""

import re
from datetime import date
from urllib.parse import urljoin

from bs4 import BeautifulSoup

SKIP = ("minute", "resolution", "ordinance", "vote", "archive", "work session")
BLOCKS = ["p", "div", "tr", "li", "table", "h1", "h2", "h3", "h4", "h5", "h6"]
MONTHS = [date(2000, m, 1).strftime("%B") for m in range(1, 13)]
DATE = re.compile(rf"\b({'|'.join(MONTHS)})\s+(\d{{1,2}}),?\s+(\d{{4}})", re.IGNORECASE)
TIME = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s*m\b", re.IGNORECASE)


def candidates(meeting, config, get):
    """Agenda URLs filed for the meeting's date, same-day siblings included."""
    if "town council" not in meeting["body"].lower():
        return []
    day = date.fromisoformat(meeting["date"])
    stem = f"{day:%b%d_%y}".lower()
    found = []

    def walk(url, depth):
        for link in BeautifulSoup(get(url), "html.parser").select("a.js-doc-view"):
            href = link.get("href", "")
            title = link.get("title", "").lower()
            toc = link.get("data-toc-url")
            if href.lower().endswith(".htm"):
                if depth and href.rsplit("/", 1)[-1].lower().startswith(stem):
                    found.append(urljoin(url, href))
            elif (
                toc
                and depth < 2
                and ("agenda" if depth else "council") in title
                and not any(word in title for word in SKIP)
            ):
                walk(urljoin(url, toc), depth + 1)

    walk(config["agenda_url"], 0)
    return list(dict.fromkeys(found))


def extract(content, meeting):
    """Clean agenda text, or ValueError unless it opens with the meeting's date and time."""
    soup = BeautifulSoup(content.decode("utf-8-sig", "replace"), "html.parser")
    for tag in soup(["head", "script", "style"]):
        tag.decompose()
    for tag in soup.find_all("br"):
        tag.replace_with("\x00")
    for tag in soup.find_all(["td", "th"]):
        tag.append(" ")
    for tag in soup.find_all(BLOCKS):
        tag.insert_before("\x00")
        tag.append("\x00")
    # Word wraps source lines mid-paragraph, so only tag boundaries break lines.
    paragraphs = soup.get_text().replace("\r", "").replace("\n", " ").split("\x00")
    lines = [" ".join(line.split()) for line in paragraphs]
    text = "\n".join(line for line in lines if line)
    text = text.split("Published by ClerkBase")[0].strip()

    day = date.fromisoformat(meeting["date"])
    found = DATE.search(text)
    if not found or (
        MONTHS.index(found[1].title()) + 1,
        int(found[2]),
        int(found[3]),
    ) != (day.month, day.day, day.year):
        raise ValueError(f"agenda is not dated {meeting['date']}")
    hour, minute = map(int, meeting["time"].split(":"))
    found = TIME.search(text)
    if not found or (
        int(found[1]) % 12 + 12 * (found[3].lower() == "p"),
        int(found[2] or 0),
    ) != (hour, minute):
        raise ValueError(f"agenda does not start at {meeting['time']}")
    return text
