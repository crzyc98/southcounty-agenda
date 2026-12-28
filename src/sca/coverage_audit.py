"""Offline archive inventory. Counts describe saved evidence, never town performance."""

import json
import os
import re
import tempfile
from collections import Counter, defaultdict
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from bs4 import BeautifulSoup

from sca.sources.ri import annual_calendar

ROOT = Path.home() / "South County Agenda Archive"


def read(path):
    return json.loads(path.read_text())


def write_private(path, data):
    """Replace a private report atomically. mkstemp creates it owner-only."""
    handle, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name)
    try:
        with os.fdopen(handle, "w") as file:
            file.write(json.dumps(data, indent=2) + "\n")
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def content(folder, digest):
    if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
        return None
    try:
        data = (folder / digest).read_bytes()
    except OSError:
        return None
    return data if sha256(data).hexdigest() == digest else None


def annual(state, record):
    if "annual_calendar" in record:
        return record["annual_calendar"]
    if record.get("detail_sha256"):
        raw = content(state / "details", record["detail_sha256"])
    elif record.get("source"):
        # Early imports retained the detail page in the URL cache.
        cache = state / "http" / sha256(record["source"].encode()).hexdigest()
        raw = cache.read_bytes() if cache.is_file() else None
    else:
        return None
    if raw:
        page = BeautifulSoup(raw, "html.parser")
        field = page.select_one("#trMeetingAnnualCalendar")
        if field and field.get_text(" ", strip=True).casefold().endswith(("yes", "no")):
            return annual_calendar(page)
    return None


def measure(state, rows, records):
    counts = Counter(
        notices=0,
        annual_calendars=0,
        cancellations=0,
        revisions=0,
        draft_minutes=0,
        final_minutes=0,
        agendas=0,
        unprocessed=0,
        unknown_type=0,
        missing_minutes=0,
        missing_agenda=0,
        inaccessible=0,
    )
    slots = set()
    ambiguous = set()
    for row in rows:
        fid = row["filing"]
        record = records.get(fid)
        if record is None:
            counts["unprocessed"] += 1
            continue
        if record.get("error"):
            counts["source_errors"] += 1
        calendar = annual(state, record)
        if record.get("cancelled"):
            counts["cancellations"] += 1
        if calendar is None:
            counts["unknown_type"] += 1
        elif calendar:
            counts["annual_calendars"] += 1
        else:
            counts["notices"] += 1
            if record.get("cancelled") is False and row.get("time"):
                slot = (row["date"], row["time"])
                if slot in slots:
                    ambiguous.add(slot)
                slots.add(slot)
        history = state / "versions" / f"{fid}.json"
        versions = [v["record"] for v in read(history)] if history.exists() else []
        for kind in ("agenda", "minutes"):
            hashes = {v[kind]["sha256"] for v in [*versions, record] if v.get(kind)}
            counts["revisions"] += max(0, len(hashes) - 1)
            doc = record.get(kind)
            if not doc:
                if calendar is False and record.get("cancelled") is False:
                    counts["missing_" + kind] += 1
            elif not content(state / "objects", doc["sha256"]):
                counts["inaccessible"] += 1
            elif kind == "agenda":
                counts["agendas"] += 1
            elif isinstance(doc.get("draft"), bool):
                counts["draft_minutes" if doc["draft"] else "final_minutes"] += 1
            else:
                counts["unclassified_minutes"] += 1
    return {
        "filings": len(rows),
        "observed_session_slots": len(slots),
        "multiple_notice_slots": len(ambiguous),
        **counts,
    }


def reconcile(root, plans):
    results = []
    manifests = [
        *sorted((root / "historical").glob("*/manifest.json")),
        root / "history/manifest.json",
    ]
    for path in manifests:
        if not path.exists():
            continue
        manifest = read(path)
        for board in ("Town Council", "Planning Commission"):
            dates = {
                d["date"]
                for d in manifest["documents"]
                if d["board"] == board and d["kind"] == "agenda"
            }
            state_dates = {
                r["date"]
                for r in plans
                if r["town"] == "North Kingstown"
                and r.get("body", "North Kingstown Town Council")
                == "North Kingstown " + board
                and manifest["start"] <= r["date"] <= manifest["end"]
            }
            results.append(
                {
                    "source": "North Kingstown Agenda Center",
                    "board": board,
                    "start": manifest["start"],
                    "end": manifest["end"],
                    "index_gaps": manifest.get("gaps", []),
                    "common_dates": len(dates & state_dates),
                    "town_only": sorted(dates - state_dates),
                    "state_only": sorted(state_dates - dates),
                }
            )
    return results


def audit(root=ROOT, years=None):
    state = root / "state-history"
    records = read(state / "records.json")
    plans = {}
    groups = defaultdict(list)
    boards = {}
    for filename in ("plan.json", "board-plan.json"):
        for row in read(state / filename):
            fid = row["filing"]
            if not fid.isdigit():
                raise ValueError("Invalid filing ID")
            if fid in plans:
                if any(
                    row.get(k) != plans[fid].get(k) for k in ("entity", "date", "time")
                ):
                    raise ValueError(f"Conflicting filing {fid}")
                continue
            plans[fid] = row
            boards[row["entity"]] = row
            groups[row["entity"], int(row["date"][:4])].append(row)
    if years is None:
        years = sorted(set(range(2021, 2027)) | {year for _, year in groups})
    truncated = Counter(r["entity"] for r in read(state / "dashboard-plan.json"))
    report = []
    gaps = [read(p) for p in sorted((state / "boards").glob("*.gap"))]
    for entity, row in sorted(boards.items()):
        for year in years:
            rows = groups[entity, year]
            dates = sorted(r["date"] for r in rows)
            report.append(
                {
                    "entity": entity,
                    "body": row.get("body", row["town"] + " Town Council"),
                    "towns": row.get("towns", [row["town"]]),
                    "year": year,
                    "source": "RI Open Meetings",
                    "dashboard_at_limit": truncated[entity] >= 100,
                    "expected_sessions": None,
                    "first_listed_date": dates[0] if rows else None,
                    "last_listed_date": dates[-1] if rows else None,
                    "status": "no listing evidence"
                    if not rows
                    else "processing"
                    if any(r["filing"] not in records for r in rows)
                    else "processed",
                    "observed": measure(state, rows, records) if rows else None,
                }
            )
    totals = Counter()
    for group in report:
        totals.update(group["observed"] or {})
    return {
        "bodies": len(boards),
        "board_search_gaps": gaps,
        "dashboard_limit_entities": sorted(
            entity for entity, n in truncated.items() if n >= 100
        ),
        "observed_totals": dict(totals),
        "checked": datetime.now(UTC).isoformat(),
        "unique_filings": len(plans),
        "coverage": report,
        "date_reconciliation": reconcile(root, plans.values()),
    }


if __name__ == "__main__":
    target = ROOT / "coverage.json"
    write_private(target, audit())
    print(target)
