"""Build dated Sunday web archive editions and matching emails from published entries (#34)."""

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from sca.build.site import DEFAULT_BASE, listing, web_url

EASTERN = ZoneInfo("America/New_York")
NEWS_MAX_AGE = timedelta(days=7)
PLAIN_URL = re.compile(r"https?://[^\s<>]+")


def _clean(value):
    return " ".join(str(value or "").split())


def _instant(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Timestamp requires an offset")
    return stamp.astimezone(EASTERN)


def _long_date(day):
    return f"{day:%B} {day.day}, {day.year}"


def _resolve_published_url(url, base_url, site_root):
    """Validate that a link is a safe web URL and, if internal, exists on disk."""
    full = web_url(urljoin(base_url, url))
    base_parts = urlsplit(base_url)
    parts = urlsplit(full)
    if (
        site_root is not None
        and parts.scheme == base_parts.scheme
        and parts.netloc == base_parts.netloc
        and parts.path.startswith(base_parts.path)
    ):
        rel = parts.path.removeprefix(base_parts.path).lstrip("/")
        candidate = site_root / rel
        if candidate.is_dir():
            candidate = candidate / "index.html"
        elif not candidate.exists() and not rel.endswith(".html"):
            candidate = site_root / rel / "index.html"
        if not candidate.exists():
            raise ValueError(f"Unpublished internal link: {full}")
    return full


def _verified_news(entries, now):
    """Allow only linked current headlines (no body text) when news is approved."""
    current = now.astimezone(EASTERN)
    headlines = []
    for entry in entries or ():
        if not isinstance(entry, dict):
            continue
        headline = _clean(entry.get("headline"))
        source = _clean(entry.get("source"))
        published_raw = entry.get("published_at")
        if not headline or not source or not published_raw:
            continue
        try:
            url = web_url(entry.get("url"))
            published = _instant(published_raw)
        except (ValueError, TypeError):
            continue
        if (
            urlsplit(url).scheme != "https"
            or published > current
            or current - published > NEWS_MAX_AGE
        ):
            continue
        headlines.append(
            {
                "headline": headline,
                "source": source,
                "town": _clean(entry.get("town")) or None,
                "date": published.date().isoformat(),
                "url": url,
            }
        )
    headlines.sort(
        key=lambda h: (h["date"], h["source"].lower(), h["headline"].lower()),
        reverse=True,
    )
    return headlines


def build_edition(
    published,
    *,
    edition_date,
    base_url=DEFAULT_BASE,
    now=None,
    site_root=None,
    news_enabled=False,
):
    """Assemble one Sunday edition strictly from already-published records.

    Order:
    1. Upcoming decisions
    2. Open deadlines
    3. Verified outcomes
    4. Upcoming community events
    5. Current news headlines (only when explicitly approved via news_enabled=True)
    """
    day = (
        date.fromisoformat(edition_date)
        if isinstance(edition_date, str)
        else edition_date
    )
    if day.weekday() != 6:
        raise ValueError(
            f"Sunday edition requires a Sunday date, got {day.isoformat()}"
        )
    current = (now or datetime.now(EASTERN)).astimezone(EASTERN)
    base = web_url(base_url).rstrip("/") + "/"
    week_end = day + timedelta(days=7)

    decisions = []
    for row in published.get("decisions", ()):
        if not row.get("published", True):
            continue
        row_day = date.fromisoformat(row["date"])
        if not day <= row_day < week_end:
            continue
        page_url = _resolve_published_url(row["url"], base, site_root)
        source_url = web_url(row["agenda_url"]) if row.get("agenda_url") else None
        decisions.append(
            {
                "town": _clean(row["town"]),
                "body": _clean(row["body"]),
                "date": row_day.isoformat(),
                "when": _clean(row["when"]),
                "summary": _clean(row.get("summary")) or None,
                "url": page_url,
                "agenda_url": source_url,
            }
        )
    decisions.sort(key=lambda d: (d["date"], d["town"], d["body"]))

    deadlines = []
    for row in published.get("deadlines", ()):
        if not row.get("published", True):
            continue
        expires = _instant(row["expires"])
        if expires <= current:
            continue
        link = _resolve_published_url(row["url"], base, site_root)
        deadlines.append(
            {
                "town": _clean(row["town"]),
                "kind": _clean(row.get("kind") or "deadline"),
                "title": _clean(row["title"]),
                "deadline": _clean(row["deadline"]),
                "expires": expires.isoformat(),
                "url": link,
            }
        )
    deadlines.sort(key=lambda d: (d["expires"], d["town"], d["title"]))

    outcomes = []
    for row in published.get("outcomes", ()):
        if row.get("status") != "verified":
            continue
        page_url = _resolve_published_url(row["url"], base, site_root)
        minutes_url = web_url(row["minutes_url"])
        outcomes.append(
            {
                "town": _clean(row["town"]),
                "body": _clean(row["body"]),
                "date": date.fromisoformat(row["date"]).isoformat(),
                "action": _clean(row["action"]),
                "summary": _clean(row["summary"]),
                "proposed_amount": _clean(row.get("proposed_amount")) or None,
                "approved_amount": _clean(row.get("approved_amount")) or None,
                "vote": _clean(row.get("vote")) or None,
                "url": page_url,
                "minutes_url": minutes_url,
            }
        )
    outcomes.sort(key=lambda o: (o["date"], o["town"], o["body"]), reverse=True)

    event_rows = []
    for row in published.get("events", ()):
        if row.get("cancelled"):
            continue
        ends = _instant(row["ends"])
        row_day = date.fromisoformat(row["date"])
        if ends <= current or not day <= row_day < week_end:
            continue
        event_url = web_url(row["url"])
        if urlsplit(event_url).scheme != "https":
            raise ValueError("Event organizer link must use HTTPS")
        event_rows.append(
            {
                "town": _clean(row["town"]),
                "category": _clean(row["category"]),
                "title": _clean(row["title"]),
                "organizer": _clean(row["organizer"]),
                "date": row_day.isoformat(),
                "when": _clean(row["when"]),
                "location": _clean(row.get("location")) or None,
                "url": event_url,
            }
        )
    event_rows.sort(key=lambda e: (e["date"], e["town"], e["title"].lower()))

    news = _verified_news(published.get("news"), current) if news_enabled else []

    towns = sorted(
        {
            *(d["town"] for d in decisions),
            *(d["town"] for d in deadlines),
            *(o["town"] for o in outcomes),
            *(e["town"] for e in event_rows),
            *(n["town"] for n in news if n.get("town")),
            *(_clean(t) for t in published.get("towns", ()) if _clean(t)),
        }
    )
    if not towns:
        raise ValueError("Sunday edition requires at least one covered town")

    edition_url = f"{base}digest/{day.isoformat()}/"
    return {
        "date": day.isoformat(),
        "label": _long_date(day),
        "subject": f"South County Agenda · Sunday Digest · {_long_date(day)}",
        "base_url": base,
        "url": edition_url,
        "archive_url": f"{base}digest/",
        "towns": towns,
        "decisions": decisions,
        "deadlines": deadlines,
        "outcomes": outcomes,
        "events": event_rows,
        "news": news,
        "news_enabled": bool(news_enabled),
    }


def expected_links(edition):
    """Collect the exact set of published content links belonging to an edition."""
    links = set()
    for d in edition["decisions"]:
        links.add(d["url"])
        if d.get("agenda_url"):
            links.add(d["agenda_url"])
    for d in edition["deadlines"]:
        links.add(d["url"])
    for o in edition["outcomes"]:
        links.add(o["url"])
        links.add(o["minutes_url"])
    for e in edition["events"]:
        links.add(e["url"])
    for n in edition["news"]:
        links.add(n["url"])
    return links


def _extract_html_links(html, selector="a[href]", base_url=None):
    soup = BeautifulSoup(html, "html.parser")
    found = set()
    for a in soup.select(selector):
        href = a["href"].strip()
        if base_url and not urlsplit(href).scheme:
            href = urljoin(base_url, href)
        found.add(href)
    return found


def verify_edition_links(edition, web_html, email_html, email_text):
    """Verify web and email carry the exact same published entry links."""
    expected = expected_links(edition)
    web_content_links = _extract_html_links(
        web_html, selector="main .digest-entry a[href]", base_url=edition["url"]
    )
    email_content_links = _extract_html_links(
        email_html, selector=".digest-entry a[href]"
    )
    text_links = set()
    for match in PLAIN_URL.finditer(email_text):
        url = match.group(0).rstrip(".,;]")
        while url.endswith(")") and url.count(")") > url.count("("):
            url = url[:-1]
        text_links.add(url)

    if web_content_links != expected:
        raise ValueError(
            f"Web edition links differ from published entries: "
            f"missing={expected - web_content_links}, extra={web_content_links - expected}"
        )
    if email_content_links != expected:
        raise ValueError(
            f"Email HTML links differ from published entries: "
            f"missing={expected - email_content_links}, extra={email_content_links - expected}"
        )
    allowed_text = expected | {
        edition["url"],
        edition["archive_url"],
        edition["base_url"],
    }
    if not expected.issubset(text_links) or not text_links.issubset(allowed_text):
        raise ValueError(
            f"Plain-text email links differ from published entries: "
            f"missing={expected - text_links}, extra={text_links - allowed_text}"
        )
    return sorted(expected)


def _jinja_env():
    env = Environment(
        loader=FileSystemLoader("templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["listing"] = listing
    return env


def render_edition(edition, *, env=None):
    """Render web edition HTML, email HTML and plain-text email, verifying link parity."""
    env = env or _jinja_env()
    web_html = env.get_template("digest/edition.html").render(
        edition=edition, root="../../", councils=False
    )
    email_html = env.get_template("digest/email.html").render(edition=edition)
    email_text = env.get_template("digest/email.txt").render(edition=edition)
    verify_edition_links(edition, web_html, email_html, email_text)
    return web_html, email_html, email_text


def write_archive(
    edition,
    *,
    site_output=Path("site"),
    email_output=Path("pilot/digest"),
    archive_store=Path("pilot/digest/editions.json"),
):
    """Write a dated Sunday web edition, retain all prior dated editions, and emit email files."""
    env = _jinja_env()
    web_html, email_html, email_text = render_edition(edition, env=env)

    # Retain dated edition metadata without dropping older editions.
    stored = {}
    if archive_store.exists():
        for entry in json.loads(archive_store.read_text()):
            stored[entry["date"]] = entry
    stored[edition["date"]] = {
        "date": edition["date"],
        "label": edition["label"],
        "url": edition["url"],
        "towns": edition["towns"],
        "counts": {
            "decisions": len(edition["decisions"]),
            "deadlines": len(edition["deadlines"]),
            "outcomes": len(edition["outcomes"]),
            "events": len(edition["events"]),
            "news": len(edition["news"]),
        },
    }
    history = [stored[k] for k in sorted(stored, reverse=True)]
    archive_store.parent.mkdir(parents=True, exist_ok=True)
    archive_store.write_text(json.dumps(history, ensure_ascii=False, indent=2) + "\n")

    # Write dated web edition and archive index.
    edition_dir = site_output / "digest" / edition["date"]
    edition_dir.mkdir(parents=True, exist_ok=True)
    (edition_dir / "index.html").write_text(web_html)

    index_html = env.get_template("digest/index.html").render(
        editions=history,
        base_url=edition["base_url"],
        root="../",
        councils=False,
    )
    (site_output / "digest" / "index.html").write_text(index_html)

    # Write matching email edition artifacts privately (HTML, plain text, metadata).
    mail_dir = email_output / edition["date"]
    mail_dir.mkdir(parents=True, exist_ok=True)
    (mail_dir / "email.html").write_text(email_html)
    (mail_dir / "email.txt").write_text(email_text)
    (mail_dir / "edition.json").write_text(
        json.dumps(edition, ensure_ascii=False, indent=2) + "\n"
    )
    return edition_dir / "index.html", mail_dir / "email.html", mail_dir / "email.txt"
