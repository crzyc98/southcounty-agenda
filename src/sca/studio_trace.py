"""Trace reviewed filing versions against first-parent repository history."""

import json
import subprocess
from pathlib import Path

from sca.panel import approved, subject


def merges(ref="HEAD"):
    def git(*args):
        return subprocess.check_output(["git", *args], text=True)

    history = git(
        "log",
        "--first-parent",
        "--reverse",
        "--format=%H %cI",
        ref,
        "--",
        "pilot/reviews.json",
    )
    result = {}
    for line in history.splitlines():
        sha, stamp = line.split()
        for review in json.loads(git("show", f"{sha}:pilot/reviews.json")):
            key = (
                review.get("meeting_id"),
                review.get("sha256"),
                review.get("reviewed_at"),
            )
            result.setdefault(key, (stamp, sha))
    return result


def traces(documents, reviews, agendas, history):
    live = {(a.get("meeting_id"), a.get("sha256")): a["live"] for a in agendas}
    for doc in documents:
        if doc.get("backfill") or not doc.get("sha256"):
            continue
        meeting = subject(doc)["meeting_id"]
        version = doc["sha256"]
        stamps = [
            r["reviewed_at"]
            for r in reviews
            if r.get("meeting_id") == meeting
            and r.get("sha256") == version
            and approved(r)
        ]
        reviewed = min(stamps, default=None)
        merged, commit = history.get((meeting, version, reviewed), (None, None))
        seen = next(
            (v["seen"] for v in reversed(doc["versions"]) if v["sha256"] == version),
            None,
        )
        yield {
            "meeting_id": meeting,
            "sha256": version,
            "discovered": seen,
            "draft_validated": doc.get("validated_at"),
            "reviewed": reviewed,
            "merged": merged,
            "commit": commit,
            "live": live.get((meeting, version)) if reviewed else None,
        }


if __name__ == "__main__":

    def read(name):
        return json.loads(Path(f"pilot/{name}.json").read_text())

    rows = traces(
        read("state")["documents"].values(),
        read("reviews"),
        read("quality")["agendas"],
        merges(),
    )
    print(json.dumps(list(rows), indent=2))
