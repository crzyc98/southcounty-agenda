"""Minutes outcome classifier for South Kingstown Town Council."""

import re

# South Kingstown records actions with "(UNANIMOUSLY )VOTED: to <verb>" (lowercase
# "to") or "UNANIMOUSLY VOTED: that ..." and discussion-only items with
# "Discussion ensues." (often followed by "No action is taken.").
ANY_VOTE = re.compile(r"\b(?:UNANIMOUSLY\s+)?VOTED:")
DEFERRAL = re.compile(
    r"\b(?:UNANIMOUSLY\s+)?VOTED:\s+to\s+(?:continue|table|defer|postpone|refer)\b"
)
APPROVAL = re.compile(
    r"\b(?:UNANIMOUSLY\s+)?VOTED:\s+(?:to\s+"
    r"(?:approve|award|authorize|adopt|accept|grant|affirm|amend|appoint|reappoint|execute|ratify)\b"
    r"|that\b[^.]*\b(?:accepted|approved|adopted)\b)"
)
DISCUSSION = re.compile(r"\bDiscussion ensues\.")
UNANIMOUS = re.compile(r"\bUNANIMOUSLY\s+VOTED:")
TALLY = re.compile(r"\bVote:\s*(\d+-\d+)\b", re.IGNORECASE)
INDIVIDUAL = re.compile(
    r"((?:Council\s+(?:President|Vice\s+President|Member))\s+[A-Za-z.'’-]+)\s+"
    r"(votes?\s+(?:no|nay|yes|aye)|abstains?|recuses?)\b",
    re.IGNORECASE,
)


def extract_vote(text):
    """Extract vote tally and individual votes directly from South Kingstown minutes."""
    if not isinstance(text, str) or not text.strip():
        return None
    tally = "Unanimous" if UNANIMOUS.search(text) else None
    if not tally and ANY_VOTE.search(text) and (match := TALLY.search(text)):
        tally = match.group(1)
    individual = [f"{who}: {stance}" for who, stance in INDIVIDUAL.findall(text)]
    if not tally and not individual:
        return None
    return {
        "tally": tally,
        "mover": None,
        "seconder": None,
        "individual": individual,
    }


def classify(text):
    """Classify one South Kingstown Town Council minutes passage, or None on drift."""
    if not isinstance(text, str) or not text.strip():
        return None
    stripped = text.strip()
    deferred = bool(DEFERRAL.search(stripped))
    approved = bool(APPROVAL.search(stripped))
    if deferred and approved:
        return None
    if deferred:
        return "deferral"
    if approved:
        return "approval"
    if ANY_VOTE.search(stripped):
        return None
    if DISCUSSION.search(stripped):
        return "discussion"
    return None
