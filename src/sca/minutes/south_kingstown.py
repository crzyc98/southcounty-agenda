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
