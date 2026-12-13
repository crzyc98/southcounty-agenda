"""Minutes outcome classifier for North Kingstown Town Council."""

import re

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
    r"(?:approve|award|adopt|accept|grant|authorize|amend|execute|confirm|appoint|reappoint)\b"
    r"|\bA resolution was passed as follows:"
)
NARRATIVE = re.compile(
    r"\b(?:stated|spoke|explained|noted|asked|updated|gave\s+the\s+following\s+report"
    r"|gave\s+an\s+informational\s+report)\b",
    re.IGNORECASE,
)
MOTION_UNANIMOUS = re.compile(
    r"Motion\s+by\s+Councilor\s+([A-Za-z.'’-]+),\s*seconded\s+by\s+Councilor\s+"
    r"([A-Za-z.'’-]+)\s+and\s+unanimously\s+VOTED:",
    re.IGNORECASE,
)
MOTION_SPLIT = re.compile(
    r"Motion\s+by\s+Councilor\s+([A-Za-z.'’-]+),\s*seconded\s+by\s+Councilor\s+"
    r"([A-Za-z.'’-]+)\s+and\s+was\s+VOTED:",
    re.IGNORECASE,
)
TALLY = re.compile(r"\bVote:\s*(\d+-\d+)\b|\b(\d+-\d+)\s+vote\b", re.IGNORECASE)
INDIVIDUAL = re.compile(
    r"((?:President|Councilor)\s+[A-Za-z.'’-]+)\s+"
    r"(recused\s+(?:himself|herself|themselves)\s+from\s+the\s+vote"
    r"|voted\s+(?:no|nay|aye|yes|to\s+abstain)|abstained)\.",
    re.IGNORECASE,
)


def extract_vote(text):
    """Extract vote tally and individual notes directly from North Kingstown minutes."""
    if not isinstance(text, str) or not text.strip():
        return None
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
    if not any((tally, mover, seconder, individual)):
        return None
    return {
        "tally": tally,
        "mover": mover,
        "seconder": seconder,
        "individual": individual,
    }


def classify(text):
    """Classify one North Kingstown Town Council minutes passage, or None on drift."""
    if not isinstance(text, str) or not text.strip():
        return None
    stripped = text.strip()
    cleaned = PROCEDURAL_VOTE.sub("", stripped)
    deferred = bool(DEFERRAL.search(cleaned))
    approved = bool(APPROVAL.search(cleaned))
    if deferred and approved:
        return None
    if deferred:
        return "deferral"
    if approved:
        return "approval"
    if ANY_VOTE.search(cleaned):
        return None
    if NUMBERED.match(stripped) and NARRATIVE.search(stripped):
        return "discussion"
    return None
