"""Recognize only self-contained participation directions in one agenda item.

The item splitter may attach a general notice or a footer to a title. Require
an explicit reference to this item, a complete direction and a dated cutoff.
Never copy arbitrary title text, addresses or links into the public page.
"""

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
# A second instruction, qualification or discussion of a rule makes the
# direction unsafe to separate from its context.
_UNCLEAR = re.compile(
    r"\b(?:no|not|if|unless|only|except|may|might|must|proposed|draft|example|"
    r"policy|rules?|procedures?|cancel\w*|postpon\w*|reschedul\w*|continu\w*|"
    r"withdraw\w*|closed|suspend\w*|comment\w*|testimony|speak\w*|input|"
    r"participat\w*|register\w*|registration|sign[- ]?up|deadline|livestream|"
    r"open forum|public forum|general discussion|public session|streaming|zoom|https?|www)\b|[@?]",
    re.IGNORECASE,
)
_DIRECTION = re.compile(
    r"(?P<title>.+?)(?:[.:]| [—–-]) "
    r"(?:To (?:speak|testify) on this (?:agenda )?item in person, "
    r"(?P<register>register|sign in) with the town clerk"
    r"|Deliver written (?P<written>comments|testimony) on this (?:agenda )?item "
    r"to the town clerk) by "
    r"(?P<day>[a-z]+ \d{1,2}, \d{4}|\d{1,2}/\d{1,2}/\d{4}) at "
    r"(?P<hour>0?[1-9]|1[0-2])(?::(?P<minute>[0-5]\d))? "
    r"(?P<period>[ap])\.?m\.? (?P<zone>ET|EST|EDT|Eastern time)"
    r"(?:\. (?P<none>No registration (?:is )?required))?\.?",
    re.IGNORECASE | re.ASCII,
)


def instructions(item: str, meeting_date: str) -> dict[str, str] | None:
    match = _DIRECTION.fullmatch(" ".join(item.split()))
    if not match or _UNCLEAR.search(match["title"]):
        return None
    if match["register"] and match["none"]:
        return None

    fmt = "%m/%d/%Y" if "/" in match["day"] else "%B %d, %Y"
    try:
        day = datetime.strptime(match["day"], fmt).date()
        if day > date.fromisoformat(meeting_date):
            return None
    except ValueError:
        return None
    hour = int(match["hour"]) % 12 + (12 if match["period"].lower() == "p" else 0)
    cutoff = datetime(
        day.year, day.month, day.day, hour, int(match["minute"] or 0), tzinfo=EASTERN
    )
    # Reject both nonexistent spring times and repeated autumn times.
    if cutoff.utcoffset() != cutoff.replace(fold=1).utcoffset():
        return None
    if match["zone"].upper() not in ("ET", "EASTERN TIME", cutoff.tzname()):
        return None

    result = {
        "deadline": f"{day:%B} {day.day}, {day.year} at {hour % 12 or 12}:{cutoff:%M %p} ET",
        "expires": cutoff.isoformat(),
    }
    if match["register"]:
        result["channel"] = "In person"
        result["registration"] = f"{match['register'].capitalize()} with the town clerk"
    else:
        result["channel"] = (
            f"Deliver written {match['written'].lower()} to the town clerk"
        )
        if match["none"]:
            result["registration"] = "No registration required"
    return result
