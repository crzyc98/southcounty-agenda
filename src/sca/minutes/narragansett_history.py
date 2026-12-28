"""Strict reader for Narragansett council minutes in both archived layouts.

The live parser covers the layout in use since 2025 and stops when it changes.
Older minutes are narrative. Each item here stands alone, so only an item with
one readable motion and one readable result is used. Everything else is left out.
"""

import re

from sca.minutes import CONSENT

NAME = (
    r"(?:Council )?(?:Councilor|President Pro Tem|President) [A-Z][A-Za-z.'’ -]{1,30}?"
)
# Numbers alone until mid 2023, a section letter and number since then.
LABEL = r"(?:\d{1,2}\.|[A-Z]\.\d{1,2})"
ITEM = re.compile(rf"^{LABEL}\s+(?=Motion by\b|(?:A\s*)?MOTION\b)")
# 2022 to early 2025: "7. Motion by Councilor X, seconded by Councilor Y to ..."
OLD_MOTION = re.compile(
    rf"{LABEL} Motion by ({NAME}),? seconded by ({NAME}),? to (.+)", re.DOTALL
)
OLD_RESULT = re.compile(
    r"\b(?:So|Motion so) (?:(unanimously) voted\."
    r"|voted with (\d|four|three) in favor; ([^.;]{3,80}?)"
    r" (opposed|abstained|absent|recused)\.)"
)
# Since early 2025: "E.1 A MOTION TO ..." and "APPROVED (Motion – X/Second – Y; ...)"
NEW_RESULT = re.compile(
    r"(?:^| )([A-Z][A-Z, ]*ED(?: AS A FIRST READING| AS PRESENTED)?)"
    r"(?: \(\d+ ITEMS?\))? \( ?Motion ?[–-] ?([^/()]+?) ?/ ?Second ?[–-] ?([^;,()]+?)[;,]"
    r" ?Vote: ?(\d)-(\d)(?:, ([^()]+?))? ?\)"
)
PROPOSED = re.compile(rf"{LABEL} (?:A ?)?MOTION (?:TO )?(.+)", re.DOTALL)
CONSENT_COUNT = re.compile(r"\((\d+) ITEMS?\)", re.IGNORECASE)
HEADER = re.compile(
    r"^(?:Narragansett Town Hall, 25 Fifth Avenue\b.*|Town Council\b.{0,40}"
    r"|[A-Z][a-z]+ \d{1,2}, \d{4}|Book \d+,? Page \d+)$"
)
# Section headings are capitals. The clerk's template often splits off a letter.
HEADING = re.compile(r"^(?:[A-Z] ?\. ?)?[A-Z][A-Z &/,'’-]{5,}:?(?: \(continued\):?)?$")
ENDS = re.compile(r"^(?:ADJOURNMENT|O ?PEN FORUM|EXECUTIVE SESSION|PUBLIC HEARING)\b")
FIRST = {
    "approval": re.compile(
        r"(?:approve|award|adopt|accept|authorize|appoint|reappoint|confirm|grant"
        r"|ratify|waive|direct|read,? pass,? and adopt)\b",
        re.IGNORECASE,
    ),
    "first_reading": re.compile(
        r"introduce,? read,? pass,? and accept\b.*\bfirst reading\b",
        re.IGNORECASE | re.DOTALL,
    ),
    "deferral": re.compile(r"(?:continue|table|postpone)\b", re.IGNORECASE),
}
RESULTS = {
    "approval": {
        "APPROVED", "AWARDED", "ADOPTED", "ACCEPTED", "AUTHORIZED", "APPOINTED",
        "REAPPOINTED", "CONFIRMED", "GRANTED", "RATIFIED", "WAIVED", "DIRECTED",
        "READ", "PASSED",
    },
    "first_reading": {"INTRODUCED", "READ", "PASSED", "ACCEPTED"},
    "deferral": {"CONTINUED", "TABLED", "POSTPONED"},
}  # fmt: skip
# Any of these makes the recorded motion or its result ambiguous.
UNCLEAR = re.compile(
    r"\bamend(?:ed motion|ment to the motion)\b|\bmotion (?:was |is )?(?:amended"
    r"|withdrawn|failed|fails)\b|\bas amended so\b|\bmain motion\b|\bsubstitute motion\b"
    r"|\b(?:rescind|withdr[ae]w)\w*\b|\bAS AMENDED\b|\bamend (?:the|this) motion\b",
    re.IGNORECASE,
)
# Housekeeping. Nothing here tells a resident what the council decided.
ROUTINE = re.compile(
    r"(?:approve|accept|seal)\b[^.]{0,40}\bminutes\b|approve (?:the )?consent agenda\b"
    r"|continue to\b|direct the clerk\b",
    re.IGNORECASE,
)


def flat(text):
    return " ".join(text.split())


def outcome(text):
    """(yes, no, mover, seconder, notes, result words, end) of the only result."""
    old, new = list(OLD_RESULT.finditer(text)), list(NEW_RESULT.finditer(text))
    if len(old) + len(new) != 1:
        return None
    if new:
        (m,) = new
        words = set(re.findall(r"[A-Z]+ED\b|\bREAD\b", m[1]))
        return int(m[4]), int(m[5]), flat(m[2]), flat(m[3]), m[6], words, m.end()
    (m,) = old
    movers = re.findall(rf"\b[Mm]otion by ({NAME}),? seconded by ({NAME}),? to\b", text)
    if len(movers) != 1:
        return None
    mover, seconder = movers[0]
    if m[1]:
        return None, 0, mover, seconder, None, None, m.end()
    yes = {"four": 4, "three": 3}.get(m[2]) or int(m[2])
    no = len(re.findall(r",| and ", m[3])) + 1 if m[4] == "opposed" else 0
    return yes, no, mover, seconder, f"{m[3]} {m[4]}", None, m.end()


def _read(text):
    """(action, outcome) when the passage holds one clear decision."""
    if not isinstance(text, str) or not text.strip():
        return None
    own, marker, consent = text.partition(CONSENT)
    own, consent = flat(own), flat(consent)
    if UNCLEAR.search(own) or UNCLEAR.search(consent):
        return None
    if marker:
        proposed = PROPOSED.fullmatch(own)
        found = outcome(consent)
        if outcome(own) or len(re.findall(r"\bmotion\b", own, re.IGNORECASE)) != 1:
            return None
    else:
        found = outcome(own)
        proposed = OLD_MOTION.fullmatch(own) or PROPOSED.fullmatch(own)
        if found and found[6] != len(own):
            return None
        if len(re.findall(r"\bmotion ?(?:by\b|to\b|[–-])", own, re.IGNORECASE)) != (
            2 if found and found[5] else 1
        ):
            return None
    if not proposed or not found:
        return None
    if found[0] is not None and found[0] <= max(found[1], 2):
        return None
    motion = proposed[proposed.lastindex]
    if ROUTINE.match(motion):
        return None
    for action, pattern in FIRST.items():
        if pattern.match(motion):
            if not marker and found[5] and not found[5] <= RESULTS[action]:
                return None
            return action, found
    return None


def classify(text):
    """Classify one archived item, or None unless it is a single clear decision."""
    if isinstance(text, str) and re.match(r"[A-Z]\.\d+ [^\n]*\bUpdate\b", text.strip()):
        return None if re.search(r"\bMOTION\b", text, re.IGNORECASE) else "discussion"
    read = _read(text)
    return read and read[0]


def extract_vote(text):
    read = _read(text)
    if not read:
        return None
    yes, no, mover, seconder, note, words, _ = read[1]
    tally = (
        "Unanimous" if yes is None else f"{yes}-{no}" if words else f"{yes} in favor"
    )
    return {
        "tally": tally,
        "mover": mover,
        "seconder": seconder,
        "individual": [flat(note)] if note else [],
        **({"consent": True} if CONSENT in text else {}),
    }


def passages(units):
    """Yield (page, vote page, passage) for each clear decision in typed pages."""
    sections = [{"consent": False, "opening": [], "items": []}]
    current = None
    for unit in units:
        if unit.get("ocr"):
            # Text may be missing here, so nothing continues across this page.
            current = None
            sections.append({"consent": False, "opening": [], "items": []})
            continue
        for line in map(str.strip, unit["text"].splitlines()):
            if not line or HEADER.match(line):
                continue
            match = ITEM.match(line)
            if match:
                current = [(unit["page"], line)]
                sections[-1]["items"].append(current)
            elif (HEADING.match(line) or ENDS.match(line)) and not re.search(
                r"\b(?:[A-Z]+ED|READ)\b", line
            ):
                current = None
                consent = "CONSENT AGENDA" in line
                sections.append({"consent": consent, "opening": [], "items": []})
            elif current is not None:
                current.append((unit["page"], line))
            else:
                sections[-1]["opening"].append((unit["page"], line))
    for section in sections:
        opening = "\n".join(line for _, line in section["opening"])
        items = section["items"]
        shared = [i for i in items if not outcome(flat("\n".join(x for _, x in i)))]
        count = CONSENT_COUNT.search(flat(opening))
        covered = section["consent"] and count and int(count[1]) == len(shared)
        for item in items:
            text = "\n".join(line for _, line in item)
            if item in shared:
                if covered and classify(text := f"{text}\n{CONSENT}\n{opening}"):
                    yield item[0][0], section["opening"][-1][0], text
                continue
            # Later remarks belong to the meeting. A later motion could change this.
            end = _result_line(item)
            if end is None:
                continue
            rest = flat(" ".join(line for _, line in item[end + 1 :]))
            if re.search(
                r"\bmotion\b(?! by [^.]{5,120}? to (?:move|open|close|extend|recess|adjourn)\b)",
                rest,
                re.IGNORECASE,
            ):
                continue
            text = "\n".join(line for _, line in item[: end + 1])
            if classify(text):
                yield item[0][0], item[end][0], text


def _result_line(item):
    """Index of the line that completes the result, if the result ends a line."""
    for i in range(len(item)):
        if outcome(flat(" ".join(line for _, line in item[: i + 1]))):
            return i
    return None
