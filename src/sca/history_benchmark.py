"""Run the December 24 North Kingstown retrieval baseline against a private snapshot."""

import json
import resource
import sqlite3
import sys
import time
from contextlib import closing

from sca.history_index import ROOT, build

CASES = [
    ("Fortinet", "_12142026-3006", 3),
    ("Municipal Court Judge", "_12072026-3002", 2),
    ("Water Quality", "_11232026-2996", 3),
    ("site visit", "_12032026-3001", 1),
    ("Groundwater Recharge", "_10292026-2979", 2),
    ("special use permit", "_10202026-2972", 2),
]


def benchmark():
    start = time.perf_counter()
    counts = build()
    ready = time.perf_counter()
    hits = 0
    missed = []
    with closing(sqlite3.connect(ROOT / "pages.sqlite")) as db:
        for phrase, meeting, page in CASES:
            rows = db.execute(
                "SELECT citation FROM pages WHERE pages MATCH ? ORDER BY rank,rowid LIMIT 5",
                (f'"{phrase}"',),
            )
            citations = [json.loads(row[0]) for row in rows]
            if any(c["meeting"] == meeting and c["page"] == page for c in citations):
                hits += 1
            else:
                missed.append(phrase)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {
        "counts": counts,
        "queries": len(CASES),
        "missed": missed,
        "recall_at_5": hits / len(CASES),
        "build_seconds": ready - start,
        "query_seconds": time.perf_counter() - ready,
        "peak_bytes": rss if sys.platform == "darwin" else rss * 1024,
    }


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2))
