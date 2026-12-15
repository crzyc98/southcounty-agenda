"""Validate private ballots and bind them to the exact filing and screened copy."""

import json
from hashlib import sha256
from statistics import median
from urllib.parse import parse_qs, urlsplit

from sca.discovery import BOARD

MODELS = ("gpt-6.3-astra", "gemini-4-neon", "claude-fable-5-2")
THRESHOLD = 8
FLOOR = 7
QUORUM = 2
FIELDS = ("town", "body", "date", "url", "sha256", "drafter", "preview")


def subject(doc):
    state = doc.get("state") or {}
    query = parse_qs(urlsplit(state.get("source", "")).query)
    return {
        **{k: doc.get(k) for k in FIELDS},
        "clock": state.get("time"),
        "meeting_id": query.get("MeetingID", [None])[0],
        "backfill": doc.get("backfill", False),
    }


def token(entry):
    data = {k: entry.get(k) for k in (*FIELDS, "clock", "meeting_id", "backfill")}
    return sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def evaluate(entry, ballots):
    """Incomplete or stale ballots never consume a drafting attempt."""
    if not entry.get("meeting_id"):
        raise ValueError("Missing state filing ID")
    author = entry.get("drafter")
    if (
        not isinstance(author, str)
        or not author.strip()
        or author.partition("(")[0].strip().casefold() in MODELS
    ):
        raise ValueError("Panel requires a different automated model as drafter")
    if not isinstance(ballots, dict) or set(ballots) != set(MODELS):
        raise ValueError("Require one ballot each from Astra, Neon and Fable")
    expected = token(entry)
    totals, flagged, notes = {}, {}, []
    for model, vote in ballots.items():
        if not isinstance(vote, dict) or vote.get("token") != expected:
            raise ValueError("Ballot does not match this preview")
        scores = vote.get("scores")
        if (
            not isinstance(scores, list)
            or len(scores) != 5
            or any(type(s) is not int or not 0 <= s <= 2 for s in scores)
        ):
            raise ValueError("Expected five integer scores from 0 to 2")
        found = []
        if 0 in scores[:3]:
            found.append(
                f"{model}: zero for facts, meeting stage or privacy and neutrality"
            )
        totals[model] = sum(scores)
        for field, target in (("violations", found), ("notes", notes)):
            lines = vote.get(field)
            if not isinstance(lines, list) or any(
                not isinstance(x, str) or not x.strip() for x in lines
            ):
                raise ValueError(f"Invalid {field} for {model}")
            target.extend(f"{model}: {line}" for line in lines)
        if found:
            flagged[model] = found
    # One judge alone cannot block. Its objection still costs points.
    lone = len(flagged) < QUORUM
    failures = [] if lone else [x for found in flagged.values() for x in found]
    if min(totals.values()) < FLOOR or median(totals.values()) < THRESHOLD:
        failures.append(f"Below panel threshold: {totals}")
        if lone:
            failures.extend(x for found in flagged.values() for x in found)
        failures.extend(notes)
    return totals, failures


def approved(entry):
    if not entry or entry.get("violations") != [] or not entry.get("meeting_id"):
        return False
    preview = entry.get("preview")
    if (
        not isinstance(preview, dict)
        or not entry.get("sha256")
        or preview.get("source_version") != entry["sha256"]
    ):
        return False
    try:
        totals, failures = evaluate(entry, entry.get("panel"))
    except ValueError:
        return False
    return not failures and totals == entry.get("totals")


def matches(doc, reviews):
    current = subject(doc)
    for entry in reversed(reviews):
        if entry.get("meeting_id") == current["meeting_id"]:
            return approved(entry) and all(
                entry.get(k) == v for k, v in current.items()
            )
    return False


def gate(reviews, *, audit=None):
    """Launch once. Later withdrawals affect only the individual filing."""
    qualified = set()
    for entry in reviews:
        if not entry["body"].endswith(f" {BOARD}"):
            continue
        if entry.get("violations"):
            reason = "failed"
        elif not approved(entry):
            reason = "unscored_or_invalid"
        elif entry.get("backfill") is not False:
            reason = "backfill"
        else:
            reason = "qualified"
            qualified.add(entry["meeting_id"])
        if audit is not None:
            audit[reason] = audit.get(reason, 0) + 1
    return {
        "qualified": len(qualified),
        "threshold": THRESHOLD,
        "floor": FLOOR,
        "passed": bool(qualified),
    }
