"""Private, per-format qualification and independent minutes review (#30)."""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from sca.daily import independent, load, save
from sca.editorial import sensitive_item
from sca.minutes import narragansett, north_kingstown, south_kingstown

CASES = {"discussion", "deferral", "approval"}
FIXTURES = Path("tests/fixtures/minutes")
STATE = Path("pilot/recap-gate.json")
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
        if set(item) - {"passage", "action", "amount", "vote"}:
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
        for field in ("action", "amount", "vote"):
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
                if field == "amount" and not re.fullmatch(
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
