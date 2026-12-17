"""Build member voting histories from verified roll-call minutes and dated rosters (#42).

Votes come straight from verified minutes parsers (never AI prose). Every vote
must match a single active dated roster without ambiguity. Draft minutes,
ambiguous names, missing rosters and incomplete tallies stay explicitly unknown.
"""

import re
from datetime import date

from sca import recaps
from sca.build.site import web_url

TITLE_PREFIX = re.compile(
    r"^(?:(?:town\s+)?council\s+(?:vice\s+)?president(?:\s+pro[- ]?tem)?|"
    r"(?:town\s+)?council\s+member|"
    r"(?:town\s+)?council(?:or|member|man|woman|person)|"
    r"(?:vice\s+)?president(?:\s+pro[- ]?tem)?|chair(?:man|woman|person)?|"
    r"member|mr\.?|ms\.?|mrs\.?|dr\.?)\s+",
    re.IGNORECASE,
)

VOTE_MAP = {
    "aye": "aye",
    "ayes": "aye",
    "yes": "aye",
    "yea": "aye",
    "for": "aye",
    "in favor": "aye",
    "voted aye": "aye",
    "voted yes": "aye",
    "voted in favor": "aye",
    "votes aye": "aye",
    "votes yes": "aye",
    "votes in favor": "aye",
    "nay": "nay",
    "nays": "nay",
    "no": "nay",
    "opposed": "nay",
    "against": "nay",
    "voted no": "nay",
    "voted nay": "nay",
    "voted against": "nay",
    "votes no": "nay",
    "votes nay": "nay",
    "votes against": "nay",
    "abstain": "abstain",
    "abstains": "abstain",
    "abstained": "abstain",
    "abstention": "abstain",
    "voted to abstain": "abstain",
    "recuse": "abstain",
    "recuses": "abstain",
    "recused": "abstain",
    "recused himself from the vote": "abstain",
    "recused herself from the vote": "abstain",
    "recused themselves from the vote": "abstain",
    "absent": "absent",
    "excused": "absent",
    "not present": "absent",
}

NOTE_VOTE = re.compile(
    r"^(?P<name>.+?)\s+(?P<stance>"
    r"votes?\s+(?:no|nay|aye|yes|against|in\s+favor)|"
    r"voted\s+(?:no|nay|aye|yes|against|in\s+favor|to\s+abstain)|"
    r"opposed|abstain(?:s|ed)?|"
    r"recus(?:es|ed)(?:\s+(?:himself|herself|themselves)\s+from\s+the\s+vote)?|"
    r"absent|excused"
    r")$",
    re.IGNORECASE,
)

NAME_SEP = re.compile(
    r"(?:,\s*and\s+|\s+and\s+|,\s+(?!(?:Jr\.?|Sr\.?|II|III|IV)\b))",
    re.IGNORECASE,
)

TALLY = re.compile(r"^(\d+)-(\d+)(?:-(\d+))?$")


def _safe_url(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return web_url(value)
    except ValueError:
        return None


def _valid_date(value):
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def _clean_name(raw):
    text = " ".join((raw or "").strip().split())
    while True:
        updated = TITLE_PREFIX.sub("", text).strip()
        if updated == text:
            break
        text = updated
    return text.rstrip(".,;:")


def _name_parts(full_name):
    cleaned = _clean_name(full_name)
    tokens = [re.sub(r"[^a-z]", "", t.lower()) for t in cleaned.split()]
    tokens = [t for t in tokens if t]
    if not tokens:
        return "", "", ""
    return tokens[0], tokens[-1], " ".join(tokens)


def match_member(raw_name, roster_members):
    """Match a name from minutes against a dated roster.

    Returns `(canonical_name, status)` where `status` is `"matched"`,
    `"ambiguous"` or `"unmatched"`.
    """
    cleaned = _clean_name(raw_name)
    if not cleaned:
        return None, "unmatched"
    raw_first, raw_last, raw_norm = _name_parts(cleaned)
    if not raw_last:
        return None, "unmatched"

    parsed = [(member, *_name_parts(member)) for member in roster_members]

    # 1. Exact full-name match (ignoring punctuation/case).
    exact = [m for m, _, _, norm in parsed if norm == raw_norm]
    if len(exact) == 1:
        return exact[0], "matched"
    if len(exact) > 1:
        return None, "ambiguous"

    # 2. First name or first initial + exact surname match.
    tokens = [t for t in re.split(r"[\s.]+", cleaned) if t]
    if len(tokens) >= 2:
        by_first_last = [
            m
            for m, first, last, _ in parsed
            if last == raw_last and (first == raw_first or first.startswith(raw_first))
        ]
        if len(by_first_last) == 1:
            return by_first_last[0], "matched"
        if len(by_first_last) > 1:
            return None, "ambiguous"
        return None, "unmatched"

    # 3. Surname-only match (allowed only when unique on the dated roster).
    by_last = [m for m, _, last, _ in parsed if last == raw_last]
    if len(by_last) == 1:
        return by_last[0], "matched"
    if len(by_last) > 1:
        return None, "ambiguous"
    return None, "unmatched"


def active_roster(rosters, body, meeting_date):
    """Return the unique dated roster covering `body` on `meeting_date`, or None."""
    day = _valid_date(meeting_date)
    if not day:
        return None
    matches = []
    for entry in rosters or []:
        if not isinstance(entry, dict) or entry.get("body") != body:
            continue
        start = _valid_date(entry.get("start"))
        end = _valid_date(entry.get("end")) if entry.get("end") else None
        if not start or day < start or (end and day > end):
            continue
        members = entry.get("members")
        if (
            isinstance(members, list)
            and members
            and all(isinstance(m, str) and m.strip() for m in members)
        ):
            matches.append(
                {
                    "town": entry.get("town") or body.removesuffix(" Town Council"),
                    "body": body,
                    "start": start,
                    "end": end,
                    "members": [m.strip() for m in members],
                }
            )
    return matches[0] if len(matches) == 1 else None


def _parse_individual(items):
    parsed = []
    seen = set()
    for entry in items or []:
        if not isinstance(entry, str):
            continue
        text = " ".join(entry.strip().split())
        if not text:
            continue
        pairs = []
        if ":" in text:
            name, _, raw_vote = text.partition(":")
            vote = VOTE_MAP.get(raw_vote.strip().lower(), "unknown")
            pairs.append((name.strip(), vote))
        elif match := NOTE_VOTE.fullmatch(text):
            vote = VOTE_MAP.get(match.group("stance").strip().lower(), "unknown")
            for part in NAME_SEP.split(match.group("name").strip()):
                if part.strip():
                    pairs.append((part.strip(), vote))
        else:
            continue
        for pair in pairs:
            key = (_clean_name(pair[0]).lower(), pair[1])
            if key not in seen:
                seen.add(key)
                parsed.append(pair)
    return parsed


def _resolve_roll_call(parsed_vote, roster_members):
    """Map one parsed roll call to per-member votes without guessing unknowns."""
    explicit = _parse_individual(parsed_vote.get("individual"))
    assigned = {}
    ambiguous = []
    unmatched = []

    for raw_name, vote in explicit:
        member, status = match_member(raw_name, roster_members)
        if status == "matched":
            # Conflicting duplicate entries for the same member become unknown.
            if member in assigned and assigned[member] != vote:
                assigned[member] = "unknown"
            else:
                assigned[member] = vote
        elif status == "ambiguous":
            ambiguous.append(raw_name)
        else:
            unmatched.append(raw_name)

    tally_match = TALLY.fullmatch((parsed_vote.get("tally") or "").strip())
    if tally_match and not ambiguous and not unmatched:
        yes = int(tally_match[1])
        no = int(tally_match[2])
        abstain_tally = int(tally_match[3]) if tally_match[3] is not None else 0
        remaining = [m for m in roster_members if m not in assigned]
        explicit_yes = sum(v == "aye" for v in assigned.values())
        explicit_no = sum(v == "nay" for v in assigned.values())
        explicit_abstain = sum(v == "abstain" for v in assigned.values())
        explicit_absent = sum(v == "absent" for v in assigned.values())

        # Assign remaining members as `aye` ONLY when the tally accounts for
        # every member on the dated roster without any unaccounted seat.
        needed_yes = yes - explicit_yes
        if (
            needed_yes == len(remaining)
            and no == explicit_no
            and abstain_tally == explicit_abstain
            and yes + no + abstain_tally + explicit_absent == len(roster_members)
            and all(v != "unknown" for v in assigned.values())
        ):
            for member in remaining:
                assigned[member] = "aye"

    # Every roster member not conclusively resolved is left explicitly unknown.
    for member in roster_members:
        assigned.setdefault(member, "unknown")

    return assigned, ambiguous, unmatched


def collect(recap_records, rosters, settings, *, gate_state=None):
    """Build member voting histories from verified final minutes and dated rosters."""
    bodies = {}
    ambiguous_names = []
    unmatched_names = []
    draft_minutes_skipped = 0
    missing_roster = 0
    unqualified_skipped = 0
    unknown_vote_count = 0

    for record in (recap_records or {}).values():
        if not isinstance(record, dict) or record.get("status") != "posted":
            continue
        source = record.get("source")
        if not isinstance(source, dict):
            continue
        body = source.get("body") or ""
        town = body.removesuffix(" Town Council")
        if not settings.get("towns", {}).get(town, {}).get("enabled"):
            continue
        if source.get("draft"):
            draft_minutes_skipped += 1
            continue
        if gate_state is not None and body not in gate_state:
            unqualified_skipped += 1
            continue
        parser_spec = recaps.FORMATS.get(body)
        if not parser_spec:
            continue
        day = _valid_date(source.get("date"))
        minutes_url = _safe_url(source.get("url"))
        if not day or not minutes_url:
            continue

        roster = active_roster(rosters, body, day)
        if not roster:
            missing_roster += 1
            continue

        draft_items = {
            item["passage"]: item
            for item in (record.get("draft") or {}).get("items", [])
            if isinstance(item, dict) and isinstance(item.get("passage"), int)
        }
        passages = source.get("passages") or []
        extractor = parser_spec[1]

        body_entry = bodies.setdefault(
            body,
            {
                "town": town,
                "body": body,
                "roster": roster,
                "members": {
                    name: {
                        "name": name,
                        "aye": 0,
                        "nay": 0,
                        "abstain": 0,
                        "absent": 0,
                        "unknown": 0,
                        "votes": [],
                    }
                    for name in roster["members"]
                },
                "meetings": set(),
            },
        )
        # Ensure members from later rosters for the same body are tracked too.
        for name in roster["members"]:
            body_entry["members"].setdefault(
                name,
                {
                    "name": name,
                    "aye": 0,
                    "nay": 0,
                    "abstain": 0,
                    "absent": 0,
                    "unknown": 0,
                    "votes": [],
                },
            )

        for idx, passage in enumerate(passages):
            parsed = extractor.extract_vote(passage)
            if not parsed or (not parsed.get("tally") and not parsed.get("individual")):
                continue
            resolved, amb, unm = _resolve_roll_call(parsed, roster["members"])
            ambiguous_names.extend(amb)
            unmatched_names.extend(unm)
            body_entry["meetings"].add(day)
            summary = (draft_items.get(idx) or {}).get(
                "summary"
            ) or f"Passage {idx + 1}"
            tally = parsed.get("tally") or "roll call"

            for member, vote in resolved.items():
                row = body_entry["members"][member]
                row[vote] += 1
                if vote == "unknown":
                    unknown_vote_count += 1
                row["votes"].append(
                    {
                        "date": day,
                        "passage": idx + 1,
                        "summary": summary,
                        "tally": tally,
                        "vote": vote,
                        "minutes_url": minutes_url,
                    }
                )

    result_bodies = []
    for body_name in sorted(bodies):
        entry = bodies[body_name]
        members = sorted(entry["members"].values(), key=lambda m: m["name"])
        for m in members:
            m["votes"].sort(key=lambda v: (v["date"], v["passage"]), reverse=True)
        result_bodies.append(
            {
                "town": entry["town"],
                "body": entry["body"],
                "meetings_count": len(entry["meetings"]),
                "members": members,
            }
        )

    return {
        "bodies": result_bodies,
        "gaps": {
            "ambiguous_names": sorted(set(ambiguous_names)),
            "unmatched_names": sorted(set(unmatched_names)),
            "draft_minutes_skipped": draft_minutes_skipped,
            "missing_roster": missing_roster,
            "unqualified_skipped": unqualified_skipped,
            "unknown_votes": unknown_vote_count,
        },
    }
