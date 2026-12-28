"""Private descriptive timing of state filings. No compliance classifications."""

import json
import re
from datetime import UTC, datetime
from hashlib import sha256
from math import ceil
from statistics import median
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from sca.coverage_audit import ROOT, content, read, write_private

EASTERN = ZoneInfo("America/New_York")
STAMP = re.compile(
    r"^(.*?)\b(Agenda|Minutes) filed on (\w{3} \d{1,2} \d{4}, \d{1,2}:\d{2}[AP]M)\b",
    re.IGNORECASE,
)


def minutes_kind(label):
    """Classify the clerk's label on a minutes filing.

    An unlabeled filing counts as final, as in the rest of the archive. Vote
    lists, cancellations, amendments and conflicting labels stay unknown.
    """
    words = set(re.findall(r"[a-z]+", label.casefold()))
    if words & {"vote", "votes", "voting", "cancelled", "canceled"}:
        return "unknown"
    approved = words & {"approved", "final"}
    if words & {"draft", "unofficial", "unapproved"}:
        return "unknown" if approved and "not" not in words else "draft"
    if "not" in words or words & {"amended", "corrected", "revised"}:
        return "unknown"
    return "final" if approved or not words else "unknown"


def timestamps(page):
    """Use only official document filing labels, never cache timestamps."""
    groups = {"agenda": [], "draft": [], "final": [], "unknown": []}
    for link in page.select('a[onclick^="DownloadMeetingFiles"]'):
        match = STAMP.search(" ".join(link.stripped_strings).replace("  ", " "))
        if not match:
            continue
        prefix, kind, stamp = match.groups()
        prefix = prefix.strip(" ,").casefold()
        if kind.lower() == "agenda" and not prefix:
            field = "agenda"
        elif kind.lower() == "minutes":
            field = minutes_kind(prefix)
        else:
            continue
        try:
            value = datetime.strptime(stamp, "%b %d %Y, %I:%M%p").replace(
                tzinfo=EASTERN
            )
        except ValueError:
            continue
        groups[field].append(value.astimezone(UTC))
    return {k: sorted(set(v)) for k, v in groups.items()}


def timing(record, page):
    def flag(key):
        node = page.select_one("#" + key)
        return node.get("value") if node else None

    if (
        record.get("cancelled") is not False
        or flag("HdnAnualStr") != "No"
        or flag("HdnIspublicAnnouncementnotice") != "No"
    ):
        return None
    start = datetime.fromisoformat(record["date"] + "T" + record["time"])
    if start.tzinfo is None:
        start = start.replace(tzinfo=EASTERN)
    start = start.astimezone(UTC)
    stamps = timestamps(page)

    def delta(stamp):
        return round((stamp - start).total_seconds() / 3600, 3)

    agenda = stamps["agenda"]
    changed = any(
        flag(key) == "1" for key in ("HdnMeetingTimeChange", "HdnMeetingDateChange")
    )
    emergency = flag("HdnEmergencyStr")
    return {
        "meeting_id": record["filing"],
        "body": record.get("body", record["town"] + " Town Council"),
        "url": record.get("source"),
        "scheduled_start": start.isoformat(),
        "cohort": "emergency"
        if emergency == "Yes"
        else "rescheduled"
        if changed
        else "ordinary"
        if emergency == "No"
        else "unknown",
        "rescheduled": changed,
        "notice_hours": -delta(agenda[0]) if agenda else None,
        "revision_lead_hours": [-delta(d) for d in agenda[1:]],
        "draft_hours": delta(stamps["draft"][0]) if stamps["draft"] else None,
        "final_hours": delta(stamps["final"][0]) if stamps["final"] else None,
        "unclassified_minutes": len(stamps["unknown"]),
        "no_minutes_listed": not record.get("minutes")
        and not record.get("error")
        and not any("Minutes filed on" in a.get_text() for a in page.select("a")),
    }


def summary(rows):
    result = {
        "filings": len(rows),
        "no_minutes_listed": sum(r["no_minutes_listed"] for r in rows),
        "with_unclassified_minutes": sum(r["unclassified_minutes"] > 0 for r in rows),
    }
    for field in ("notice_hours", "draft_hours", "final_hours"):
        values = sorted(r[field] for r in rows if r[field] is not None)
        result[field] = {
            "n": len(values),
            "missing": len(rows) - len(values),
            "median": median(values) if values else None,
            "p90": values[ceil(0.9 * len(values)) - 1] if values else None,
        }
    return result


def report(root=ROOT):
    state = root / "state-history"
    register = read(root / "analytics" / "decision-register.json")
    reviewed = {
        register["versions"][v]["meeting_id"] for v in register["current"].values()
    }
    rows = []
    missing = []
    for fid, record in read(state / "records.json").items():
        if record.get("detail_sha256"):
            raw = content(state / "details", record["detail_sha256"])
        else:
            path = state / "http" / sha256(record["source"].encode()).hexdigest()
            raw = path.read_bytes() if path.is_file() else None
        if not raw:
            missing.append(fid)
            continue
        row = timing(record, BeautifulSoup(raw, "html.parser"))
        if row:
            rows.append({**row, "in_register": fid in reviewed})
    return {
        "missing_detail": missing,
        "cohorts": {
            k: summary([r for r in rows if r["cohort"] == k])
            for k in sorted({r["cohort"] for r in rows})
        },
        "rows": rows,
    }


if __name__ == "__main__":
    data = report()
    target = ROOT / "analytics" / "notice-timing.json"
    write_private(target, data)
    print(json.dumps(data["cohorts"]))
