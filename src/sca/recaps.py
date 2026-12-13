"""Private, per-format qualification and independent minutes review (#30)."""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from sca.build.site import web_url
from sca.daily import independent, load, save
from sca.editorial import BOARD_IDENTIFIER, LIMIT, MARKUP, OUTCOME, sensitive_item
from sca.minutes import narragansett, north_kingstown, south_kingstown

CASES = {"discussion", "deferral", "approval"}
FIXTURES = Path("tests/fixtures/minutes")
STATE = Path("pilot/recap-gate.json")
CAPTION_VOTE = re.compile(
    r"\b\d+-\d+\b|\b(?:unanimous(?:ly)?|motion\s+carried|motion\s+failed)\b",
    re.IGNORECASE,
)
MINUTES_INDEX = {
    "North Kingstown": "https://www.northkingstownri.gov/AgendaCenter/Town-Council-16/",
    "Narragansett": "https://opengov.sos.ri.gov/OpenMeetingsPublic/OpenMeetingDashboard?subtopmenuId=201&EntityID=2104",
    "South Kingstown": "https://southkingstownri.portal.civicclerk.com/",
    "Charlestown": "https://charlestownri.iqm2.com/Citizens/default.aspx",
    "Westerly": "https://clerkshq.com/Westerly-RI",
}
ACTION_LABELS = {
    "approval": "Approved",
    "deferral": "Deferred",
    "discussion": "Discussed",
}
# Register a body only with its own parser and three source-backed controls.
FORMATS = {
    "North Kingstown Town Council": ("north_kingstown_council", north_kingstown),
    "Narragansett Town Council": ("narragansett_council", narragansett),
    "South Kingstown Town Council": ("south_kingstown_council", south_kingstown),
}


def digest(value):
    return sha256(
        json.dumps(value, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def signature(body):
    """Re-run the controls and bind qualification to both parser and examples."""
    name, module = FORMATS[body]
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


def claims(body, passages, draft):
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
            "vote",
            "summary",
        }:
            raise ValueError("Unexpected claim")
        index = item["passage"]
        if type(index) is not int or not 0 <= index < len(passages) or index in seen:
            raise ValueError("Invalid or repeated citation")
        seen.add(index)
        text = passages[index]
        if sensitive_item(body, text) or item["action"] != FORMATS[body][1].classify(
            text
        ):
            raise ValueError("Unsupported outcome")
        if "approved_amount" in item and item["action"] != "approval":
            raise ValueError("Approved amount requires an approval action")
        if "summary" in item:
            summary = item["summary"]
            if (
                not isinstance(summary, str)
                or not summary.strip()
                or len(" ".join(summary.split())) > LIMIT
                or MARKUP.search(summary)
                or sensitive_item(body, summary)
                or (
                    not body.endswith(" Town Council")
                    and BOARD_IDENTIFIER.search(summary)
                )
            ):
                raise ValueError("Invalid recap summary")
        for field in ("action", "amount", "proposed_amount", "approved_amount", "vote"):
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
                        rf"(?<![\w$.,-]){re.escape(value)}(?!\w|[.,-]\d)", text
                    )
                ):
                    raise ValueError("Uncited amount or vote")
                if field in {
                    "amount",
                    "proposed_amount",
                    "approved_amount",
                } and not re.fullmatch(
                    r"\$(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{2})?", value
                ):
                    raise ValueError("Invalid amount")
            result.append({"passage": index, "field": field, "value": value})
    return result


def evaluate(state, source, draft, review=None):
    """Return a private review packet and only release unanimously checked facts.

    The collector supplies complete decision passages independently of the
    drafter. Even an unselected passage with unfamiliar layout revokes this
    format. A new source version always requires fresh review.
    """
    body = source.get("body")
    if body not in FORMATS or body not in state:
        return None, []
    entry = state[body]
    try:
        passages = source["passages"]
        if (
            entry["signature"] != signature(body)
            or not isinstance(passages, list)
            or not passages
            or any(FORMATS[body][1].classify(text) not in CASES for text in passages)
        ):
            raise ValueError("Minutes format changed")
    except (KeyError, TypeError, ValueError, OSError, AttributeError):
        state.pop(body)
        return None, []
    try:
        facts = claims(body, passages, draft)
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
        state.pop(body)
        return None, []
    if checks != [dict(fact, confirmed=True) for fact in facts] or any(
        check["confirmed"] is not True for check in checks
    ):
        return packet, []
    entry["reviews"][key] = review
    return packet, facts


def verify_session(doc, record, *, meeting_id=None):
    """Confirm the minutes check matched this exact board, date and session."""
    check = record.get("check")
    if not isinstance(check, dict) or check.get("ok") is not True:
        return False
    if check.get("body") != doc.get("body") or check.get("date") != doc.get("date"):
        return False
    if meeting_id:
        return str(check.get("meeting_id") or "") == str(meeting_id)
    clock = (doc.get("state") or {}).get("time") or doc.get("time") or ""
    return bool(clock and check.get("time") == clock)


def verified_captions(record, body):
    """Allow verified captions to support discussion notes only, never outcomes."""
    captions = record.get("captions")
    if not isinstance(captions, dict) or captions.get("verified") is not True:
        return None
    try:
        url = web_url(captions.get("url"))
    except ValueError:
        return None
    raw_notes = captions.get("notes")
    if not isinstance(raw_notes, list) or not raw_notes:
        return None
    notes = []
    for entry in raw_notes:
        if not isinstance(entry, dict) or set(entry) != {"line", "evidence"}:
            return None
        line = " ".join(str(entry["line"]).split())
        evidence = " ".join(str(entry["evidence"]).split())
        if (
            not line
            or not evidence
            or len(line) > LIMIT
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
    if parsed.get("tally"):
        parts.append(parsed["tally"])
    if parsed.get("mover") and parsed.get("seconder"):
        parts.append(f"Motion: {parsed['mover']} / Second: {parsed['seconder']}")
    if parsed.get("individual"):
        parts.append("; ".join(parsed["individual"]))
    return " · ".join(parts) or None


def public_recap(doc, record, gate_state, *, meeting_id=None):
    """Build a public recap block without ever rewriting the original preview."""
    if not isinstance(record, dict):
        return None
    index_url = None
    for candidate in (
        record.get("minutes_index"),
        MINUTES_INDEX.get(doc.get("town")),
        (doc.get("state") or {}).get("source"),
    ):
        if not candidate:
            continue
        try:
            index_url = web_url(candidate)
            break
        except ValueError:
            continue
    if not index_url:
        return None

    # Never report "Minutes not yet posted" or attach captions on an unverified session.
    if not verify_session(doc, record, meeting_id=meeting_id):
        return {"status": "index_only", "index_url": index_url, "captions": None}

    captions = verified_captions(record, doc["body"])
    if record.get("status") == "pending":
        return {"status": "pending", "index_url": index_url, "captions": captions}

    source = record.get("source")
    draft = record.get("draft")
    review = record.get("review")
    if not isinstance(source, dict) or not isinstance(draft, dict):
        return {"status": "index_only", "index_url": index_url, "captions": captions}
    if (
        source.get("body") != doc.get("body")
        or source.get("date") != doc.get("date")
        or (
            meeting_id
            and source.get("meeting_id")
            and str(source["meeting_id"]) != str(meeting_id)
        )
    ):
        return {"status": "index_only", "index_url": index_url, "captions": captions}
    try:
        minutes_url = web_url(source.get("url"))
    except ValueError:
        return {"status": "index_only", "index_url": index_url, "captions": captions}

    _, verified = evaluate(gate_state, source, draft, review)
    if not verified:
        return {"status": "index_only", "index_url": index_url, "captions": captions}

    parser_module = FORMATS[doc["body"]][1]
    passages = source["passages"]
    items = []
    for item in draft["items"]:
        passage = passages[item["passage"]]
        action = item["action"]
        approved_amount = item.get("approved_amount") or (
            item.get("amount") if action == "approval" else None
        )
        proposed_amount = item.get("proposed_amount") or (
            item.get("amount") if action != "approval" else None
        )
        # Extract tallies and individual votes directly from minutes, never AI prose.
        parsed_vote = parser_module.extract_vote(passage)
        items.append(
            {
                "action": action,
                "action_label": ACTION_LABELS[action],
                "summary": " ".join(item["summary"].split())
                if item.get("summary")
                else None,
                "proposed_amount": proposed_amount,
                "approved_amount": approved_amount,
                "vote": format_vote(parsed_vote),
                "minutes_url": minutes_url,
            }
        )
    return {
        "status": "verified",
        "index_url": index_url,
        "minutes_url": minutes_url,
        "items": items,
        "captions": captions,
        "label": "AI recap · verified against posted minutes · may contain errors",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("qualify").add_argument("body", choices=sorted(FORMATS))
    check = commands.add_parser("check")
    check.add_argument("source", type=Path)
    check.add_argument("draft", type=Path)
    check.add_argument("--review", type=Path)
    args = parser.parse_args()
    state = load(STATE, {})
    if args.command == "qualify":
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
