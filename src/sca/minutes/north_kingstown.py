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
