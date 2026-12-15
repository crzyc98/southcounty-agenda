import copy
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
import yaml
from bs4 import BeautifulSoup

from sca import events
from sca.build.council import build as build_council

EASTERN = ZoneInfo("America/New_York")
FIXTURES = Path("tests/fixtures/events")
NOW = datetime(2026, 12, 13, 18, 0, tzinfo=EASTERN)


def feed_by_id(fid):
    return next(f for f in events.FEEDS if f["id"] == fid)


def saved_state(now=NOW):
    payloads = {
        feed_by_id("sk-library-peacedale")["url"]: (
            FIXTURES / "skpl_libcal.ics"
        ).read_text(),
        feed_by_id("nk-events")["url"]: (FIXTURES / "nk_events.xml").read_text(),
        feed_by_id("ri-land-trust-council")["url"]: (
            FIXTURES / "rilandtrusts.ics"
        ).read_text(),
    }
    subset = [
        feed_by_id("sk-library-peacedale"),
        feed_by_id("nk-events"),
        feed_by_id("ri-land-trust-council"),
    ]
    return events.refresh(subset, {}, lambda url: payloads[url], now=now), subset


def test_ingests_verified_library_recreation_and_land_trust_feeds():
    state, subset = saved_state()
    items, sources = events.active_events(state, NOW, feeds=subset)
    assert len(sources) == 3 and all(not s["failed"] for s in sources)
    # Dec 1 expired Scavenger Hunt is dropped; 4 library + 1 NK + 2 land trust survive.
    assert len(items) == 7
    assert {i["category"] for i in items} == {"library", "recreation", "land-trust"}
    assert not any("Scavenger Hunt" in i["title"] for i in items)

    nk = next(i for i in items if i["town"] == "North Kingstown")
    assert nk["title"] == "Learn to Compost FREE COURSE"
    assert nk["date"] == "2026-12-16"
    assert nk["url"] == "https://www.northkingstownri.gov/Calendar.aspx?EID=2239"

    lib = next(i for i in items if i["category"] == "library")
    assert lib["url"].startswith("https://skpl.libcal.com/event/")

    lt = next(i for i in items if i["category"] == "land-trust")
    assert lt["url"].startswith("https://rilandtrusts.org/event/")
    assert lt["date"] == "2027-01-05"


def test_filter_events_by_town_date_and_category():
    state, subset = saved_state()
    items, _ = events.active_events(state, NOW, feeds=subset)

    assert len(events.filter_events(items, town="South Kingstown")) == 4
    assert len(events.filter_events(items, town="North Kingstown")) == 1
    assert len(events.filter_events(items, category="land-trust")) == 2
    assert len(events.filter_events(items, on_date="2026-12-14")) == 3
    assert (
        len(events.filter_events(items, date_from="2026-12-15", date_to="2026-12-17"))
        == 2
    )
    assert (
        len(
            events.filter_events(
                items,
                town="South Kingstown",
                category="library",
                on_date="2026-12-15",
            )
        )
        == 1
    )
    with pytest.raises(ValueError, match="Unsupported category"):
        events.filter_events(items, category="politics")


def test_cancellation_suppression_for_ics_and_rss():
    lib_feed = feed_by_id("sk-library-peacedale")
    ics = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
DTSTART:20261218T150000Z
DTEND:20261218T160000Z
STATUS:CANCELLED
SUMMARY:Winter Craft Hour
UID:cancel-status
URL:https://skpl.libcal.com/event/1
END:VEVENT
BEGIN:VEVENT
DTSTART:20261218T170000Z
DTEND:20261218T180000Z
SUMMARY:CANCELED: Storytime
UID:cancel-title
URL:https://skpl.libcal.com/event/2
END:VEVENT
BEGIN:VEVENT
DTSTART:20261218T190000Z
DTEND:20261218T200000Z
SUMMARY:Open Chess Club
UID:keep-me
URL:https://skpl.libcal.com/event/3
END:VEVENT
END:VCALENDAR
"""
    parsed_ics = events.parse_feed(ics, lib_feed)
    assert [e["title"] for e in parsed_ics] == ["Open Chess Club"]

    nk_feed = feed_by_id("nk-events")
    rss = """<?xml version="1.0"?><rss version="2.0" xmlns:calendarEvent="https://www.northkingstownri.gov/Calendar.aspx"><channel>
<title>Events</title>
<item>
  <title>Cancelled - Holiday Walk</title>
  <link>https://www.northkingstownri.gov/Calendar.aspx?EID=999</link>
  <calendarEvent:EventDates>December 18, 2026</calendarEvent:EventDates>
  <calendarEvent:EventTimes>02:00 PM - 04:00 PM</calendarEvent:EventTimes>
</item>
<item>
  <title>Winter Trail Walk</title>
  <link>https://www.northkingstownri.gov/Calendar.aspx?EID=1000</link>
  <calendarEvent:EventDates>December 18, 2026</calendarEvent:EventDates>
  <calendarEvent:EventTimes>02:00 PM - 04:00 PM</calendarEvent:EventTimes>
</item>
</channel></rss>"""
    parsed_rss = events.parse_feed(rss, nk_feed)
    assert [e["title"] for e in parsed_rss] == ["Winter Trail Walk"]


def test_expiry_and_stale_or_failed_feed_suppression():
    state, subset = saved_state(now=NOW)

    # Advancing time past Dec 16 drops the Dec 14-16 events while keeping Jan 2027.
    later = datetime(2026, 12, 17, 12, 0, tzinfo=EASTERN)
    # Keep checked fresh for the expiry check.
    fresh_state = {
        fid: {**entry, "checked": (later - timedelta(hours=2)).isoformat()}
        for fid, entry in state.items()
    }
    remaining, _ = events.active_events(fresh_state, later, feeds=subset)
    assert len(remaining) == 2
    assert all(e["category"] == "land-trust" for e in remaining)

    # Stale feed (checked > MAX_AGE ago) suppresses all its entries while keeping source link.
    stale_state = copy.deepcopy(state)
    stale_state["nk-events"]["checked"] = (
        NOW - events.MAX_AGE - timedelta(minutes=1)
    ).isoformat()
    active, sources = events.active_events(stale_state, NOW, feeds=subset)
    assert not any(e["town"] == "North Kingstown" for e in active)
    nk_src = next(s for s in sources if s["id"] == "nk-events")
    assert (
        nk_src["failed"] is True
        and nk_src["url"] == feed_by_id("nk-events")["organizer_url"]
    )

    # Failed HTTP fetch drops items for that feed only and retains previous checked stamp.
    def flaky(url):
        if "skpl.libcal.com" in url:
            raise httpx.ConnectError("down")
        if "northkingstownri.gov" in url:
            return (FIXTURES / "nk_events.xml").read_text()
        return (FIXTURES / "rilandtrusts.ics").read_text()

    after_fail = events.refresh(subset, state, flaky, now=NOW + timedelta(hours=1))
    assert after_fail["sk-library-peacedale"]["failed"] is True
    assert after_fail["sk-library-peacedale"]["items"] == []
    assert after_fail["sk-library-peacedale"]["checked"] == NOW.isoformat()
    assert len(after_fail["nk-events"]["items"]) == 1


def test_validate_rejects_off_host_or_unsafe_links():
    feed = feed_by_id("nk-events")
    base = {
        "id": "1",
        "title": "Community Skate",
        "town": "North Kingstown",
        "category": "recreation",
        "organizer": "North Kingstown Recreation",
        "starts": "2026-12-18T14:00:00-05:00",
        "ends": "2026-12-18T16:00:00-05:00",
        "url": "https://www.northkingstownri.gov/Calendar.aspx?EID=1",
    }
    assert events.validate(base, feed)["title"] == "Community Skate"
    for bad in [
        {**base, "url": "https://ads.example.com/click"},
        {**base, "url": "http://www.northkingstownri.gov/Calendar.aspx?EID=1"},
        {**base, "url": "javascript:alert(1)"},
        {**base, "title": "CANCELED: Community Skate"},
        {**base, "ends": "2026-12-18T13:00:00-05:00"},
    ]:
        with pytest.raises(ValueError):
            events.validate(bad, feed)


def test_council_build_renders_filterable_events_page_behind_switch(tmp_path):
    settings = copy.deepcopy(yaml.safe_load(Path("config/pilot.yaml").read_text()))
    root = tmp_path / "pilot"
    root.mkdir()
    (root / "state.json").write_text(json.dumps({"documents": {}}))
    state, _ = saved_state()
    (root / "events.json").write_text(json.dumps(state))

    # Switched off: no events page or nav link.
    settings["content"]["events"] = False
    out_off = tmp_path / "off"
    build_council(root, out_off, date(2026, 12, 13), settings, now=NOW)
    assert not (out_off / "events/index.html").exists()
    assert "events/index.html" not in (out_off / "index.html").read_text()

    # Enabled: filterable page renders with verified organizer links and no forbidden text.
    settings["content"]["events"] = True
    # The switch alone does nothing until the accuracy gate has passed.
    out_gated = tmp_path / "gated"
    build_council(root, out_gated, date(2026, 12, 13), settings, now=NOW)
    assert not (out_gated / "events/index.html").exists()
    (root / "accuracy.json").write_text(json.dumps({"passed_on": "2027-01-11"}))
    out_on = tmp_path / "on"
    build_council(root, out_on, date(2026, 12, 13), settings, now=NOW)
    page_path = out_on / "events/index.html"
    assert page_path.exists()
    assert "events/index.html" in (out_on / "index.html").read_text()

    html = page_path.read_text()
    page = BeautifulSoup(html, "html.parser")
    cards = page.select(".event-card")
    assert len(cards) == 7
    assert {c["data-category"] for c in cards} == {
        "library",
        "recreation",
        "land-trust",
    }
    assert {c["data-town"] for c in cards} == {
        "North Kingstown",
        "South Kingstown",
        "Washington County",
    }
    assert page.select_one("#filter-town")
    assert page.select_one("#filter-category")
    assert page.select_one("#filter-date")
    assert not re.search(r"\bofficial\b", page.text, re.IGNORECASE)
    assert not re.search(
        r"github|crzyc|pages\.dev|author|generator", html, re.IGNORECASE
    )


def test_collection_skips_meetings_and_distant_events_and_keeps_address_lines():
    def vevent(title, day):
        return (
            f"BEGIN:VEVENT\nUID:{title}\nSUMMARY:{title}\nDTSTART:{day}T150000Z\n"
            f"DTEND:{day}T160000Z\nURL:https://skpl.libcal.com/event/1\nEND:VEVENT\n"
        )

    feed = feed_by_id("sk-library-peacedale")
    ics = (
        "BEGIN:VCALENDAR\n"
        + vevent("Family Storytime", "20270107")
        + vevent("Family Storytime in spring", "20270401")
        + vevent("Library Board of Trustees Monthly Meeting", "20270105")
        + "END:VCALENDAR"
    )
    state = events.refresh([feed], {}, lambda url: ics, now=NOW)
    assert [e["title"] for e in state[feed["id"]]["items"]] == ["Family Storytime"]

    items, _ = events.active_events(*saved_state()[:1], NOW)
    nk = next(i for i in items if i["town"] == "North Kingstown")
    assert nk["location"] == "80 Boston Neck Road, North Kingstown, RI 02852"


def test_publication_switches_sit_where_the_code_reads_them():
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    assert {"digest", "events"} <= settings["content"].keys()
    assert not {"digest", "events"} & settings["email"].keys()
