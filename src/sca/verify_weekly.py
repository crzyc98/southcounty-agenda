"""Compare public discovery routes with the exact weekly build being deployed."""

import json
import os
from datetime import datetime, time
from pathlib import Path

import httpx
from bs4 import BeautifulSoup
from defusedxml.ElementTree import fromstring

from sca.build.site import slug


def verify_councils(fetch, public):
    """Check the entire page so extra content, including omitted titles, fails."""
    root = public / "council"
    if not root.is_dir():
        return

    def check(path):
        route = path.parent.relative_to(public).as_posix() + "/"
        if fetch(route, "text/html") != path.read_bytes():
            raise ValueError(f"Stale or unexpected council content at /{route}")
        return route

    index = root / "index.html"
    check(index)
    check(root / "about/index.html")
    for page in sorted((root / "budgets").glob("**/index.html")):
        check(page)
    home = BeautifulSoup(index.read_text(), "html.parser")
    for link in home.select("li:has(p.label) h3 a"):
        if link.get_text(strip=True).endswith("Town Council"):
            route = check(root / link["href"])
            print(f"Verified reviewed council preview at /{route}")


def verify(client, public):
    export = json.loads((public / "meetings.json").read_bytes())
    week = export["week"]

    def fetch(path, *types):
        response = client.get(path)
        response.raise_for_status()
        mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if mime not in types:
            raise ValueError(f"Unexpected content type at {path}: {mime}")
        return response.content

    for path in ("meetings.json", f"archive/{week}/meetings.json"):
        if json.loads(fetch(path, "application/json")) != export:
            raise ValueError(f"Stale weekly export at {path}")

    # Check a hearing and cancellation whenever either occurs. Checking
    # only the first meeting can miss stale details on a later filing.
    page = BeautifulSoup((public / "index.html").read_text(), "html.parser")
    hearing = page.select_one(".row[data-hearing]")
    records = export["meetings"]
    samples = records[:1]
    if hearing:
        samples.append(
            next(r for r in records if "meeting-" + r["id"] == hearing["id"])
        )
    cancellations = [r for r in records if r["status"] == "cancelled"]
    samples.extend(cancellations)
    feeds = {f"towns/{slug(r['town'])}/feed.xml" for r in samples}
    for path in ("sitemap.xml", "feed.xml", *sorted(feeds)):
        content = fetch(path, "application/xml", "text/xml", "application/rss+xml")
        xml = fromstring(content)
        for row in cancellations:
            if path == f"towns/{slug(row['town'])}/feed.xml":
                item = xml.find(f"./channel/item[guid='meeting-{row['id']}']")
                if item is None or not item.findtext("title", "").startswith(
                    "Canceled: "
                ):
                    raise ValueError(f"Missing cancellation in {path} for {row['id']}")
        if content != (public / path).read_bytes():
            raise ValueError(f"Stale {path}")

    calendars = {}
    for row in cancellations:
        # The builder omits filings with no known start time from calendars.
        if datetime.fromisoformat(row["start"]).time() == time.min:
            continue
        for path in (
            "calendar.ics",
            f"towns/{slug(row['town'])}/calendar.ics",
            f"cal/{row['id']}.ics",
        ):
            calendars.setdefault(path, []).append(row["id"])
    for path, ids in calendars.items():
        content = fetch(path, "text/calendar")
        if content != (public / path).read_bytes():
            raise ValueError(f"Stale {path}")
        events = [
            block.splitlines()
            for block in content.decode().split("BEGIN:VEVENT\r\n")[1:]
        ]
        for mid in ids:
            uid = f"UID:meeting-{mid}@southcounty-agenda"
            matches = [event for event in events if uid in event]
            if len(matches) != 1 or "STATUS:CANCELLED" not in matches[0]:
                raise ValueError(f"Missing cancellation in {path} for {mid}")

    for path in ("robots.txt", "llms.txt"):
        if fetch(path, "text/plain") != (public / path).read_bytes():
            raise ValueError(f"Stale {path}")

    missing = "missing-" + os.environ.get("GITHUB_RUN_ID", "weekly-check")
    if client.get(missing).status_code != 404:
        raise ValueError("Unknown paths must return 404")

    history = public / "history/index.html"
    if history.is_file():
        live_history = BeautifulSoup(
            fetch("history/", "text/html"), "html.parser", from_encoding="utf-8"
        )
        saved_history = BeautifulSoup(history.read_text(), "html.parser")
        if live_history.select("script") != saved_history.select("script"):
            raise ValueError("Stale historical filings")

    # Check recent weekly HTML even when the edition title hasn't changed.
    paths = ["", f"archive/{week}/"]
    if (public / "coming-up/index.html").exists():
        paths.append("coming-up/")
    paths.extend(dict.fromkeys(f"meetings/{r['id']}/" for r in samples))
    for path in paths:
        live = BeautifulSoup(
            fetch(path, "text/html"), "html.parser", from_encoding="utf-8"
        )
        saved = BeautifulSoup((public / path / "index.html").read_text(), "html.parser")
        for selector in (
            "title",
            ".row",
            "main time",
            "main article",
            "main .pastlist",
            'script[type="application/ld+json"]',
            'link[rel="canonical"]',
        ):
            if live.select(selector) != saved.select(selector):
                raise ValueError(f"Stale {selector} at /{path}")
        if cancellations and path != "coming-up/":
            graph = json.loads(
                live.select_one('script[type="application/ld+json"]').string
            )["@graph"]
            statuses = {event["url"]: event.get("eventStatus") for event in graph}
            for row in cancellations:
                detail = f"meetings/{row['id']}/"
                if path.startswith("meetings/") and path != detail:
                    continue
                selector = "main article" if path == detail else f"#meeting-{row['id']}"
                badge = live.select_one(selector + " .badge")
                if (
                    not badge
                    or badge.get_text(strip=True) != "Canceled"
                    or statuses.get(row["url"]) != "https://schema.org/EventCancelled"
                ):
                    raise ValueError(f"Missing cancellation for {row['id']} at /{path}")
    verify_councils(fetch, public)
    # The email links here, so it must be live before delivery starts.
    digests = public / "digest"
    for page in [
        *digests.glob("index.html"),
        *sorted(digests.glob("*/index.html"))[-1:],
    ]:
        route = page.parent.relative_to(public).as_posix() + "/"
        if fetch(route, "text/html") != page.read_bytes():
            raise ValueError(f"Stale Sunday edition at /{route}")
    for row in cancellations:
        print(
            f"Verified cancellation on listing, archive, detail page, RSS and structured data: {row['url']}"
        )


if __name__ == "__main__":
    with httpx.Client(
        base_url=os.environ["SITE_URL"].rstrip("/") + "/", timeout=15
    ) as client:
        verify(client, Path(os.environ["PUBLISH_DIR"]))
