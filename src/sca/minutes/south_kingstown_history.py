"""Strict reader for archived South Kingstown council minutes.

The clerk has written "UNANIMOUSLY VOTED: to ..." since at least 2022. The live
parser needs a whole meeting to match. Here each lettered item stands alone, so
only an item with one readable decision is used. Everything else is left out.
"""

import re

VOTE = re.compile(r"\b(UNANIMOUSLY\s+)?VOTED:\s+")
# Running the meeting. These can sit beside the one real decision.
PROCEDURAL = re.compile(
    r"\b(?:UNANIMOUSLY\s+)?VOTED:\s+to\s+(?:(?:open|close)\s+the\s+Public\s+Hearing"
    r"|(?:continue|extend)\s+(?:the\s+meeting\s+)?(?:past|beyond)|adjourn|recess"
    r"|reconvene|convene)\b[^\n]*"
)
LABEL = re.compile(r"^(?:\(CA\)\s*)?(?:\d{1,2}\s?)?[A-Z]{1,2}\.\s+\S")
SECTION = re.compile(
    r"^\d{1,2}\.\s+(?:[A-Z]\.\s+)?(?:[A-Z][A-Z &/,'’–-]{3,}|[A-Z][a-z]+(?: (?:[A-Z][a-z]+|of|and|the|to|for|from|&))*)$"
)
PAGE = re.compile(
    r"^(?:[A-Z ]*\bSESSION|[A-Z]+ \d{1,2}, \d{4}|\d{1,3}|Page \d+(?: of \d+)?)$"
)
# Another item, or the end of a session, begins here.
BREAK = re.compile(
    r"\b(?:is|are) (?:brought|taken) (?:forward|out of order|back)\b"
    r"|^Notice having been duly given\b|^Convened? (?:to|in)\b|^Susan M\. Flynn\b"
    r"|^(?:UNANIMOUSLY )?VOTED: to (?:adjourn|recess|reconvene|convene|seal)\b"
    r"|^At a [A-Z ]*SESSION\b"
)
DISSENT = re.compile(
    r"((?:Council\s+(?:President|Vice\s+President|Member)|Council(?:wo)?man|Councilor"
    r"|(?:Vice\s+)?President)\s+[A-Z][A-Za-z.'’-]+)\s+(votes?\s+(?:no|nay|against)"
    r"|abstains?|recuses?)\b"
)
STANCE = re.compile(
    r"\b(?:votes?\s+(?:no|nay|against)|abstain|recuse|opposed)", re.IGNORECASE
)
UNCLEAR = re.compile(
    r"\b(?:motion|vote)\s+(?:is\s+|was\s+)?(?:fails?|failed|withdrawn|amended|dies)\b"
    r"|\bdoes not carry\b|\bamend(?:s|ed)? (?:the|his|her|their) motion\b"
    r"|\bamendment to the motion\b|\btie vote\b|\brescind|\breconsider"
    r"|\bwithdraws? (?:the|his|her) (?:motion|second)\b",
    re.IGNORECASE,
)
ACTIONS = {
    "deferral": re.compile(r"to\s+(?:continue|table|defer|postpone)\b"),
    "approval": re.compile(
        r"to\s+(?:approve|award|authorize|adopt|accept|grant|affirm|amend|execute"
        r"|ratify|establish|support|endorse|create|extend|direct|request|renew"
        r"|increase)\b"
        r"|that\b[^.]*?\b(?:is|are|be)\s+(?:hereby\s+)?(?:approved|adopted|authorized"
        r"|awarded|granted)\b"
    ),
}


def next_label(line):
    """The label that would follow this item, to spot two items run together."""
    letter = re.match(r"(?:\(CA\)\s*)?(?:\d{1,2}\s?)?([A-Y])\.", line)
    return letter and re.compile(rf"(?:\(CA\)\s*)?{chr(ord(letter[1]) + 1)}\.\s+\S")


def flat(text):
    return " ".join(text.split())


def _read(text):
    """(action, unanimous, dissent) when the passage holds one clear decision."""
    if not isinstance(text, str):
        return None
    body = PROCEDURAL.sub("", text)
    votes = list(VOTE.finditer(body))
    if len(votes) != 1 or re.search(r"\bVOTED\b(?!:)", body) or UNCLEAR.search(body):
        return None
    (vote,) = votes
    motion = body[vote.end() :]
    after = flat(motion)
    dissent = [f"{flat(who)}: {flat(how)}" for who, how in DISSENT.findall(after)]
    stances = len(STANCE.findall(after))
    # Every stance must be read, and only a divided vote may have one.
    if stances != len(dissent) or bool(vote[1]) == any(
        "vote" in how for _, how in DISSENT.findall(after)
    ):
        return None
    if not vote[1] and not dissent:
        return None
    for action, pattern in ACTIONS.items():
        if pattern.match(motion):
            return action, bool(vote[1]), dissent
    return None


def classify(text):
    """Classify one archived item, or None unless it is a single clear decision."""
    if not isinstance(text, str):
        return None
    if not re.search(r"\bVOTED\b|\bmotion\b", text, re.IGNORECASE):
        return "discussion" if "Discussion ensues" in flat(text) else None
    read = _read(text)
    return read and read[0]


def extract_vote(text):
    read = _read(text)
    if not read:
        return None
    _, unanimous, dissent = read
    return {
        "tally": "Unanimous" if unanimous else None,
        "mover": None,
        "seconder": None,
        "individual": dissent,
    }


def passages(units):
    """Yield (page, vote page, passage) for each clear decision in typed pages."""
    items, current, last = [], None, "."
    for unit in units:
        if unit.get("ocr"):
            # Text may be missing here, so nothing continues across this page.
            current = None
            continue
        for line in map(str.strip, unit["text"].splitlines()):
            if not line or PAGE.match(line):
                continue
            if SECTION.match(line) or BREAK.search(line):
                current = None
            # A letter after a colon or mid-sentence is a list inside the item.
            elif LABEL.match(line) and (current is None or last[-1] in '.”")'):
                current = [(unit["page"], line)]
                items.append(current)
            elif current is not None:
                current.append((unit["page"], line))
            last = line
    for item in items:
        text = "\n".join(line for _, line in item)
        if text.rstrip()[-1] not in '.”")' or classify(text) not in ACTIONS:
            continue
        following = next_label(item[0][1])
        if following and any(following.match(line) for _, line in item[1:]):
            continue
        vote = next(
            page
            for page, line in reversed(item)
            if "VOTED:" in line and not PROCEDURAL.search(line)
        )
        yield item[0][0], vote, text
