"""Private, restartable North Kingstown Agenda Center backfill (#292)."""

import argparse
import fcntl
import json
import re
import shutil
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from sca.pilot_http import Fetcher
from sca.runner import EASTERN, inspect_queues
from sca.sources.docx import is_docx

BASE = "https://www.northkingstownri.gov/AgendaCenter"
BOARDS = {"Town Council": 16, "Planning Commission": 4}
KINDS = {
    "Agenda": "agenda",
    "Minutes": "minutes",
    "AgendaPacket": "packet",
    "Packet": "packet",
}
ROOT = Path("pilot/raw/history")


class Pause(Exception):
    """Resume at the next scheduled invocation."""


def inventory(get, end, gaps):
    start = end - timedelta(days=89)
    page = BeautifulSoup(get(BASE), "html.parser")
    for board, category in BOARDS.items():
        section = page.select_one(f"div#cat{category}")
        if not section or not section.h2 or section.h2.get_text(strip=True) != board:
            gaps.append(f"{board}: category unavailable")
            continue
        current = section.select_one("ul.years li.current")
        for year in range(start.year, end.year + 1):
            source = BASE
            rows = section
            if not current or current.get_text(strip=True) != str(year):
                source += (
                    f"/UpdateCategoryList?year={year}&catID={category}"
                    "&startDate=&endDate=&term=&prevVersionScreen=false"
                )
                try:
                    rows = BeautifulSoup(get(source), "html.parser")
                except (ValueError, httpx.HTTPError) as exc:
                    gaps.append(f"{board} {year}: {exc}")
                    continue
            if not rows.select_one("tr.catAgendaRow"):
                gaps.append(f"{board} {year}: no rows found")
            for row in rows.select("tr.catAgendaRow"):
                key = row.h3.get("id", "") if row.h3 else ""
                if not re.fullmatch(r"_\d{8}-\d+", key):
                    gaps.append(f"{board} {year}: unknown row {key!r}")
                    continue
                held = datetime.strptime(key[1:9], "%m%d%Y").date()
                if held.year != year or not start <= held <= end:
                    continue
                links = {}
                for a in row.select("a[href]"):
                    url = urljoin(BASE, a["href"])
                    for label, kind in KINDS.items():
                        if url.partition("?")[0] == f"{BASE}/ViewFile/{label}/{key}":
                            links[kind] = url
                for kind in sorted(set(KINDS.values())):
                    yield {
                        "board": board,
                        "meeting": key,
                        "date": str(held),
                        "index": source,
                        "kind": kind,
                        "url": links.get(kind),
                        "status": "pending" if kind in links else "not_linked",
                    }


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def retry_at(header, now):
    """When a rate-limited host may be asked again, at least 15 minutes out."""
    soonest = now + timedelta(minutes=15)
    try:
        if header.strip().isdecimal():
            wanted = now + timedelta(seconds=int(header))
        else:
            wanted = parsedate_to_datetime(header)
            if wanted.tzinfo is None:
                wanted = wanted.replace(tzinfo=UTC)
    except (ValueError, OverflowError):
        return now + timedelta(hours=1)
    return max(soonest, wanted)


def usage(root):
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def run(root, end, client, *, requests=32, max_bytes=1_000_000_000):
    versions = root / "versions.json"
    history = json.loads(versions.read_text()) if versions.exists() else {}
    docs, gaps = [], []
    count = 0
    paused = None

    def guard(reserve):
        if inspect_queues()["has_work"]:
            raise Pause("live queue")
        if (
            usage(root) + reserve > max_bytes
            or shutil.disk_usage(root).free < reserve + 1_000_000_000
        ):
            raise Pause("disk budget")

    def before_request(request):
        nonlocal count
        if count >= requests:
            raise Pause("request budget")
        # Fetcher streams up to 30 MB per response, including on retries.
        guard(31_000_000)
        count += 1

    client.event_hooks["request"].append(before_request)
    fetch = Fetcher(client, root / "http")
    backoff = root / "backoff.json"

    def get(url):
        try:
            return fetch(url)
        except httpx.HTTPStatusError as exc:
            header = exc.response.headers.get("retry-after", "")
            if exc.response.status_code != 429 and not header:
                raise
            # Every request goes to one town, so stop them all, not just this URL.
            until = retry_at(header, datetime.now(UTC))
            save(backoff, {"until": until.isoformat()})
            raise Pause("rate limited") from exc

    objects = root / "objects"
    objects.mkdir(exist_ok=True)
    try:
        if backoff.exists():
            until = json.loads(backoff.read_text())["until"]
            if datetime.now(UTC) < datetime.fromisoformat(until):
                raise Pause("rate limited")
        guard(1_000_000)
        docs.extend(inventory(get, end, gaps))
        pending = [doc for doc in docs if doc["url"]]
        for doc in pending:
            if entries := history.get(doc["url"]):
                doc.update(
                    status="unrefreshed",
                    sha256=entries[-1]["sha256"],
                    version=len(entries),
                )
        # Give uncached URLs priority even when yesterday's HTTP cache has expired.
        for doc in sorted(pending, key=lambda d: d["url"] in history):
            url = doc["url"]
            try:
                data = get(url)
                if data.startswith(b"%PDF-"):
                    doc["format"] = "pdf"
                elif is_docx(data):
                    doc["format"] = "docx"
                else:
                    raise ValueError("expected PDF or DOCX")
                digest = sha256(data).hexdigest()
                path = objects / digest
                if not path.exists():
                    guard(len(data) + 1_000_000)
                    tmp = path.with_suffix(".tmp")
                    tmp.write_bytes(data)
                    tmp.replace(path)
                entries = history.setdefault(url, [])
                if not entries or entries[-1]["sha256"] != digest:
                    entries.append(
                        {
                            "sha256": digest,
                            "bytes": len(data),
                            "observed": datetime.now(EASTERN).isoformat(),
                        }
                    )
                    save(versions, history)
                doc.update(status="saved", sha256=digest, version=len(entries))
            except (ValueError, httpx.HTTPError) as exc:
                doc.update(status="error", error=str(exc))
    except Pause as exc:
        paused = str(exc)
    except (ValueError, httpx.HTTPError) as exc:
        gaps.append(str(exc))
    finally:
        client.event_hooks["request"].remove(before_request)
    summary = {
        "start": str(end - timedelta(days=89)),
        "end": str(end),
        "requests": count,
        "paused": paused,
        "gaps": gaps,
        "status": Counter(d["status"] for d in docs),
        "object_bytes": usage(objects),
        "disk_bytes": usage(root),
    }
    if docs:
        save(root / "manifest.json", dict(**summary, documents=docs))
    save(root / "last-run.json", summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--end", type=date.fromisoformat, default=datetime.now(EASTERN).date()
    )
    parser.add_argument("--requests", type=int, default=32)
    args = parser.parse_args()
    if not Path("pilot/queue.json").is_file():
        parser.error("Run from the project root with pilot queues available")
    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT / "lock").open("a") as lock, httpx.Client(timeout=30) as client:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        result = run(ROOT, args.end, client, requests=args.requests)
        print(json.dumps(result, indent=2))
        if result["gaps"] or result["status"].get("error"):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
