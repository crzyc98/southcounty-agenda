"""Minutes outcome classifier for North Kingstown Town Council."""

import re

from sca.minutes import CONSENT, IMAGE, typed

# Slides and charts pasted into the minutes are read by OCR and marked.
OCR_IMAGES = True
# Public comment is kept as one passage. Speakers are never named in a recap.
PUBLIC_COMMENT = True

# North Kingstown records substantive motions as "VOTED: To <verb>" (capital T)
# or "A resolution was passed as follows:", and narrative reports as numbered
# items without a vote line.
NUMBERED = re.compile(r"^\d+\.\s+\S")
ANY_VOTE = re.compile(r"\b(?:FURTHER\s+)?VOTED:\s+To\b|\bA resolution was passed\b")
PROCEDURAL_VOTE = re.compile(
    r"\bVOTED:\s+To\s+(?:open|close)\s+the\s+Public\s+Hearing\b"
)
DEFERRAL = re.compile(
    r"\b(?:FURTHER\s+)?VOTED:\s+To\s+(?:continue|table|defer|postpone|refer)\b"
)
APPROVAL = re.compile(
    r"\b(?:FURTHER\s+)?VOTED:\s+To\s+"
    r"(?:approve|award|adopt|accept|grant|authorize|amend|execute|confirm|appoint|reappoint|extend|elect)\b"
    r"|\b(?:FURTHER\s+)?VOTED:\s+That\b[^.]*\bis\s+hereby\s+(?:re)?appointed\b"
    r"|\bA resolution was passed as follows:"
    r"|\bvoted\s+to\s+adopt\s+the\s+following\s+resolution:"
)
NO_OBJECTION = re.compile(
    r"\b(?:FURTHER\s+)?VOTED:\s+That\s+no\s+substantive\s+objection\s+be\s+filed\b"
)
FIRST_READING = re.compile(
    r"\bVOTED:\s+That\s+this\s+shall\s+constitute\s+the\s+First\s+Reading\b"
)
# A report that also records a motion is never just a discussion.
DECISION = re.compile(
    r"\bmotion\b|\bVOTED\b|\bvoted\s+(?:to|no|nay|aye|yes)\b|\babstained\b"
    r"|\bresolution\s+was\s+(?:passed|adopted)\b"
)
PAGE = re.compile(r"^(?:[A-Z]+ \d{1,2}, \d{4} BOOK \d+ PAGE|\d{1,3})$")
SECTION = re.compile(r"^[IVX]+\.? [A-Z][A-Z &/,'’-]+$")
CONSENT_SECTION = re.compile(r"^[IVX]+\.? CONSENT AGENDA$")
CONSENT_RANGE = re.compile(
    r"VOTED:\s+To\s+approve\s+Consent\s+Agenda\s+Item\s+Numbers?\s+(\d+)\s+"
    r"through\s+(\d+)\b(.*)",
    re.IGNORECASE | re.DOTALL,
)
# A speaker is introduced by name, often with a home address.
SPEAKER = re.compile(
    r"(?:^|(?<=[.!?]\s))((?:[A-Z][A-Za-z.'’-]+ ){1,3}[A-Z][A-Za-z'’-]+)"
    r"(?:, [^,\n]{3,60},)? (?:stated|spoke|thanked|asked|said|read)\b",
    re.MULTILINE,
)
ITEM = re.compile(r"^(\d{1,3})\. \S")
NARRATIVE = re.compile(
    r"\b(?:stated|spoke|explained|noted|asked|updated|gave\s+the\s+following\s+report"
    r"|gave\s+an\s+informational\s+report)\b",
    re.IGNORECASE,
)
MOTION_UNANIMOUS = re.compile(
    r"Motion\s+(?:was\s+made\s+)?by\s+Councilor\s+"
    r"([A-Za-z.'’-]+(?: [A-Z][A-Za-z.'’-]+)?),\s*seconded\s+by\s+Councilor\s+"
    r"([A-Za-z.'’-]+(?: [A-Z][A-Za-z.'’-]+)?)\s+and\s+unanimously\s+VOTED\b",
    re.IGNORECASE,
)
MOTION_SPLIT = re.compile(
    r"Motion\s+by\s+Councilor\s+([A-Za-z.'’-]+(?: [A-Z][A-Za-z.'’-]+)?),\s*seconded"
    r"\s+by\s+Councilor\s+([A-Za-z.'’-]+(?: [A-Z][A-Za-z.'’-]+)?)\s+and\s+was\s+VOTED:",
    re.IGNORECASE,
)
TALLY = re.compile(r"\bVote:\s*(\d+-\d+)\b|\b(\d+-\d+)\s+vote\b", re.IGNORECASE)
INDIVIDUAL = re.compile(
    r"((?:President|Councilor)\s+[A-Za-z.'’-]+)\s+"
    r"(recused\s+(?:himself|herself|themselves)\s+from\s+the\s+vote"
    r"|voted\s+(?:no|nay|aye|yes|to\s+abstain)|abstained)\.",
    re.IGNORECASE,
)
ROLL_CALL = re.compile(
    r"^((?:President|Councilor)\s+[A-Za-z.'’-]+)\s*[-–]\s*"
    r"(Aye|Nay|No|Yes|Abstain(?:ed)?|Recused?)$",
    re.IGNORECASE | re.MULTILINE,
)


def extract_vote(text):
    """Extract vote tally and individual notes directly from North Kingstown minutes."""
    if not isinstance(text, str) or not text.strip():
        return None
    own, _, consent = typed(text).partition(CONSENT)
    found = _vote(own)
    if found or not consent:
        return found
    # The item has no motion of its own. It passed with the consent agenda.
    found = _vote(consent)
    return found and {**found, "consent": True}


def _vote(text):
    cleaned = PROCEDURAL_VOTE.sub("", text.strip())
    tally = None
    mover = None
    seconder = None
    if match := MOTION_UNANIMOUS.search(cleaned):
        mover, seconder = match.group(1), match.group(2)
        tally = "Unanimous"
    elif match := MOTION_SPLIT.search(cleaned):
        mover, seconder = match.group(1), match.group(2)
    if match := TALLY.search(cleaned):
        tally = match.group(1) or match.group(2)
    individual = [f"{who}: {stance}" for who, stance in INDIVIDUAL.findall(cleaned)]
    if roll := ROLL_CALL.findall(cleaned):
        yes = sum(1 for _, stance in roll if stance.lower() in {"aye", "yes"})
        no = sum(1 for _, stance in roll if stance.lower() in {"nay", "no"})
        other = [
            f"{who}: {stance}"
            for who, stance in roll
            if stance.lower() not in {"aye", "yes"}
        ]
        if other:
            individual.extend(other)
            if tally == "Unanimous":
                tally = None
        if tally is None and (yes or no):
            tally = f"{yes}-{no}"
    if not any((tally, mover, seconder, individual)):
        return None
    return {
        "tally": tally,
        "mover": mover,
        "seconder": seconder,
        "individual": individual,
    }


def speakers(text):
    """Names of the people who spoke in a passage, so a recap can leave them out."""
    return [match[1] for match in SPEAKER.finditer(typed(text))]


def consent_items(motion):
    """Item numbers one consent agenda motion covers, or none when unclear."""
    match = CONSENT_RANGE.search(" ".join(motion.split()))
    if not match:
        return set()
    first, last, rest = int(match[1]), int(match[2]), match[3]
    if not first <= last <= first + 60:
        return set()
    excepted = set()
    if re.search(r"\bexception\b|\bexcept\b|\bexcluding\b", rest, re.IGNORECASE):
        excepted = {int(n) for n in re.findall(r"\b\d{1,3}\b", rest)}
    elif rest.strip(" .") not in ("", "as presented"):
        return set()
    return set(range(first, last + 1)) - excepted


def split(text):
    """Split the minutes into numbered items. Items can be taken out of order.

    The consent agenda is passed by one motion recorded under its heading. That
    motion is copied, marked, under each item it names.
    """
    items, seen, current = [], set(), None
    motion, collecting = [], False
    for line in map(str.strip, text.splitlines()):
        if not line or PAGE.match(line):
            continue
        if SECTION.match(line):
            current = None
            collecting = bool(CONSENT_SECTION.match(line)) and not motion
            continue
        match = ITEM.match(line)
        number = int(match[1]) if match else 0
        # A number already used belongs to a list inside the current item.
        if number and number not in seen and number <= max(seen, default=0) + 10:
            if not seen and number != 1:
                continue
            seen.add(number)
            collecting = False
            current = [line]
            items.append(current)
        elif current is not None:
            current.append(line)
        elif collecting and not line.startswith(IMAGE.strip()):
            motion.append(line)
    covered = consent_items(" ".join(motion))
    result = []
    for item in items:
        number = int(ITEM.match(item[0])[1])
        if number in covered and not re.search(
            r"\bmotion\b", " ".join(item), re.IGNORECASE
        ):
            item = [*item, CONSENT, *motion]
        result.append("\n".join(item))
    return result


def classify(text):
    """Classify one North Kingstown Town Council minutes passage, or None on drift."""
    if not isinstance(text, str) or not text.strip():
        return None
    # Image text and the shared consent motion never decide what an item was.
    stripped = typed(text).partition(CONSENT)[0].strip()
    if not stripped:
        return None
    cleaned = PROCEDURAL_VOTE.sub("", stripped)
    deferred = bool(DEFERRAL.search(cleaned))
    approved = bool(APPROVAL.search(cleaned))
    first_reading = bool(FIRST_READING.search(cleaned))
    no_objection = bool(NO_OBJECTION.search(cleaned))
    if deferred + approved + first_reading + no_objection > 1:
        return None
    if no_objection:
        return "no_objection"
    if first_reading:
        return "first_reading"
    if deferred:
        return "deferral"
    if approved:
        if roll := ROLL_CALL.findall(cleaned):
            yes = sum(1 for _, stance in roll if stance.lower() in {"aye", "yes"})
            no = sum(1 for _, stance in roll if stance.lower() in {"nay", "no"})
            if yes <= no:
                return None
        return "approval"
    if ANY_VOTE.search(cleaned) or DECISION.search(cleaned):
        return None
    if NUMBERED.match(stripped) and NARRATIVE.search(stripped):
        return "discussion"
    return None
