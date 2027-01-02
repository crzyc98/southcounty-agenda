"""Twice-daily council pipeline: discover, hash, extract, screen drafts, report health.

Everything is written under pilot/ as JSON for review. Nothing here publishes.
Drafts are written separately by a subscription-backed agent from queue.json,
so this module makes no model calls.
"""

import argparse
import json
import os
import statistics
import time
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import yaml
from bs4 import BeautifulSoup

from sca import events, notices, panel
from sca.discovery import BOARD, discover
from sca.editorial import validate_preview
from sca.extraction import extract
from sca.panel import gate
from sca.pilot_http import AGENT, Fetcher
from sca.sources import docx, pdf, ri

EASTERN = ZoneInfo("America/New_York")
WINDOW = 21  # days ahead to look for council agendas
RECENT = 28  # days back to recheck unread filings, as far as sca.quality looks
SILENT = 14  # days without a new or revised document before alerting
ATTEMPTS = 3  # rejected drafts per document version before giving up
ROOT = Path("pilot")

# Public text comes from fixed categories, never a reader or model message.
CORRECTIONS = {
    "figure": "The preview misstated a figure.",
    "stage": "The preview misstated the stage of a proposed action.",
    "privacy": "The preview included details that should have been omitted.",
    "scope": "The preview misstated what the agenda covers.",
    "other": "The preview contained an unsupported statement.",
}


def load(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def state_filings(get, towns, start, end):
    """Filings on the state list: {(town, body in lower case, date): [(time, source)]}."""
    page = BeautifulSoup(
        get(ri.BASE + "/openmeetings"), "html.parser", from_encoding="utf-8"
    )
    found = {}
    monday = start - timedelta(days=start.weekday())
    while monday <= end:
        for town, body, when, source, _ in ri.listings(page, monday, towns, []):
            key = (town, body.lower(), when.date().isoformat())
            found.setdefault(key, []).append((f"{when:%H:%M}", source))
        monday += timedelta(days=7)
    return found


def fetch_document(doc, get, filings, root, now):
    """Hash the town document, cross-check the state filing and extract new versions."""
    data = get(doc["url"])
    version = sha256(data).hexdigest()
    if not doc["versions"] or doc["versions"][-1]["sha256"] != version:
        doc["versions"].append({"sha256": version, "seen": now.isoformat()})
    doc.update(sha256=version, revised=len(doc["versions"]) > 1)
    if filings is None:
        raise ValueError("State listing unavailable")
    body = doc.get("state_body", doc["body"]).lower()
    rows = filings.get((doc["town"], body, doc["date"]), [])
    if doc["time"]:
        rows = [row for row in rows if row[0] == doc["time"]]
    if len(rows) != 1:
        raise ValueError("No single matching state filing")
    clock, source = rows[0]
    doc["state"] = {"source": source, "time": clock}
    path = root / "text" / f"{version}.json"
    if not path.exists():  # an unchanged hash is never extracted twice
        save(path, extract(data, {"date": doc["date"], "time": clock}))
    doc["method"] = load(path, {})["method"]


def is_schedule(doc, get):
    """Whether a filing is a year's list of meetings, not an agenda for one.

    Towns do not always set the state's annual calendar mark, so read the title
    as the weekly list does. A document that cannot be read is not a schedule.
    """
    try:
        data = get(doc["url"])
        reader = docx.extract if docx.is_docx(data) else pdf.extract
        text = reader(data, {"date": doc["date"]})
    except pdf.DateConflict as exc:
        text = exc.text
    except Exception:  # noqa: BLE001 - document parsers raise many types
        return False
    return pdf.yearly_schedule(text, doc["date"])


def note_posting(doc, get):
    """Keep the first posting time. Revisions replace the town's own stamp."""
    if doc.get("first_posted"):
        return
    stamp = doc.get("posted_at")
    meeting = panel.subject(doc)["meeting_id"]
    if not stamp and meeting:
        url = f"{ri.BASE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID={meeting}"
        stamp = ri.first_filed(
            BeautifulSoup(get(url), "html.parser", from_encoding="utf-8")
        )
    if stamp:
        doc["first_posted"] = stamp


def covered(doc, settings):
    """Whether this body gets previews. Boards are switched on one by one."""
    town = settings.get("towns", {}).get(doc["town"], {})
    return bool(
        settings.get("content", {}).get("preview")
        and town.get("enabled")
        and board_of(doc) in (BOARD, *town.get("coverage", []))
    )


def record(doc, root):
    """What a draft is checked against: one extracted document version."""
    text = load(root / "text" / f"{doc['sha256']}.json", {})
    return {
        **{k: doc[k] for k in ("town", "body", "date", "time", "sha256")},
        "text": text["text"],
        "items": text["items"],
        "document": doc["url"],
    }


def check_draft(draft, doc, root, settings):
    # Model provenance belongs in the private review log, never public copy.
    drafter = draft.pop("drafter", None) if isinstance(draft, dict) else None
    if not isinstance(drafter, str) or not drafter.strip():
        raise ValueError("Expected a drafting model ID")
    return validate_preview(draft, record(doc, root), settings), drafter


def screen(doc, settings, root, now):
    """Bind a draft to the current document version, or fall back to source only."""
    version = doc.get("sha256")
    if doc.get("preview", {}).get("source_version") != version:
        doc.pop("preview", None)
        doc.pop("draft", None)
        doc.pop("review", None)
        doc.pop("drafter", None)
    path = root / "drafts" / f"{version}.json"
    rejected = [r for r in doc.get("rejected", []) if r["sha256"] == version]
    doc["status"] = "source_only"
    if doc.get("problem"):
        doc["reason"] = doc["problem"]
    elif not covered(doc, settings):
        doc.pop("preview", None)
        doc["reason"] = "Summaries disabled"
    elif len(rejected) >= ATTEMPTS:
        # The limit belongs to this agenda version, even if its draft is
        # deleted after review or replaced with a previously unseen draft.
        doc.pop("preview", None)
        doc["reason"] = f"Draft rejected {ATTEMPTS} times: {rejected[-1]['reason']}"
    elif not load(root / "text" / f"{version}.json", {"items": []})["items"]:
        # The page shows one line per item, so a preview could never appear.
        doc.pop("preview", None)
        doc["reason"] = "Agenda items could not be read"
    elif not path.exists():
        doc.pop("preview", None)
        doc.update(status="awaiting_draft", reason="Awaiting draft")
    else:
        raw = path.read_bytes()
        digest = sha256(raw).hexdigest()
        if doc.get("legacy_draft") == digest:
            doc.update(
                status="awaiting_draft", reason="Missing original drafting model"
            )
            return
        if "preview" in doc and doc.get("draft") == digest:
            doc["status"] = doc.get("review", "awaiting_manual_review")
            doc["reason"] = None
            return
        doc.pop("preview", None)
        doc.pop("review", None)
        if digest not in {r["draft"] for r in rejected}:
            try:
                doc["preview"], doc["drafter"] = check_draft(
                    json.loads(raw), doc, root, settings
                )
            except (ValueError, KeyError, TypeError) as exc:
                rejected.append(
                    {
                        "sha256": version,
                        "draft": digest,
                        "reason": str(exc) or type(exc).__name__,
                        "at": now.isoformat(),
                    }
                )
                doc.setdefault("rejected", []).append(rejected[-1])
            else:
                doc.update(
                    draft=digest,
                    status="awaiting_manual_review",
                    reason=None,
                    validated_at=now.isoformat(),
                )
                return
        if len(rejected) >= ATTEMPTS:
            doc["reason"] = f"Draft rejected {ATTEMPTS} times: {rejected[-1]['reason']}"
        else:
            doc.update(
                status="awaiting_draft",
                reason=f"Draft rejected: {rejected[-1]['reason']}",
            )


def board_of(doc):
    return doc["body"].removeprefix(doc["town"] + " ")


def independent(drafter, reviewer, *, role="automated"):
    def model(value):
        return (value or "").partition("(")[0].strip().casefold()

    author, judge = model(drafter), model(reviewer)
    return bool(
        author and judge and author != judge and reviewer.endswith(f" ({role})")
    )


def _hours(start, end):
    if not start or not end:
        return None
    first, last = (datetime.fromisoformat(v) for v in (start, end))
    first, last = (v if v.tzinfo else v.replace(tzinfo=EASTERN) for v in (first, last))
    return (last - first).total_seconds() / 3600


def metrics(documents, reviews):
    def median(values):
        values = [v for v in values if v is not None and v >= 0]
        return round(statistics.median(values), 1) if values else None

    live = [d for d in documents.values() if not d.get("backfill")]
    minutes = [r["minutes"] for r in reviews if r.get("minutes") is not None]
    return {
        "documents": len(documents),
        "previews_screened": sum("preview" in d for d in documents.values()),
        "drafts_rejected": sum(len(d.get("rejected", [])) for d in documents.values()),
        "median_hours_posted_to_seen": median(
            _hours(d.get("posted_at"), d["first_seen"]) for d in live
        ),
        "median_hours_seen_to_preview": median(
            _hours(d["first_seen"], d.get("validated_at")) for d in documents.values()
        ),
        "mean_review_minutes": round(statistics.mean(minutes), 1) if minutes else None,
        # Drafting runs on an existing subscription. This pipeline calls no paid API.
        "paid_api_cost_usd": 0,
    }


def review_sheet(documents):
    lines = [
        "# Council previews awaiting independent review",
        "",
        "Astra, Neon and Fable score each preview independently following docs/reviewing.md.",
    ]
    pending = [d for d in documents.values() if d["status"] == "awaiting_manual_review"]
    for doc in sorted(pending, key=lambda d: (d["date"], d["town"], d["time"] or "")):
        preview = doc["preview"]
        short = doc["sha256"][:12]
        lines += [
            "",
            f"## {doc['body']} · {doc['date']} {doc['state']['time']}",
            "",
            (
                f"[Town document]({doc['url']}) · version `{short}` · "
                f"{preview['label']} Generated {preview['generated_on']} with {preview['prompt']}."
            ),
            "",
            f"Ballot token: `{panel.token(panel.subject(doc))}`",
            "",
            "**Overview**",
            "",
        ]
        for line, quote in zip(preview["overview"], preview["evidence"], strict=True):
            lines += [f"- {line}", f"  - Source: {quote}"]
        lines += ["", "**Items**", ""]
        for number, item in enumerate(preview["items"], 1):
            lines.append(f"{number}. [{item['kind']}] {item['line']}")
            if item["kind"] == "summary":
                lines.append(f"   - Source: {item['evidence']}")
        if preview["terms"]:
            lines += ["", "**Terms**", ""]
            lines += [f"- {k}: {v}" for k, v in preview["terms"].items()]
        lines += [
            "",
            f"Tags: {', '.join(preview['tags']) or 'none'}",
            "",
            f"Text and items: `pilot/text/{doc['sha256']}.json`",
        ]
    if not pending:
        lines += ["", "Nothing is waiting."]
    return "\n".join(lines) + "\n"


def run(settings, towns, get, now, root=ROOT, offline=False):
    """One pipeline pass. Returns the status written to status.json."""
    started = time.monotonic()
    today = now.date()
    first_run = not (root / "state.json").exists()
    state = load(root / "state.json", {"documents": {}, "towns": {}})
    documents = state["documents"]
    health, alerts, filings = {}, [], None
    if not offline:
        try:
            filings = state_filings(get, towns, today, today + timedelta(days=WINDOW))
        except (httpx.HTTPError, ValueError) as exc:
            alerts.append(f"State listing failed: {exc}")
        for town, town_settings in settings["towns"].items():
            if not town_settings.get("enabled"):
                continue
            entry = health[town] = {"ok": True, "documents": 0, "new": 0, "revised": 0}
            seen = state["towns"].setdefault(town, {"last_new": today.isoformat()})
            # A town may use a different source for council agendas, and for
            # each further board it lists.
            sources = {BOARD: towns[town].get("council", towns[town])}
            for board, spec in towns[town].get("boards", {}).items():
                sources[board] = {**towns[town], **(spec or {})}
            found = []
            for board, source in sources.items():
                try:
                    rows = discover(
                        town,
                        source,
                        get,
                        today,
                        today + timedelta(days=WINDOW),
                        board=board,
                    )
                except Exception as exc:  # noqa: BLE001 - one broken index must not stop the rest
                    entry.update(ok=False, error=str(exc) or type(exc).__name__)
                    name = town if board == BOARD else f"{town} {board}"
                    alerts.append(f"{name} discovery failed: {entry['error']}")
                    continue
                found += [(board, source, row) for row in rows]
            # Forget schedules, including any saved before this check existed.
            # Only filings without a preview qualify, so no live page is dropped.
            found = [
                (board, source, row)
                for board, source, row in found
                if "preview" in documents.get(row.get("key", row["url"]), {})
                or not is_schedule(row, get)
            ]
            oldest = (today - timedelta(days=RECENT)).isoformat()
            for key, saved in list(documents.items()):
                if (
                    saved["town"] == town
                    and saved.get("problem")
                    and "preview" not in saved
                    and saved["date"] >= oldest
                    and is_schedule(saved, get)
                ):
                    del documents[key]
            # A missing or canceled state filing must not leave yesterday's
            # board preview online. Retain the notice for source-only fallback.
            current = {row.get("key", row["url"]) for _, _, row in found}
            state_boards = {
                board
                for board, spec in sources.items()
                if board != BOARD and spec["platform"] == "State"
            }
            for key, saved in documents.items():
                if (
                    saved["town"] == town
                    and board_of(saved) in state_boards
                    and today.isoformat()
                    <= saved["date"]
                    <= (today + timedelta(days=WINDOW)).isoformat()
                    and key not in current
                ):
                    saved["problem"] = "State agenda could not be confirmed"
            for board, source, row in found:
                key = row.pop("key", row["url"])
                doc = documents.get(key)
                if doc is None:
                    doc = documents[key] = {
                        "town": town,
                        "body": f"{town} {board}",
                        "first_seen": now.isoformat(),
                        "versions": [],
                    }
                    if "state_body" in source:
                        doc["state_body"] = source["state_body"]
                    if first_run:
                        doc["backfill"] = True
                doc.update(row)
                before = len(doc["versions"])
                try:
                    fetch_document(doc, get, filings, root, now)
                    doc.pop("problem", None)
                except Exception as exc:  # noqa: BLE001 - isolate malformed third-party documents
                    doc["problem"] = str(exc) or type(exc).__name__
                try:
                    note_posting(doc, get)
                except Exception:  # noqa: BLE001, S110 - the report counts missing times
                    pass
                entry["documents"] += 1
                if len(doc["versions"]) > before:
                    entry["revised" if before else "new"] += 1
                    seen["last_new"] = today.isoformat()
            entry["last_new"] = seen["last_new"]
            quiet = (today - date.fromisoformat(seen["last_new"])).days
            if entry["ok"] and quiet >= SILENT:
                alerts.append(f"{town}: no new council documents for {quiet} days")
    upcoming = [d for d in documents.values() if d["date"] >= today.isoformat()]
    reviews = load(root / "reviews.json", [])
    for doc in upcoming:
        screen(doc, settings, root, now)
        if doc["status"] == "reviewed" and not panel.matches(doc, reviews):
            if not doc.get("drafter"):
                doc["legacy_draft"] = doc["draft"]
            doc.pop("review", None)
            doc.pop("preview", None)
            screen(doc, settings, root, now)
    names = settings.get("shared_names", [])
    save(
        root / "queue.json",
        [
            {
                **{k: doc[k] for k in ("sha256", "town", "body", "date", "time")},
                "time": doc["state"]["time"],
                "input": f"{root.name}/text/{doc['sha256']}.json",
                "output": f"{root.name}/drafts/{doc['sha256']}.json",
                "names": sorted(
                    {
                        name
                        for value in settings["towns"][doc["town"]].values()
                        if isinstance(value, list)
                        for name in value
                    }
                    | {doc["town"], doc["body"], *names}
                ),
                "tags": settings.get("tags", []),
                "rejections": [
                    r["reason"]
                    for r in doc.get("rejected", [])
                    if r["sha256"] == doc["sha256"]
                ],
            }
            for doc in upcoming
            if doc["status"] == "awaiting_draft"
        ],
    )
    save(root / "state.json", state)
    (root / "REVIEW.md").write_text(review_sheet(documents))
    status = load(root / "status.json", {})
    if not offline:
        status = {
            "run_at": now.isoformat(),
            "seconds": round(time.monotonic() - started, 1),
            "towns": health,
            "alerts": alerts,
        }
    status.update(
        warnings=sorted(
            f"{d['body']} {d['date']}: {d['reason']}"
            for d in upcoming
            if d["status"] == "source_only"
        ),
        counts={
            name: sum(d["status"] == name for d in upcoming)
            for name in (
                "awaiting_draft",
                "awaiting_manual_review",
                "reviewed",
                "source_only",
            )
        },
        metrics=metrics(documents, reviews),
        gate=gate(reviews),
    )
    save(root / "status.json", status)
    return status


def review(
    root,
    prefix,
    minutes,
    violations,
    now,
    reviewer="owner",
    correction=None,
    reported_at=None,
    ballots=None,
):
    """Record one review. Evidence is kept for passes and failures alike.

    With a correction category, the review is of a published preview that a
    reader reported. A confirmed violation withdraws it and logs the note.
    """
    if correction is not None:
        if correction not in CORRECTIONS or not violations:
            raise ValueError("A correction needs a category and a confirmed violation")
        if not reported_at or reported_at.utcoffset() is None or reported_at > now:
            raise ValueError("Use the report creation time with its UTC offset")
    elif reported_at:
        raise ValueError("Report time requires a correction")
    wanted = "reviewed" if correction else "awaiting_manual_review"
    state = load(root / "state.json", {"documents": {}})
    matches = [
        d
        for d in state["documents"].values()
        if d.get("sha256", "").startswith(prefix) and d["status"] == wanted
    ]
    if len(matches) != 1:
        raise ValueError(f"{len(matches)} {wanted} previews match {prefix}")
    doc = matches[0]
    drafter = doc.get("drafter")
    if correction and not independent(drafter, reviewer, role="reader report"):
        raise ValueError("A correction requires an independent reader report reviewer")
    entry = panel.subject(doc)
    if ballots is not None:
        if correction or violations or reviewer != "owner":
            raise ValueError(
                "Panel ballots cannot be combined with individual findings"
            )
        totals, violations = panel.evaluate(entry, ballots)
        entry.update(panel=ballots, totals=totals)
        reviewer = "panel"
    elif not violations:
        raise ValueError(
            "A clean review requires a panel with a different automated model from the drafter"
        )
    reviews = load(root / "reviews.json", [])
    reviews.append(
        {
            **entry,
            "prompt": doc["preview"]["prompt"],
            "reviewed_at": now.isoformat(),
            "reviewer": reviewer,
            "minutes": minutes,
            "violations": violations,
        }
    )
    if violations:
        # The failed draft is kept as evidence and never shown again.
        doc.setdefault("rejected", []).append(
            {
                "sha256": doc["sha256"],
                "draft": doc.pop("draft"),
                "reason": "Review: " + "; ".join(violations),
                "at": now.isoformat(),
            }
        )
        del doc["preview"]
        doc.pop("review", None)
        doc.update(status="awaiting_draft", reason="Failed review")
        if correction:
            log = load(root / "corrections.json", [])
            log.append(
                {
                    "url": doc["url"],
                    "date": now.date().isoformat(),
                    "meeting_id": reviews[-1]["meeting_id"],
                    "note": CORRECTIONS[correction] + " We withdrew that preview.",
                    "reported_at": reported_at.isoformat(),
                    "withdrawn_at": now.isoformat(),
                    "within_48_hours": now.timestamp() - reported_at.timestamp()
                    <= 48 * 3600,
                }
            )
            save(root / "corrections.json", log)
    else:
        doc.update(status="reviewed", review="reviewed")
    save(root / "reviews.json", reviews)
    save(root / "state.json", state)
    return gate(reviews)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("audit", help="Reconcile saved gate with review evidence")
    commands.add_parser("run", help="Discover, extract and screen (default)")
    commands.add_parser("screen", help="Screen saved drafts without any requests")
    recorder = commands.add_parser("review", help="Record an independent review")
    recorder.add_argument("version", help="Start of the document sha256")
    recorder.add_argument(
        "--panel", type=Path, help="Three independent ballots as JSON"
    )
    recorder.add_argument("--minutes", type=float)
    recorder.add_argument("--reviewer", default="owner")
    recorder.add_argument("--violation", action="append", default=[])
    recorder.add_argument(
        "--correction",
        choices=CORRECTIONS,
        help="Withdraw a published preview using a standard correction category",
    )
    recorder.add_argument(
        "--reported-at", type=datetime.fromisoformat, help="GitHub issue createdAt"
    )
    check = commands.add_parser("check", help="Dry-run one draft. Records nothing")
    check.add_argument("version", help="Start of the document sha256")
    args = parser.parse_args()
    if args.command == "audit":
        reviews = load(ROOT / "reviews.json", [])
        counts = {}
        result = gate(reviews, audit=counts)
        print(json.dumps({"reviews": len(reviews), "gate": result, "council": counts}))
        if result != load(ROOT / "status.json", {}).get("gate"):
            raise SystemExit("Saved gate disagrees with review history")
        return
    now = datetime.now(EASTERN).replace(microsecond=0)
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    towns = yaml.safe_load(Path("config/towns.yaml").read_text())
    if args.command == "check":
        docs = load(ROOT / "state.json", {"documents": {}})["documents"].values()
        (doc,) = [d for d in docs if d.get("sha256", "").startswith(args.version)]
        draft = json.loads((ROOT / "drafts" / f"{doc['sha256']}.json").read_text())
        try:
            check_draft(draft, doc, ROOT, settings)
        except (ValueError, KeyError, TypeError) as exc:
            raise SystemExit(f"Rejected: {exc}") from None
        print("Passes screening")
        return
    if args.command == "review":
        result = review(
            ROOT,
            args.version,
            args.minutes,
            args.violation,
            now,
            args.reviewer,
            args.correction,
            args.reported_at,
            json.loads(args.panel.read_text()) if args.panel else None,
        )
        run(settings, towns, None, now, offline=True)
        print(f"Recorded. Council launch: {result}")
        return
    if args.command == "screen":
        status = run(settings, towns, None, now, offline=True)
    else:
        with httpx.Client(timeout=25, headers={"User-Agent": AGENT}) as client:
            get = Fetcher(client, ROOT / "raw", ttl=3 * 3600)
            status = run(settings, towns, get, now)
            path = ROOT / "notices.json"
            # Revalidate even when a run is retried inside the agenda cache TTL.
            get.ttl = 0
            checks = notices.refresh(settings["towns"], load(path, {}), get)
            save(path, checks)
            for url, check in checks.items():
                if check["failed"]:
                    status["warnings"].append(f"Notice check failed for {url}")
            path = ROOT / "events.json"
            feeds = events.refresh(
                events.FEEDS,
                load(path, {}),
                lambda url: get(url).decode("utf-8-sig"),
            )
            save(path, feeds)
            for feed, check in feeds.items():
                if check["failed"]:
                    status["warnings"].append(f"Event check failed for {feed}")
    alerts = status.get("alerts", [])
    report = [f"Council pipeline {status.get('run_at', now.isoformat())}"]
    report += [f"  {name}: {count}" for name, count in status["counts"].items()]
    report += [f"  warning: {line}" for line in status["warnings"]]
    report += [f"  ALERT: {line}" for line in alerts]
    report.append(f"  council launch: {status['gate']}")
    print("\n".join(report))
    if args.command != "screen" and os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
            print(f"alerts={len(alerts)}", file=output)
            launched = gate(load(ROOT / "reviews.json", []))["passed"]
            print(f"republish={str(launched).lower()}", file=output)
            print(f"alert_text={' | '.join(alerts)[:900]}", file=output)
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
            summary.write("```\n" + "\n".join(report) + "\n```\n")


if __name__ == "__main__":
    main()
