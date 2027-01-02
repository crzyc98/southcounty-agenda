"""Private, per-format qualification and independent minutes review (#30)."""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from sca.build.site import filing_id
from sca.daily import independent, load, save
from sca.editorial import (
    BOARD_IDENTIFIER,
    CAPPED,
    LIMIT,
    MARKUP,
    OUTCOME,
    SENSITIVE,
    sensitive_item,
)
from sca.minutes import (
    CONSENT,
    IMAGE,
    narragansett,
    narragansett_history,
    north_kingstown,
    south_kingstown,
    south_kingstown_history,
    typed,
)

CASES = {"discussion", "deferral", "approval"}
ACTIONS = CASES | {"first_reading", "no_objection"}
PUBLIC_COMMENT = re.compile(r"^\d+\.\W*public comment", re.IGNORECASE)
TITLES = {"President", "Councilor", "Councilwoman", "Councilman", "Mr", "Mrs", "Ms"}
# Recap lines are scanned on a phone, so they are shorter than preview lines.
RECAP_LIMIT = 160
# The heading already says the council acted, so a line leads with its subject.
OPENING = re.compile(
    r"^\s*(?:Councilors|Council members|The council(?! (?:president|vice president)))\b",
    re.IGNORECASE,
)
# Clerk's terms with a plain equivalent a resident would use.
JARGON = re.compile(
    r"\b(?:victual+ing|revetment|sole[- ]source|construction manager at risk|"
    r"lease[- ]purchase|outfall)\b",
    re.IGNORECASE,
)
FIXTURES = Path("tests/fixtures/minutes")
STATE = Path("pilot/recap-gate.json")
CAPTION_VOTE = re.compile(
    r"[$]|\b\d+\s*(?:[-–—]|to)\s*\d+\b|\b(?:unanimous(?:ly)?|votes?|voted|"
    r"ayes?|nays?|abstained|recused|motion|dollars?|USD)\b",
    re.IGNORECASE,
)
MINUTES_INDEX = {
    "North Kingstown": "https://www.northkingstownri.gov/AgendaCenter/Town-Council-16/",
    "Narragansett": "https://opengov.sos.ri.gov/OpenMeetingsPublic/OpenMeetingDashboard?subtopmenuId=201&EntityID=2104",
    "South Kingstown": "https://southkingstownri.portal.civicclerk.com/",
    "Charlestown": "https://charlestownri.iqm2.com/Citizens/default.aspx",
    "Westerly": "https://clerkshq.com/Westerly-RI",
}
# Where a town posts the overview that a minutes recap may cite.
OVERVIEW_HOSTS = {"www.northkingstownri.gov"}
ACTION_LABELS = {
    "approval": "Approved",
    "deferral": "Deferred",
    "discussion": "Discussed",
    "first_reading": "First reading",
    "no_objection": "No objection filed",
}
LABEL = "AI recap · verified against posted minutes · may contain errors"
DRAFT_LABEL = (
    "AI recap · checked against draft minutes the council has not yet approved"
    " · may change · may contain errors"
)
CONSENT_VOTE = "Voted on with the consent agenda"
# Key, heading, and the actions it holds. The key names the anchor and colour.
GROUPS = (
    ("decided", "Decided", {"approval", "no_objection"}),
    ("later", "Postponed or not final yet", {"deferral", "first_reading"}),
    ("talk", "Discussed, no vote", {"discussion"}),
)
# Register a body only with its own parser and three source-backed controls.
FORMATS = {
    "North Kingstown Town Council": ("north_kingstown_council", north_kingstown),
    "Narragansett Town Council": ("narragansett_council", narragansett),
    "South Kingstown Town Council": ("south_kingstown_council", south_kingstown),
}
# Older layouts, for the archive only. Live collection never uses these.
HISTORY_FORMATS = {
    "Historical Narragansett Town Council": (
        "narragansett_history",
        narragansett_history,
    ),
    "Historical South Kingstown Town Council": (
        "south_kingstown_history",
        south_kingstown_history,
    ),
}


def layout(body):
    """The controls name and parser registered for a live or archived layout."""
    return FORMATS.get(body) or HISTORY_FORMATS[body]


def digest(value):
    return sha256(
        json.dumps(value, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def signature(body):
    """Re-run the controls and bind qualification to both parser and examples."""
    name, module = layout(body)
    cases = load(FIXTURES / f"{name}.json", {})
    if set(cases) != CASES or any(
        module.classify(text) != label for label, text in cases.items()
    ):
        raise ValueError("Minutes controls failed")
    return digest([body, name, cases, Path(module.__file__).read_text()])


def qualify(state, body):
    """Requalification deliberately discards every old approval for this format."""
    state.pop(body, None)
    state[body] = {
        "signature": signature(body),
        "generation": uuid4().hex,
        "reviews": {},
    }


def sensitive_passage(body, text):
    """Check the title, the motion and what the clerk typed about the item.

    Resolution clauses cite many unrelated subjects, and so do slides pasted
    into a report, so neither is checked. The bare word personnel counts in a
    title or motion only: reports use it for staff in general.
    """
    own = typed(re.split(r"\bWHEREAS\b", text)[0]).partition(CONSENT)[0]
    lines = own.splitlines()
    formal = lines[:2] + [
        line
        for line in lines[2:]
        if re.search(r"\bvoted\b|\bmotion\b", line, re.IGNORECASE)
    ]
    if sensitive_item(body, "\n".join(formal)):
        return True
    return any(
        not match[0].lower().startswith("personnel")
        for match in SENSITIVE.finditer(own)
    )


def named(body, passage, summary):
    """A public comment speaker named in the summary, if any."""
    parser = layout(body)[1]
    if not PUBLIC_COMMENT.match(passage) or not hasattr(parser, "speakers"):
        return None
    for name in parser.speakers(passage):
        for word in set(name.replace(".", "").split()) - TITLES:
            if len(word) > 2 and re.search(rf"\b{re.escape(word)}\b", summary):
                return word
    return None


def image_only_numbers(passage, summary):
    """Numbers in the summary that only OCR text supports. OCR misreads digits."""
    if IMAGE.strip() not in passage:
        return []
    clerk = typed(passage)
    return [n for n in re.findall(r"\d[\d,.]*\d|\d", summary) if n not in clerk]


def claims(body, passages, draft, overview=None):
    if (
        set(draft) != {"drafter", "items"}
        or not isinstance(draft["drafter"], str)
        or not draft["drafter"].strip()
    ):
        raise ValueError("Missing drafter or unexpected draft fields")
    if not isinstance(draft["items"], list) or not draft["items"]:
        raise ValueError("No claims")
    result = []
    seen = set()
    for item in draft["items"]:
        if set(item) - {
            "passage",
            "action",
            "amount",
            "proposed_amount",
            "approved_amount",
            "capped_amount",
            "vote",
            "summary",
            "overview",
        }:
            raise ValueError("Unexpected claim")
        index = item["passage"]
        if type(index) is not int or not 0 <= index < len(passages) or index in seen:
            raise ValueError("Invalid or repeated citation")
        seen.add(index)
        text = passages[index]
        if sensitive_passage(body, text) or item["action"] != layout(body)[1].classify(
            text
        ):
            raise ValueError("Unsupported outcome")
        if "approved_amount" in item and item["action"] != "approval":
            raise ValueError("Approved amount requires an approval action")
        if "capped_amount" in item:
            # A ceiling is shown as "up to", so the minutes must word it as one.
            cap = item["capped_amount"]
            at = typed(text).find(cap) if isinstance(cap, str) and cap else -1
            if (
                item["action"] != "approval"
                or "approved_amount" in item
                or at < 0
                or not CAPPED.search(typed(text)[max(0, at - 140) : at])
            ):
                raise ValueError("A capped amount needs an approved ceiling")
        if "overview" in item:
            # The town's own account may explain what a decision does. The
            # action, amounts and vote still come from the minutes passage.
            support = item["overview"]
            paragraphs = overview["passages"] if overview else []
            if type(support) is not int or not 0 <= support < len(paragraphs):
                raise ValueError("Invalid overview citation")
            if not item.get("summary"):
                raise ValueError("An overview citation needs a summary")
            if sensitive_item(body, paragraphs[support]):
                raise ValueError("Unsupported overview paragraph")
            result.append({"passage": index, "field": "overview", "value": support})
        if "summary" in item:
            summary = item["summary"]
            if (
                not isinstance(summary, str)
                or not summary.strip()
                or len(" ".join(summary.split())) > RECAP_LIMIT
                or MARKUP.search(summary)
                or CAPTION_VOTE.search(summary)
                or (item["action"] != "approval" and OUTCOME.search(summary))
                or sensitive_item(body, summary)
                or (
                    not body.endswith(" Town Council")
                    and BOARD_IDENTIFIER.search(summary)
                )
            ):
                raise ValueError("Invalid recap summary")
            if OPENING.search(summary):
                raise ValueError("Start a summary with its subject, not the council")
            if term := JARGON.search(summary):
                raise ValueError(f"Use a plain word instead of: {term.group()}")
            if PUBLIC_COMMENT.match(text) and BOARD_IDENTIFIER.search(summary):
                raise ValueError("A public comment summary gives no addresses")
            if word := named(body, text, summary):
                raise ValueError(f"A public comment summary names no speaker: {word}")
            if numbers := image_only_numbers(text, summary):
                raise ValueError(
                    f"Numbers read only from an image are not used: {numbers[0]}"
                )
            result.append(
                {
                    "passage": index,
                    "field": "summary",
                    "value": " ".join(summary.split()),
                }
            )
        for field in (
            "action",
            "amount",
            "proposed_amount",
            "approved_amount",
            "capped_amount",
            "vote",
        ):
            if field not in item:
                continue
            value = item[field]
            if field != "action":
                # Bind each quoted value to its own complete passage. Don't match
                # a smaller amount or tally inside a larger one.
                if (
                    not isinstance(value, str)
                    or not value.strip()
                    or not re.search(
                        rf"(?<![\w$.,-]){re.escape(value)}(?!\w|[.,-]\d)",
                        typed(text),
                    )
                ):
                    raise ValueError("Uncited amount or vote")
                if field in {
                    "amount",
                    "proposed_amount",
                    "approved_amount",
                    "capped_amount",
                } and not re.fullmatch(
                    r"\$(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{2})?", value
                ):
                    raise ValueError("Invalid amount")
            result.append({"passage": index, "field": field, "value": value})
        # Verify exactly the tally, officers and individual votes that readers see,
        # including when the drafter supplied no vote field.
        if item["action"] != "discussion":
            vote = format_vote(layout(body)[1].extract_vote(text))
            if vote:
                result.append({"passage": index, "field": "parsed_vote", "value": vote})
    return result


def evaluate(state, source, draft, review=None):
    """Return a private review packet and only release unanimously checked facts.

    The collector supplies complete decision passages independently of the
    drafter. Even an unselected passage with unfamiliar layout revokes this
    format. A new source version always requires fresh review.
    """
    body = source.get("body")
    if body not in FORMATS | HISTORY_FORMATS or body not in state:
        return None, []
    entry = state[body]
    try:
        passages = source["passages"]
        if (
            entry["signature"] != signature(body)
            or not isinstance(passages, list)
            or not passages
            or any(layout(body)[1].classify(text) not in ACTIONS for text in passages)
        ):
            raise ValueError("Minutes format changed")
    except (KeyError, TypeError, ValueError, OSError, AttributeError):
        state.pop(body)
        return None, []
    try:
        facts = claims(body, passages, draft, source.get("overview"))
    except (KeyError, TypeError, ValueError):
        return None, []
    key = digest([entry["generation"], source, draft, facts])
    packet = {"id": key, "source": source, "drafter": draft["drafter"], "claims": facts}
    if review is None:
        review = entry["reviews"].get(key)
    if not isinstance(review, dict) or review.get("id") != key:
        return packet, []
    judge = review.get("reviewer")
    if not isinstance(judge, str) or not independent(draft["drafter"], judge):
        return packet, []
    checks = review.get("checks")
    if not isinstance(checks, list):
        return packet, []
    if any(
        isinstance(check, dict) and check.get("confirmed") is False for check in checks
    ):
        # Withhold this recap. Other meetings keep their own confirmed reviews.
        entry["reviews"].pop(key, None)
        return None, []
    if checks != [dict(fact, confirmed=True) for fact in facts] or any(
        check["confirmed"] is not True for check in checks
    ):
        return packet, []
    entry["reviews"][key] = review
    return packet, facts


def matches_session(doc, candidate, meeting_id):
    if candidate.get("body") != doc["body"] or candidate.get("date") != doc["date"]:
        return False
    state = doc.get("state") or {}
    clock = state.get("time") or doc.get("time")
    if candidate.get("time") and candidate["time"] != clock:
        return False
    filing = filing_id(state.get("source"))
    if filing and meeting_id and str(meeting_id) != filing:
        return False
    expected = filing or meeting_id
    if expected:
        return str(candidate.get("meeting_id") or "") == str(expected)
    return bool(
        not candidate.get("meeting_id") and clock and candidate.get("time") == clock
    )


def trusted_url(value, hosts):
    if not isinstance(value, str) or re.search(r"[\s\\]", value):
        return False
    try:
        url = urlsplit(value)
    except ValueError:
        return False
    return url.scheme == "https" and url.netloc in hosts and bool(url.path.strip("/"))


def verified_captions(record, body):
    """Allow verified captions to support discussion notes only, never outcomes."""
    captions = record.get("captions")
    if not isinstance(captions, dict) or captions.get("verified") is not True:
        return None
    url = captions.get("url")
    if not trusted_url(url, {"www.youtube.com", "youtube.com", "youtu.be"}):
        return None
    raw_notes = captions.get("notes")
    if not isinstance(raw_notes, list) or not raw_notes:
        return None
    notes = []
    for entry in raw_notes:
        if not isinstance(entry, dict) or set(entry) != {"line", "evidence"}:
            return None
        if not all(isinstance(value, str) for value in entry.values()):
            return None
        line = " ".join(entry["line"].split())
        evidence = " ".join(entry["evidence"].split())
        if (
            not line
            or not evidence
            or len(line) > LIMIT
            or not re.fullmatch(
                r"(?:Members|Councilors|The council) discussed "
                + re.escape(evidence)
                + r"\.?",
                line,
            )
            or re.search(
                r"\b(?:deferred|continued|postponed|tabled|authorized|spent|funded|agreed|accepted|referred|granted|extended|delayed|approved|selected)\b",
                line,
                re.IGNORECASE,
            )
            or MARKUP.search(line)
            or OUTCOME.search(line)
            or CAPTION_VOTE.search(line)
            or sensitive_item(body, line)
            or sensitive_item(body, evidence)
            or (
                not body.endswith(" Town Council")
                and (BOARD_IDENTIFIER.search(line) or BOARD_IDENTIFIER.search(evidence))
            )
        ):
            return None
        notes.append(line)
    return {"url": url, "notes": notes}


def format_vote(parsed):
    """Format a parser-extracted vote record for display."""
    if not parsed:
        return None
    parts = []
    if parsed.get("consent"):
        parts.append(CONSENT_VOTE)
    if parsed.get("tally"):
        parts.append(parsed["tally"])
    if parsed.get("mover") and parsed.get("seconder"):
        parts.append(f"Motion: {parsed['mover']} / Second: {parsed['seconder']}")
    if parsed.get("individual"):
        parts.append("; ".join(parsed["individual"]))
    return " · ".join(parts) or None


def grouped(items):
    """Sort recap items under plain headings, keeping the drafted order in each."""
    consent = [
        item
        for item in items
        if item["action"] in GROUPS[0][2]
        and (item["vote"] or "").startswith(CONSENT_VOTE)
    ]
    groups = [
        {
            "key": key,
            "title": title,
            "note": None,
            "items": [
                item
                for item in items
                if item["action"] in actions and item not in consent
            ],
        }
        for key, title, actions in GROUPS
    ]
    shared = {item["vote"] for item in consent}
    note = None
    if len(shared) == 1:
        # One motion carried them all, so say it once instead of under each item.
        note = shared.pop().removeprefix(CONSENT_VOTE).removeprefix(" · ") or None
        consent = [{**item, "vote": None} for item in consent]
    groups.insert(
        1,
        {
            "key": "consent",
            "title": "Passed together on the consent agenda",
            "note": note,
            "items": consent,
        },
    )
    return [group for group in groups if group["items"]]


def index_only(town):
    if url := MINUTES_INDEX.get(town):
        return {"status": "index_only", "index_url": url, "captions": None}
    return None


def public_recap(doc, record, gate_state, *, meeting_id=None):
    """Build a public recap block without ever rewriting the original preview."""
    if not isinstance(record, dict):
        return None
    town = doc["town"]
    fallback = index_only(town)
    if not fallback:
        return None
    index_url = fallback["index_url"]
    body = doc["body"]
    check = record.get("check")
    if (
        body != f"{town} Town Council"
        or body not in FORMATS
        or body not in gate_state
        or not isinstance(check, dict)
        or check.get("ok") is not True
        or not matches_session(doc, check, meeting_id)
    ):
        return fallback
    try:
        if gate_state[body]["signature"] != signature(body):
            raise ValueError("Changed minutes format")
    except (KeyError, TypeError, ValueError, OSError):
        gate_state.pop(body)
        return fallback

    captions = verified_captions(record, body)
    source = record.get("source")
    if record.get("status") == "pending":
        if source is not None:
            return fallback
        return {"status": "pending", "index_url": index_url, "captions": captions}

    draft = record.get("draft")
    hosts = {"opengov.sos.ri.gov", urlsplit(index_url).hostname}
    if town == "South Kingstown":
        hosts.add("southkingstownri.api.civicclerk.com")
    if (
        record.get("status", "posted") != "posted"
        or not isinstance(source, dict)
        or not isinstance(draft, dict)
        or not matches_session(doc, source, meeting_id)
        or not trusted_url(source.get("url"), hosts)
    ):
        return fallback
    minutes_url = source["url"]
    overview = source.get("overview")
    if overview and not trusted_url(overview.get("url"), OVERVIEW_HOSTS):
        return fallback
    _, verified = evaluate(gate_state, source, draft, record.get("review"))
    if not verified:
        return fallback

    votes = {
        fact["passage"]: fact["value"]
        for fact in verified
        if fact["field"] == "parsed_vote"
    }
    items = []
    for item in draft["items"]:
        action = item["action"]
        items.append(
            {
                "passage": item["passage"],
                "action": action,
                "action_label": ACTION_LABELS[action],
                "summary": " ".join(item["summary"].split())
                if item.get("summary")
                else None,
                "proposed_amount": item.get("proposed_amount"),
                "approved_amount": item.get("approved_amount"),
                "capped_amount": item.get("capped_amount"),
                "vote": votes.get(item["passage"]),
                "minutes_url": minutes_url,
                "overview_url": overview["url"] if "overview" in item else None,
            }
        )
    return {
        "status": "verified",
        "index_url": index_url,
        "minutes_url": minutes_url,
        "items": items,
        "groups": grouped(items),
        "others": len(source["passages"]) - len(items) + source.get("others", 0),
        "captions": captions,
        "draft_minutes": source.get("draft") is True,
        "label": DRAFT_LABEL if source.get("draft") is True else LABEL,
    }


def stage(state, filing, record):
    """Replace one saved result, withdrawing stale copy on a failed check."""
    root = STATE.parent
    documents = load(root / "state.json", {"documents": {}})["documents"]
    matches = [
        doc
        for doc in documents.values()
        if filing_id((doc.get("state") or {}).get("source")) == filing
    ]
    if not matches:
        raise ValueError("Unknown filing")
    path = root / "recaps.json"
    records = load(path, {})
    result = None
    if len(matches) == 1:
        result = public_recap(matches[0], record, state, meeting_id=filing)
    status = result["status"] if result else "index_only"
    early = records.get(filing, {}).get("early")
    # Never save rejected minutes, private evidence or third-party redirects.
    if status == "index_only":
        records[filing] = {"check": {"ok": False}}
    else:
        saved = {"status": status, "check": record["check"]}
        if result["captions"]:
            saved["captions"] = record["captions"]
        if status == "verified":
            saved.update(
                status="posted", source=record["source"], draft=record["draft"]
            )
        records[filing] = saved
    if early and status != "verified":
        records[filing]["early"] = early
    save(STATE, state)
    save(path, records)
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("qualify").add_argument(
        "body", choices=sorted(FORMATS | HISTORY_FORMATS)
    )
    check = commands.add_parser("check")
    check.add_argument("source", type=Path)
    check.add_argument("draft", type=Path)
    check.add_argument("--review", type=Path)
    staging = commands.add_parser("stage")
    staging.add_argument("filing")
    staging.add_argument("record", type=Path)
    commands.add_parser("packet").add_argument("filing")
    publish = commands.add_parser("publish")
    publish.add_argument("filing")
    publish.add_argument("--review", type=Path, required=True)
    args = parser.parse_args()
    state = load(STATE, {})
    if args.command in ("packet", "publish"):
        root = STATE.parent
        source = load(root / "minutes" / f"{args.filing}.json", {})["source"]
        draft = load(root / "recap-drafts" / f"{args.filing}.json", {})
        if args.command == "packet":
            if source["body"] not in state:
                raise SystemExit(f"Qualify {source['body']} first")
            # Raises the reason a draft is refused, for the drafter to fix.
            claims(source["body"], source["passages"], draft, source.get("overview"))
            packet, _ = evaluate(state, source, draft)
            print(json.dumps(packet, ensure_ascii=False, indent=2))
            return
        session = ("body", "date", "time", "meeting_id")
        status = stage(
            state,
            args.filing,
            {
                "status": "posted",
                "check": {"ok": True, **{k: source[k] for k in session}},
                "source": source,
                "draft": draft,
                "review": json.loads(args.review.read_text()),
            },
        )
        if status != "verified":
            raise SystemExit("Not published. The reviewer did not confirm every claim.")
        path = root / "recap-queue.json"
        save(path, [r for r in load(path, []) if r["filing"] != args.filing])
        print("Recap verified and staged")
    elif args.command == "stage":
        print(stage(state, args.filing, json.loads(args.record.read_text())))
    elif args.command == "qualify":
        try:
            qualify(state, args.body)
        finally:
            save(STATE, state)
        print(f"Qualified {args.body}. New reviews required.")
    else:
        source = json.loads(args.source.read_text())
        draft = json.loads(args.draft.read_text())
        review = json.loads(args.review.read_text()) if args.review else None
        packet, verified = evaluate(state, source, draft, review)
        save(STATE, state)
        print(json.dumps({"packet": packet, "verified": verified}))


if __name__ == "__main__":
    main()
