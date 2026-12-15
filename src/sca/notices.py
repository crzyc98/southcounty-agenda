"""Dated town notices. Keep independent check history for each listing."""

from datetime import UTC, datetime, timedelta
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import httpx

from sca import bid_notices, notice_sources

EASTERN = ZoneInfo("America/New_York")
# The two scheduled checks are up to 19 hours apart. Don't keep listing
# details indefinitely if the entire refresh workflow stops running.
MAX_AGE = timedelta(days=1)


def sources(town):
    for provider, label in (
        (bid_notices, "Town bids"),
        (notice_sources, "Town notices"),
    ):
        for url in provider.SOURCES.get(town, ()):
            yield url, label, provider.fetch_notices


def instant(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Notice time needs an offset")
    return stamp.astimezone(EASTERN)


def validate(item, source):
    if not isinstance(item["url"], str):
        raise TypeError("Invalid notice link")
    link = urlsplit(item["url"])
    start, end = instant(item["starts"]), instant(item["ends"])
    host = urlsplit(source).hostname.removeprefix("www.")
    if (
        link.scheme != "https"
        or link.netloc not in (host, "www." + host)
        or not link.path.strip("/")
        or any(c.isspace() or c == "\\" for c in item["url"])
        or item["kind"] not in ("hearing", "bid", "road closure")
        or start > end
        or (start == end and item["kind"] != "hearing")
    ):
        raise ValueError("Invalid notice, dates or town link")
    for key in ("issuer", "area"):
        text = item[key]
        if (
            not isinstance(text, str)
            or not text.strip()
            or any(c in text for c in "<>@")
        ):
            raise ValueError("Missing or invalid issuer or affected area")
    return {
        key: item[key] for key in ("kind", "issuer", "area", "starts", "ends", "url")
    }


def refresh(towns, previous, get, now=None):
    """Replace each source independently. A failed check retains no notice text."""
    state = {}
    for town, config in towns.items():
        if not config.get("enabled") or not config.get("coverage"):
            continue
        for url, _, fetch in sources(town):
            try:
                rows = [validate(row, url) for row in fetch(town, url, get)]
                checked = now or datetime.now(EASTERN).replace(microsecond=0)
                state[url] = {
                    "checked": checked.isoformat(),
                    "failed": False,
                    "items": [row for row in rows if instant(row["ends"]) > checked],
                }
            except (
                httpx.HTTPError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                OverflowError,
            ) as exc:
                print(f"Notice check failed for {url}: {type(exc).__name__}")
                state[url] = {
                    "checked": previous.get(url, {}).get("checked"),
                    "failed": True,
                    "items": [],
                }
    return state


def display(stamp):
    return f"{stamp:%b} {stamp.day}, {stamp:%Y} at {stamp.hour % 12 or 12}:{stamp:%M %p %Z}"


def for_town(state, town, now):
    """Recheck saved data before rendering. Source links come from configuration."""
    result = []
    for url, label, _ in sources(town):
        if url not in state:
            continue
        saved = state[url]
        source = {
            "url": urljoin(url, "/CivicAlerts.aspx")
            if urlsplit(url).path == "/RSSFeed.aspx"
            else url,
            "label": label,
            "checked": None,
            "failed": True,
            "items": [],
        }
        result.append(source)
        try:
            checked = instant(saved["checked"])
            if checked > now:
                continue
            source["checked"] = display(checked)
            stale = (checked.astimezone(UTC) + MAX_AGE).astimezone(EASTERN)
            if saved["failed"] is not False or now >= stale:
                continue
            rows = []
            for raw in saved["items"]:
                item = validate(raw, url)
                end = instant(item["ends"])
                if end <= now:
                    continue
                rows.append(
                    {
                        **item,
                        "starts": display(instant(item["starts"])),
                        "ends": display(end),
                        "closes": end.isoformat(),
                        "expires": min(end, stale).isoformat(),
                    }
                )
            source.update(
                failed=False, items=sorted(rows, key=lambda row: row["expires"])
            )
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
    return result
