"""Minutes outcome classifier for Narragansett Town Council."""

import re

# Narragansett labels items "<Letter>.<Number> ..." and records each result as an
# ALL-CAPS line followed by "(Motion – X/Second – Y; Vote: N-M, notes)". The
# result can wrap onto the next line.
MOTION = re.compile(r"\(Motion\b")
RESULT = re.compile(
    r"^([A-Z]+ED|HELD)\b(?:\s*\(\d+ ITEMS?\)|[^()])*?"
    r"\(Motion\s*[–-]\s*([^/)]+?)/Second\s*[–-]\s*([^;)]+?);"
    r"\s*Vote:\s*(\d+)-(\d+)(?:,\s*([^)]+?))?\s*\)",
    re.MULTILINE,
)
PROCEDURAL = {"OPENED", "HELD", "CLOSED", "EXTENDED"}
DEFERRED = {"CONTINUED", "TABLED", "POSTPONED", "DEFERRED"}
APPROVED = {
    "APPROVED", "ADOPTED", "ACCEPTED", "AUTHORIZED", "AWARDED", "CONFIRMED",
    "RECEIVED", "APPOINTED", "REAPPOINTED", "SCHEDULED", "GRANTED",
}  # fmt: skip
NO_VOTE = re.compile(
    r"\bDUE TO THE CONTINUATION OF [^.]+ NO VOTES WERE\s+TAKEN ON THIS ITEM\."
)
ITEM = re.compile(r"^([A-Z])\.(\d+)\s+\S")
ORG_ITEM = re.compile(r"^(?:ELECTION|SWEARING IN) OF [A-Z][A-Z &/,'’-]+$")
ELECTION_ITEM = re.compile(r"^ELECTION OF [A-Z][A-Z &/,'’-]+$", re.MULTILINE)
ROLL_CALL_BLOCK = re.compile(r"^Roll Call Vote:\s*\n(.+)$", re.MULTILINE)
ROLL_CALL_ENTRY = re.compile(
    r"([A-Z]\.\s*[A-Za-z.'’-]+(?:-[A-Za-z.'’-]+)?)\s*[–-]\s*"
    r"(Aye|Nay|No|Yes|Abstain(?:ed)?|Recuse[d]?)\b",
    re.IGNORECASE,
)
SECTION = re.compile(
    r"^(?:[A-Z]\. [A-Z][A-Z &/,'’-]+|(?:NEW|OLD|UNFINISHED) BUSINESS"
    r"|ORGANIZATIONAL ACTIONS|ADJOURNMENT"
    r"|DISCLOSURE OF EXECUTIVE SESSION VOTES.*|O ?PEN FORUM/PUBLIC COMMENT)$"
)
PAGE = re.compile(
    r"^(?:Narragansett Town Hall, 25 Fifth Avenue\b.*|Town Council Meeting Minutes"
    r"|[A-Z][a-z]+ \d{1,2}, \d{4}|Book \d+, Page \d+)$"
)
SKIP = re.compile(r"\bMINUTES\b|\bPUBLIC COMMENT\b|\bADJOURNMENT\b|\bEXECUTIVE\b")
# Ceremonies, and headings with nothing recorded under them.
EMPTY = re.compile(
    r"^(?:[A-Z]\.\d+\s+(?:Proclamation\b.*|.*[–-]\s*n/a|[^\n.–-]{1,40})"
    r"|SWEARING IN OF [A-Z][A-Z &/,'’-]+\b.*)$",
    re.DOTALL,
)
CONSENT = re.compile(r"\((\d+) ITEMS?\)")
DISCUSSION = re.compile(
    r"\b(?:Update|noted\s+the\s+following|stated\s+that|provided\s+an\s+overview|discussed)\b"
)
INDIVIDUAL = re.compile(
    r"((?:President|Councilor)\s+[A-Za-z.'’-]+(?:\s+[A-Za-z.'’-]+)?)\s+"
    r"(voted\s+(?:no|nay|aye|yes)|recused|abstained)",
    re.IGNORECASE,
)


def results(text):
    """Every substantive result, or None when a motion cannot be read."""
    found = RESULT.findall(text)
    if len(found) != len(MOTION.findall(text)):
        return None
    found = [row for row in found if row[0] not in PROCEDURAL]
    # An amendment matters only through the vote on the main motion.
    return [row for row in found if row[0] != "AMENDED"] if len(found) > 1 else found


def _election_roll_call(text):
    """Winning roll-call election vote as (yes, no, individual), or None."""
    if not ELECTION_ITEM.match(text) or MOTION.search(text):
        return None
    blocks = ROLL_CALL_BLOCK.findall(text)
    if not blocks:
        return None
    winners = []
    for block in blocks:
        parts = [part.strip() for part in block.split(",") if part.strip()]
        entries = []
        for part in parts:
            match = ROLL_CALL_ENTRY.fullmatch(part)
            if not match:
                return None
            entries.append((match.group(1), match.group(2)))
        if len(entries) < 3:
            return None
        yes = sum(1 for _, stance in entries if stance.lower() in {"aye", "yes"})
        no = sum(1 for _, stance in entries if stance.lower() in {"nay", "no"})
        other = [
            f"{who}: {stance}"
            for who, stance in entries
            if stance.lower() not in {"aye", "yes"}
        ]
        if yes > no:
            winners.append((yes, no, other))
    return winners[0] if len(winners) == 1 else None


def extract_vote(text):
    """Extract roll-call tally directly from Narragansett Town Council minutes."""
    if not isinstance(text, str):
        return None
    if election := _election_roll_call(text.strip()):
        yes, no, individual = election
        return {
            "tally": f"{yes}-{no}",
            "mover": None,
            "seconder": None,
            "individual": individual,
        }
    if not (found := results(text)):
        return None
    votes = {(int(yes), int(no), " ".join(note.split())) for *_, yes, no, note in found}
    if len(votes) > 1:
        return None
    yes, no, note = votes.pop()
    # Several motions on one item have no single mover.
    single = len(found) == 1
    individual = [f"{who}: {stance}" for who, stance in INDIVIDUAL.findall(text)]
    return {
        "tally": f"{yes}-{no}",
        "mover": " ".join(found[0][1].split()) if single else None,
        "seconder": " ".join(found[0][2].split()) if single else None,
        "individual": ([note] if note else []) + individual,
    }


def split(text):
    """Split the minutes into lettered items and give consent items their vote."""
    sections = [[[]]]  # each section is its opening lines, then its items
    skipping = True
    for line in map(str.strip, text.splitlines()):
        if not line or PAGE.match(line):
            continue
        if SECTION.match(line):
            skipping = bool(SKIP.search(line))
            sections.append([[]])
        elif not skipping:
            if ITEM.match(line) or ORG_ITEM.match(line):
                sections[-1].append([line])
            else:
                sections[-1][-1].append(line)
    items = []
    for opening, *lines in sections:
        result = "\n".join(opening)
        found = ["\n".join(item) for item in lines]
        count = CONSENT.search(result)
        waiting = [item for item in found if not MOTION.search(item)]
        # One vote covers the consent items that were not pulled out. If the count
        # differs, leave them without a result so that none is guessed.
        shared = bool(count and int(count[1]) == len(waiting))
        items += [
            f"{item}\n{result}" if shared and item in waiting else item
            for item in found
            # Opening and closing a hearing decides nothing.
            if not EMPTY.match(item)
            and not (MOTION.search(item) and results(item) == [])
        ]
    return items


def classify(text):
    """Classify one Narragansett Town Council minutes passage, or None on drift."""
    if not isinstance(text, str) or not text.strip():
        return None
    stripped = text.strip()
    found = results(stripped)
    if found is None:
        return None
    if found:
        # A motion that lost, or an unfamiliar result, is never an approval.
        if any(int(yes) <= int(no) for *_, yes, no, _ in found):
            return None
        words = {row[0] for row in found}
        if words <= DEFERRED:
            return "deferral"
        return "approval" if words <= APPROVED else None
    if NO_VOTE.search(stripped):
        return "deferral"
    if _election_roll_call(stripped):
        return "approval"
    if MOTION.search(stripped) or "NO VOTES WERE" in stripped or "MOTION" in stripped:
        return None
    if ITEM.match(stripped) and DISCUSSION.search(stripped):
        return "discussion"
    return None
