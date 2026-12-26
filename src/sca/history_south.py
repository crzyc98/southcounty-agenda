"""Choose archived South Kingstown council decisions for private review."""

import re
from datetime import date

from sca.minutes import south_kingstown_history as parser
from sca.recaps import sensitive_passage

BODY = "Historical South Kingstown Town Council"
LIMIT = 6  # per meeting
RULES = re.compile(r"\b(?:ordinance|resolution)\b", re.IGNORECASE)
# Repeated at most meetings, or about one person or business.
ROUTINE = re.compile(
    r"\babate(?:ment)?s?\b|\bplaced on file\b|\bCivil Action\b|\bclaims? (?:of|by|from|filed)\b"
    r"|\b(?:advertise|Order of Notice)\b|\bminutes of\b|\bSubdivision Bond\b"
    r"|\bto grant\b[^.]{0,120}\bLicenses?\b|\b(?:condolences?|congratulat\w+|proclamation)\b"
    r"|\bto (?:re)?appoint\b|\bto an? .{0,40}term\b|\badd(?:ed)? to the Agenda\b",
    re.IGNORECASE,
)
# "Accept the report and deny the request" is no approval to a reader.
DENIAL = re.compile(r"\b(?:deny|denying|denial|denied)\b", re.IGNORECASE)


def matches(units, day, kind):
    """The first page names this council alone and the date the state lists."""
    if kind != "minutes" or not units or "page" not in units[0]:
        return False
    header = " ".join(units[0]["text"][:700].split()).upper()
    expected = date.fromisoformat(day).strftime("%B %-d, %Y").upper()
    return (
        re.match(rf"[A-Z ]*SESSION {re.escape(expected)}\b", header) is not None
        and "TOWN COUNCIL OF THE TOWN OF SOUTH KINGSTOWN" in header
        and "JOINT" not in header
    )


def candidates(units):
    found = []
    for page, vote_page, text in parser.passages(units):
        if len(text) > 3000 or ROUTINE.search(" ".join(text.split())):
            continue
        if DENIAL.search(text) or sensitive_passage(BODY, text):
            continue
        found.append((page, vote_page, text, parser.classify(text)))
    return sorted(
        found,
        key=lambda x: (
            x[3] == "approval",
            x[2].startswith("(CA)"),
            not RULES.search(x[2]),
            "$" not in x[2],
        ),
    )[:LIMIT]
