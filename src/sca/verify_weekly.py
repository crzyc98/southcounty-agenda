"""Compare public discovery routes with the exact weekly build being deployed."""

import json
import os
from pathlib import Path

import httpx
from bs4 import BeautifulSoup
from defusedxml.ElementTree import fromstring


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

    for path in ("sitemap.xml", "feed.xml"):
        content = fetch(path, "application/xml", "text/xml", "application/rss+xml")
        fromstring(content)
        if content != (public / path).read_bytes():
            raise ValueError(f"Stale {path}")

    for path in ("robots.txt", "llms.txt"):
        if fetch(path, "text/plain") != (public / path).read_bytes():
            raise ValueError(f"Stale {path}")

    missing = "missing-" + os.environ.get("GITHUB_RUN_ID", "weekly-check")
    if client.get(missing).status_code != 404:
        raise ValueError("Unknown paths must return 404")

    # Check recent weekly HTML even when the edition title hasn't changed.
    paths = ["", f"archive/{week}/"]
    if (public / "coming-up/index.html").exists():
        paths.append("coming-up/")
    for record in export["meetings"]:
        path = f"meetings/{record['id']}/"
        if (public / path / "index.html").exists():
            paths.append(path)
            break
    for path in paths:
        live = BeautifulSoup(
            fetch(path, "text/html"), "html.parser", from_encoding="utf-8"
        )
        saved = BeautifulSoup((public / path / "index.html").read_text(), "html.parser")
        for selector in (
            "title",
            ".row",
            "main time",
            "main .pastlist",
            'script[type="application/ld+json"]',
            'link[rel="canonical"]',
        ):
            if live.select(selector) != saved.select(selector):
                raise ValueError(f"Stale {selector} at /{path}")


if __name__ == "__main__":
    with httpx.Client(
        base_url=os.environ["SITE_URL"].rstrip("/") + "/", timeout=15
    ) as client:
        verify(client, Path(os.environ["PUBLISH_DIR"]))
