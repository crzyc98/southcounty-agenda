"""Local queue inspector and ballot validator for the Mac Studio runner (#221).

Reads saved queue files and latest weekly data without making network or model
calls so scheduled local tasks can exit immediately when no work is pending.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sca import midweek, panel

EASTERN = ZoneInfo("America/New_York")
DEFAULT_DRAFTER = "claude-sonnet-5-6"
RECAP_REVIEWER = "gemini-4-neon"


def _load(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def _model_id(name: str) -> str:
    return (name or "").partition("(")[0].strip().casefold()


def validate_drafter(model: str, *, for_recap: bool = False) -> str:
    """Verify a drafter model is independent of the required reviewers."""
    cleaned = _model_id(model)
    if not cleaned:
        raise ValueError("Drafter model ID must be non-empty")
    if for_recap:
        if cleaned == RECAP_REVIEWER:
            raise ValueError(
                f"Recap drafter {model!r} cannot match reviewer {RECAP_REVIEWER!r}"
            )
    elif cleaned in panel.MODELS:
        raise ValueError(
            f"Council drafter {model!r} cannot be one of panel judges {panel.MODELS}"
        )
    return cleaned


def latest_week(data_root: Path) -> Path | None:
    weeks = sorted(data_root.glob("????-??-??/summaries.json"))
    return weeks[-1].parent if weeks else None


def inspect_queues(
    *,
    root: Path = Path("pilot"),
    data_root: Path = Path("data"),
    now: datetime | None = None,
) -> dict:
    """Inspect council, review, recap, and midweek queues offline."""
    now = (now or datetime.now(EASTERN)).astimezone(EASTERN).replace(microsecond=0)

    raw_queue = _load(root / "queue.json", [])
    council_drafts = [
        {
            "sha12": entry["sha256"][:12],
            "sha256": entry["sha256"],
            "town": entry.get("town"),
            "body": entry.get("body"),
            "date": entry.get("date"),
            "attempt": len(entry.get("rejections", [])) + 1,
            "input": entry.get("input"),
            "output": entry.get("output"),
        }
        for entry in raw_queue
    ]

    state = _load(root / "state.json", {"documents": {}})
    council_reviews = []
    for doc in state.get("documents", {}).values():
        if doc.get("status") != "awaiting_manual_review" or not doc.get("sha256"):
            continue
        entry = panel.subject(doc)
        drafter = doc.get("drafter") or ""
        try:
            validate_drafter(drafter)
            independent = True
        except ValueError:
            independent = False
        council_reviews.append(
            {
                "sha12": doc["sha256"][:12],
                "sha256": doc["sha256"],
                "town": doc.get("town"),
                "body": doc.get("body"),
                "date": doc.get("date"),
                "meeting_id": entry.get("meeting_id"),
                "drafter": drafter,
                "drafter_independent": independent,
                "token": panel.token(entry),
            }
        )
    council_reviews.sort(key=lambda item: (item["date"] or "", item["body"] or ""))

    raw_recaps = _load(root / "recap-queue.json", [])
    recaps = [
        {
            "filing": entry.get("filing"),
            "kind": entry.get("kind", "minutes"),
            "town": entry.get("town"),
            "body": entry.get("body"),
            "date": entry.get("date"),
            "input": entry.get("input"),
            "output": entry.get("output"),
        }
        for entry in raw_recaps
    ]

    week_dir = latest_week(data_root)
    midweek_items = []
    if week_dir and (week_dir / "meetings.json").exists():
        stamp = now.isoformat(timespec="minutes")
        for item in midweek.pending(week_dir, stamp):
            meeting = item["meeting"]
            midweek_items.append(
                {
                    "id": item["id"],
                    "town": meeting.get("town"),
                    "body": meeting.get("body"),
                    "date": meeting.get("date"),
                    "time": meeting.get("time"),
                    "fingerprint": item["fingerprint"],
                }
            )

    counts = {
        "council_drafts": len(council_drafts),
        "council_reviews": len(council_reviews),
        "recaps": len(recaps),
        "midweek": len(midweek_items),
    }
    return {
        "checked_at": now.isoformat(),
        "week": week_dir.name if week_dir else None,
        "has_work": any(counts.values()),
        "counts": counts,
        "queues": {
            "council_drafts": council_drafts,
            "council_reviews": council_reviews,
            "recaps": recaps,
            "midweek": midweek_items,
        },
    }


def combine_ballots(
    ballot_objects: list[dict], *, expected_token: str | None = None
) -> dict:
    """Validate and merge independent judge ballots into one panel dict."""
    combined: dict[str, dict] = {}
    allowed = set(panel.MODELS)
    for obj in ballot_objects:
        if not isinstance(obj, dict) or not obj:
            raise ValueError("Each ballot input must be a non-empty JSON object")
        for model, vote in obj.items():
            if model not in allowed:
                raise ValueError(f"Unknown panel judge {model!r}")
            if model in combined:
                raise ValueError(f"Duplicate ballot for judge {model!r}")
            if not isinstance(vote, dict):
                raise TypeError(f"Invalid ballot payload for {model!r}")
            tok = vote.get("token")
            if not isinstance(tok, str) or not tok.strip():
                raise ValueError(f"Missing ballot token for {model!r}")
            if expected_token and tok != expected_token:
                raise ValueError(f"Token mismatch for judge {model!r}")
            scores = vote.get("scores")
            if (
                not isinstance(scores, list)
                or len(scores) != 5
                or any(type(s) is not int or not 0 <= s <= 2 for s in scores)
            ):
                raise ValueError(f"Expected five integer scores (0-2) for {model!r}")
            for field in ("violations", "notes"):
                lines = vote.get(field)
                if not isinstance(lines, list) or any(
                    not isinstance(x, str) or not x.strip() for x in lines
                ):
                    raise ValueError(f"Invalid {field} list for {model!r}")
            combined[model] = vote

    missing = sorted(allowed - set(combined))
    if missing:
        raise ValueError(f"Missing ballots from: {', '.join(missing)}")
    tokens = {vote["token"] for vote in combined.values()}
    if len(tokens) != 1:
        raise ValueError("Judges returned ballots for different preview tokens")
    return combined


def _format_status(report: dict) -> str:
    counts = report["counts"]
    lines = [
        f"Mac Studio queue status ({report['checked_at']})",
        f"  council_drafts: {counts['council_drafts']}",
        f"  council_reviews: {counts['council_reviews']}",
        f"  recaps: {counts['recaps']}",
        f"  midweek ({report['week'] or 'none'}): {counts['midweek']}",
        f"  has_work: {report['has_work']}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    st = sub.add_parser("status", help="Inspect pending draft, review and recap queues")
    st.add_argument("--root", type=Path, default=Path("pilot"))
    st.add_argument("--data", type=Path, default=Path("data"))
    st.add_argument("--json", action="store_true", dest="as_json")
    st.add_argument(
        "--exit-code",
        action="store_true",
        help="Exit 0 when work is pending, 2 when all queues are idle",
    )

    comb = sub.add_parser(
        "combine-ballots",
        help="Validate and combine three judge ballot JSON files for sca.daily review",
    )
    comb.add_argument("files", nargs="+", type=Path)
    comb.add_argument("--token", help="Expected ballot token from pilot/REVIEW.md")
    comb.add_argument("--out", type=Path, required=True)

    plan = sub.add_parser(
        "panel-plan",
        help="Print independent model assignments for local Mac Studio orchestration",
    )
    plan.add_argument("--drafter", default=DEFAULT_DRAFTER)

    args = parser.parse_args(argv)
    if args.command == "status":
        report = inspect_queues(root=args.root, data_root=args.data)
        if args.as_json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(_format_status(report))
        if args.exit_code and not report["has_work"]:
            return 2
        return 0

    if args.command == "combine-ballots":
        loaded = [json.loads(path.read_text()) for path in args.files]
        merged = combine_ballots(loaded, expected_token=args.token)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n")
        print(f"Combined {len(merged)} ballots to {args.out}")
        return 0

    if args.command == "panel-plan":
        drafter = validate_drafter(args.drafter)
        validate_drafter(args.drafter, for_recap=True)
        print(
            json.dumps(
                {
                    "council_drafter": drafter,
                    "council_panel": list(panel.MODELS),
                    "recap_drafter": drafter,
                    "recap_reviewer": RECAP_REVIEWER,
                },
                indent=2,
            )
        )
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
