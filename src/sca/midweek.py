"""Exchange version-bound weekly previews with the subscription drafter."""

import argparse
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sca.summaries import build, fingerprint, meeting_id


def pending(folder, now):
    digest = json.loads((folder / "summaries.json").read_text())
    queue = digest.get("midweek", {})
    for row in json.loads((folder / "meetings.json").read_text()):
        key = meeting_id(row["source"])
        if (
            key in queue
            and queue[key] == fingerprint(row)
            and not row.get("cancelled")
            and row["agenda_text"]
            and f"{row['date']}T{row['time']}" > now
        ):
            yield {"id": key, "fingerprint": queue[key], "meeting": row}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", type=Path, help="JSON drafts keyed by MeetingID")
    args = parser.parse_args()
    folder = max(Path("data").glob("????-??-??/summaries.json")).parent
    now = datetime.now(ZoneInfo("America/New_York")).isoformat(timespec="minutes")
    if args.apply:
        drafts = json.loads(args.apply.read_text())
        if not isinstance(drafts, dict):
            parser.error("Expected a mapping of filing IDs to drafts")
        build(folder, now=now, drafts=drafts)
    print(json.dumps(list(pending(folder, now)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
