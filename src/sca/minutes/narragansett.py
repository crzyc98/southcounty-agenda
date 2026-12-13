"""Minutes outcome classifier for Narragansett Town Council."""

import re

# Narragansett prints ALL-CAPS outcome lines followed by "(Motion – X/Second – Y;
# Vote: N-M)" and labels agenda items as "<Letter>.<Number> ...".
ROLL_CALL = r"\(Motion\s*[–-]\s*[^/)\n]+/Second\s*[–-]\s*[^;)\n]+;\s*Vote:\s*\d+-\d+\)"
ANY_ROLL_CALL = re.compile(ROLL_CALL)
ITEM_PREFIX = re.compile(r"^[A-Z]\.\d+\s+\S")
DEFERRAL = re.compile(
    rf"\b(?:CONTINUED|TABLED|POSTPONED|DEFERRED)\b[^\n]*{ROLL_CALL}"
    r"|\bDUE TO THE CONTINUATION OF [^\n]+ NO VOTES WERE TAKEN ON THIS ITEM\."
)
APPROVAL = re.compile(
    r"\b(?:APPROVED|ADOPTED|ACCEPTED|AUTHORIZED|AWARDED|CONFIRMED|RECEIVED"
    r"|APPOINTED|REAPPOINTED)\b"
    r"(?:\s+(?:AS PRESENTED|AND AUTHORIZED|AND PLACED ON FILE))?"
    rf"[^\n]*{ROLL_CALL}"
)
DISCUSSION = re.compile(
    r"\b(?:Update|noted\s+the\s+following|stated\s+that|provided\s+an\s+overview|discussed)\b"
)
ROLL_CALL_PARTS = re.compile(
    r"\(Motion\s*[–-]\s*([^/)\n]+?)/Second\s*[–-]\s*([^;)\n]+?);\s*Vote:\s*(\d+-\d+)\)"
)
INDIVIDUAL = re.compile(
    r"((?:President|Councilor)\s+[A-Za-z.'’-]+(?:\s+[A-Za-z.'’-]+)?)\s+"
    r"(voted\s+(?:no|nay|aye|yes)|recused|abstained)",
    re.IGNORECASE,
)


def extract_vote(text):
    """Extract roll-call tally directly from Narragansett Town Council minutes."""
    if not isinstance(text, str) or not text.strip():
        return None
    matches = ROLL_CALL_PARTS.findall(text)
    if not matches:
        return None
    mover, seconder, tally = matches[-1]
    individual = [f"{who}: {stance}" for who, stance in INDIVIDUAL.findall(text)]
    return {
        "tally": tally.strip(),
        "mover": mover.strip(),
        "seconder": seconder.strip(),
        "individual": individual,
    }


def classify(text):
    """Classify one Narragansett Town Council minutes passage, or None on drift."""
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
    if ANY_ROLL_CALL.search(stripped) or "NO VOTES WERE TAKEN" in stripped:
        return None
    if ITEM_PREFIX.match(stripped) and DISCUSSION.search(stripped):
        return "discussion"
    return None
