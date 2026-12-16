"""Minutes outcome classifier for South Kingstown Town Council."""

import re

# South Kingstown records actions with "(UNANIMOUSLY )VOTED: to <verb>" (lowercase
# "to") or "UNANIMOUSLY VOTED: that ..." and discussion-only items with
# "Discussion ensues." (often followed by "No action is taken.").
ANY_VOTE = re.compile(r"\b(?:UNANIMOUSLY\s+)?VOTED:")
# Running the meeting is not a decision. "Continue past 11 PM" is not a deferral.
PROCEDURAL = re.compile(
    r"\b(?:UNANIMOUSLY\s+)?VOTED:\s+to\s+(?:(?:open|close)\s+the\s+Public\s+Hearing"
    r"|continue\s+the\s+meeting\s+past|adjourn|recess|reconvene"
    r"|approve\s+the\s+Consent\s+Agenda)\b"
)
FAILED = re.compile(
    r"\b(?:motion|vote)\s+(?:fails|failed|does\s+not|did\s+not)\b", re.IGNORECASE
)
PAGE = re.compile(r"^(?:[A-Z]+ SESSION|[A-Z]+ \d{1,2}, \d{4}|\d{1,3})$")
SECTION = re.compile(r"^(\d{1,2})\. (?:[A-Z]\. )?([A-Z][A-Z &/,'’-]{3,}.*)$")
# Since November 23, 2026 headings are in title case, such as "6. Consent Agenda".
TITLE_SECTION = re.compile(
    r"^(\d{1,2})\. ((?:[A-Z][A-Za-z/'’-]*|of|and|the|to|for)"
    r"(?: (?:[A-Z][A-Za-z/'’-]*|of|and|the|to|for|&))*)$"
)
ITEM = re.compile(r"^(?:\(CA\) )?(\d{1,2})?([A-Z])\. \S")
MOVED = re.compile(r"\bis brought forward\.$")
# Procedure, and letters or remarks from residents speaking as private people.
SKIP = re.compile(
    r"SESSION|ROLL CALL|PLEDGE|MINUTES OF|SWEARING|INTERVIEW|PUBLIC COMMENT"
    r"|COMMUNICATIONS|ADJOURN",
    re.IGNORECASE,
)
ELECTION_SUBSECTION = re.compile(
    r"^[A-Z]\.\s+Nomination and Election of Officers\b", re.IGNORECASE
)
DEFERRAL = re.compile(
    r"\b(?:UNANIMOUSLY\s+)?VOTED:\s+to\s+(?:continue|table|defer|postpone|refer)\b"
)
ELECTED = re.compile(r"\b(?:UNANIMOUSLY\s+)?VOTED:\s+to\s+elect\b")
FAILED_NOMINATION = re.compile(
    r"nomination\s+of\b.{0,220}?\bthe\s+motion\s+fails\b",
    re.IGNORECASE | re.DOTALL,
)
APPROVAL = re.compile(
    r"\b(?:UNANIMOUSLY\s+)?VOTED:\s+(?:to\s+"
    r"(?:approve|award|authorize|adopt|accept|grant|affirm|amend|appoint|reappoint|execute|ratify|elect)\b"
    r"|that\b[^.]*\b(?:accepted|approved|adopted)\b)"
)
DISCUSSION = re.compile(
    r"\bDiscussion ensues\b|\b(?:reviews|presents|announces|notes|explains)\b"
)
DECISION = re.compile(r"\bVOTED\b|\bvotes?\s+(?:no|nay|yes|aye)\b|\babstains?\b")
UNANIMOUS = re.compile(r"\bUNANIMOUSLY\s+VOTED:")
TALLY = re.compile(r"\bVote:\s*(\d+-\d+)\b", re.IGNORECASE)
INDIVIDUAL = re.compile(
    r"((?:Council\s+(?:President|Vice\s+President|Member))\s+[A-Za-z.'’-]+)\s+"
    r"(votes?\s+(?:no|nay|yes|aye|against|in\s+favor)|abstains?|recuses?)\b",
    re.IGNORECASE,
)
ROLL_CALL_PAIR = re.compile(
    r"\b([A-Z][A-Za-z.'’-]+)\s*[–-]\s*(aye|nay|abstain(?:ed)?|recuse[d]?)\b",
    re.IGNORECASE,
)


def extract_vote(text):
    """Extract vote tally and individual votes directly from South Kingstown minutes."""
    if not isinstance(text, str) or not text.strip():
        return None
    text = PROCEDURAL.sub("", text)
    # In contested officer elections, extract only the winning vote.
    if elected := ELECTED.search(text):
        text = text[elected.start() :]
    votes = len(ANY_VOTE.findall(text))
    tally = "Unanimous" if votes and votes == len(UNANIMOUS.findall(text)) else None
    if not tally and ANY_VOTE.search(text) and (match := TALLY.search(text)):
        tally = match.group(1)
    individual = [f"{who}: {stance}" for who, stance in INDIVIDUAL.findall(text)]
    if elected:
        for line in text.splitlines():
            pairs = ROLL_CALL_PAIR.findall(line)
            if len(pairs) >= 3:
                yes = sum(1 for _, stance in pairs if stance.lower() == "aye")
                no = sum(1 for _, stance in pairs if stance.lower() == "nay")
                if not tally and (yes or no):
                    tally = f"{yes}-{no}"
                individual.extend(
                    f"{who}: {stance.lower()}"
                    for who, stance in pairs
                    if stance.lower() != "aye"
                )
    if not tally and not individual:
        return None
    return {
        "tally": tally,
        "mover": None,
        "seconder": None,
        "individual": individual,
    }


def split(text):
    """Split the minutes into lettered items. Items can be taken out of order."""
    items, seen, current = [], set(), None
    section, skipping = 0, True
    for line in map(str.strip, text.splitlines()):
        if not line or PAGE.match(line) or MOVED.search(line):
            continue
        heading = SECTION.match(line)
        if not heading and (title := TITLE_SECTION.match(line)):
            # Sections count up, so a numbered list inside an item is not one.
            heading = title if int(title[1]) > section else None
        if heading:
            section, current = int(heading[1]), None
            skipping = bool(SKIP.search(heading[2]))
            continue
        if skipping and ELECTION_SUBSECTION.match(line):
            skipping, current = False, None
            continue
        match = ITEM.match(line)
        # "12A." names its own section when the council takes it early.
        key = (int(match[1] or section), match[2]) if match else None
        if key and key not in seen and (match[1] or not skipping):
            seen.add(key)
            current = [line]
            items.append(current)
        elif current is not None:
            current.append(line)
    return ["\n".join(item) for item in items]


def classify(text):
    """Classify one South Kingstown Town Council minutes passage, or None on drift."""
    if not isinstance(text, str) or not text.strip():
        return None
    stripped = PROCEDURAL.sub("", text.strip())
    elected = ELECTED.search(stripped)
    check = (
        FAILED_NOMINATION.sub("", stripped[: elected.start()])
        + stripped[elected.start() :]
        if elected
        else stripped
    )
    if FAILED.search(check):
        return None
    deferred = bool(DEFERRAL.search(stripped))
    approved = bool(APPROVAL.search(stripped))
    if deferred and approved:
        return None
    if deferred:
        return "deferral"
    if approved:
        return "approval"
    if DECISION.search(stripped):
        return None
    if DISCUSSION.search(stripped):
        return "discussion"
    return None
