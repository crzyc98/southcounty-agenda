"""Private feasibility scan. Candidate labels never authorize a project join."""

import json
import re
import sqlite3
from contextlib import closing

from sca.backfill import ROOT

LABEL = re.compile(
    r"\b(application|case|file|docket)\s*(?:no\.?|number|id|#)\s*[:#-]?\s*"
    r"([a-z0-9]+(?:[-./][a-z0-9]+)*)\b",
    re.IGNORECASE,
)


def candidates(text):
    for match in LABEL.finditer(text):
        label, value = match.groups()
        if any(ch.isdigit() for ch in value):
            yield label.lower(), value


AUTHORITY = "Energy Facility Siting Board"
# Only this observed format is qualified. Keep the entire subject as a
# collision check, including applicant names and proposed facility details.
DOCKET = re.compile(
    r"Energy Facility Siting Board Docket No[.] (SB-[0-9]{4}-[0-9]{2}), "
    r"(Application of .{1,400}?)(?= [0-9]+[.][a-z] |$)"
)


def repeated_dockets(found):
    groups = {}
    for entry in found:
        if entry["label"] == "docket":
            groups.setdefault(entry["value"], []).append(entry)
    verified = {}
    for value, rows in groups.items():
        subjects = {r["subject"] for r in rows}
        meetings = {r["meeting"] for r in rows}
        if (
            len(subjects) == 1
            and None not in subjects
            and len(meetings) == len(rows) > 1
        ):
            verified[value] = sorted(rows, key=lambda r: r["date"])
    return verified


def audit(root=ROOT):
    manifest = json.loads((root / "manifest.json").read_text())
    records = {
        r["meeting"]: r
        for r in manifest["documents"]
        if r["board"] == "Planning Commission"
        and r["kind"] == "agenda"
        and r["status"] == "saved"
    }
    scanned = set()
    found = []
    with closing(
        sqlite3.connect(
            (root / "pages.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        for text, raw in db.execute(
            "SELECT text,citation FROM pages WHERE method IN ('native','docx')"
        ):
            c = json.loads(raw)
            meeting = c["meeting"]
            row = records.get(meeting)
            if not row or any(
                c.get(k) != row[k]
                for k in ("kind", "board", "date", "sha256", "version", "url")
            ):
                continue
            scanned.add(meeting)
            qualified = DOCKET.findall(" ".join(text.split()))
            for label, value in candidates(text):
                subjects = [title for key, title in qualified if key == value]
                found.append(
                    {
                        "label": label,
                        "date": row["date"],
                        "version": row["version"],
                        "subject": subjects[0]
                        if label == "docket" and len(subjects) == 1
                        else None,
                        "value": value,
                        "meeting": meeting,
                        "page": c["page"],
                        "url": row["url"],
                        "sha256": c["sha256"],
                    }
                )
    return {
        "saved": len(records),
        "scanned": len(scanned),
        "without_application_label": len(
            scanned - {r["meeting"] for r in found if r["label"] == "application"}
        ),
        "candidates": found,
        "repeated_state_dockets": repeated_dockets(found),
    }


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))
