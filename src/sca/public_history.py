"""Export only public filing metadata and official document references."""

import json
import re
from datetime import date, time
from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from sca.sources.ri import annual_calendar

ROOT = Path.home() / "South County Agenda Archive" / "state-history"
TARGET = Path("data/history.json")


def document(root, doc, kind):
    if not doc:
        return None
    url = urlsplit(doc["url"])
    if (url.scheme, url.netloc, url.path) != (
        "https",
        "opengov.sos.ri.gov",
        "/Common/DownloadMeetingFiles",
    ):
        return None
    path = parse_qs(url.query).get("FilePath", [""])[0].replace(chr(92), "/")
    if not re.fullmatch(
        r"/" + kind + r"/\d+/\d{4}/\d+\.(?:pdf|docx)", path, re.IGNORECASE
    ):
        return None
    digest = doc["sha256"]
    if not re.fullmatch("[a-f0-9]{64}", digest):
        return None
    file = root / "objects" / digest
    if not file.is_file() or sha256(file.read_bytes()).hexdigest() != digest:
        return None
    return path


def export(root=ROOT, *, records=None):
    if records is None:
        records = json.loads((root / "records.json").read_text())
    bodies = {}
    rows = {}
    for filename in ("plan.json", "board-plan.json"):
        for r in json.loads((root / filename).read_text()):
            fid = r["filing"]
            entity = str(r["entity"])
            if not fid.isdigit() or not entity.isdigit():
                raise ValueError("Invalid state ID")
            board = r.get("body", r["town"] + " Town Council")
            towns = r.get("towns", [r["town"]])
            body = [board, towns, r.get("board_type", "Council")]
            if bodies.setdefault(entity, body) != body:
                raise ValueError("Conflicting public body")
            day = date.fromisoformat(r["date"]).isoformat()
            clock = time.fromisoformat(r["time"]).strftime("%H:%M")
            record = records.get(fid, {})
            status = "Listing"
            agenda = minutes = None
            if (
                record
                and not record.get("error")
                and all(
                    record.get(k) == r.get(k)
                    for k in ("entity", "date", "time", "filing")
                )
            ):
                digest = record.get("detail_sha256")
                if digest and re.fullmatch("[a-f0-9]{64}", digest):
                    path = root / "details" / digest
                else:
                    path = (
                        root
                        / "http"
                        / sha256(record.get("source", "").encode()).hexdigest()
                    )
                raw = path.read_bytes() if path.is_file() else b""
                if raw and (not digest or sha256(raw).hexdigest() == digest):
                    page = BeautifulSoup(raw, "html.parser")
                    if record.get("cancelled"):
                        status = "Canceled"
                    elif annual_calendar(page):
                        status = "Annual calendar"
                    else:
                        agenda = document(root, record.get("agenda"), "Notices")
                        minutes = document(root, record.get("minutes"), "Minutes")
                        if minutes and record["minutes"].get("draft"):
                            status = "Draft minutes"
            row = [day, clock, entity, fid, status, agenda, minutes]
            if rows.setdefault(fid, row) != row:
                raise ValueError("Conflicting state filing")
    if not rows:
        raise ValueError("Empty archive")
    return {"bodies": bodies, "rows": sorted(rows.values(), reverse=True)}


if __name__ == "__main__":
    from sca.history_review import build, process

    records = json.loads((ROOT / "records.json").read_text())
    data = export(records=records)
    jobs, _ = build(data, records)
    *_, released = process(jobs)
    if released:
        data["highlights"] = released
    TARGET.write_text(
        json.dumps(data, indent=None, separators=(",", ":")).replace("],[", "],\n[")
        + "\n"
    )
    print(len(data["rows"]), "filings")
