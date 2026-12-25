"""Choose archived Narragansett council decisions for private review."""

import re
from datetime import date

from sca.minutes import CONSENT
from sca.minutes import narragansett_history as parser
from sca.recaps import sensitive_passage

BODY = "Historical Narragansett Town Council"
LIMIT = 6  # per meeting
RULES = re.compile(r"\b(?:ordinance|resolution)\b", re.IGNORECASE)
# Repeated at most meetings and the same every time.
ROUTINE = re.compile(
    r"waiver of interest for taxpayers|(?:real estate|tax|motor vehicle)[\w ]* abatements?\b",
    re.IGNORECASE,
)


# "Approve the recommendation and deny a waiver" is no approval to a reader.
DENIAL = re.compile(r"\b(?:deny|denying|denial|reject)\b", re.IGNORECASE)


def matches(units, day, kind):
    """The first page names the council and the date the state lists."""
    if kind != "minutes" or not units or "page" not in units[0]:
        return False
    header = " ".join(units[0]["text"][:450].split()).upper()
    header = re.sub(r"\b0(\d,)", r"\1", header).replace(" ,", ",")
    expected = date.fromisoformat(day).strftime("%B %-d, %Y").upper()
    return (
        "NARRAGANSETT TOWN COUNCIL" in header
        and "EXECUTIVE SESSION VOTES" not in header
        and re.search(rf"\b{re.escape(expected)}\b", header) is not None
    )


def squashed(units):
    """Some PDFs lose their word spacing on the usual extraction."""
    words = " ".join(u["text"] for u in units if not u.get("ocr")).split()
    return sum(len(w) > 32 and w[:32].isalnum() for w in words) > 8


def candidates(units):
    found = []
    for page, vote_page, text in parser.passages(units):
        if len(text) > 3000 or ROUTINE.search(text) or sensitive_passage(BODY, text):
            continue
        if DENIAL.search(text):
            continue
        found.append((page, vote_page, text, parser.classify(text)))
    return sorted(
        found,
        key=lambda x: (
            x[3] == "approval",
            CONSENT in x[2],
            not RULES.search(x[2]),
            "$" not in x[2],
        ),
    )[:LIMIT]
