"""Beach and shellfishing closure links to live state agency status (#44)."""

import copy
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from bs4 import BeautifulSoup

from sca import closures
from sca.build import council

EASTERN = ZoneInfo("America/New_York")
NOW = datetime(2027, 7, 15, 10, 0, tzinfo=EASTERN)


def _settings(*, enabled=True):
    settings = copy.deepcopy(yaml.safe_load(Path("config/pilot.yaml").read_text()))
    settings["content"]["closures"] = enabled
    return settings


def test_closures_switch_is_off_by_default():
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    assert settings["content"]["closures"] is False


def test_only_https_gov_agency_links_are_accepted():
    assert (
        closures.agency_url("https://health.ri.gov/beaches/")
        == "https://health.ri.gov/beaches/"
    )
    assert (
        closures.agency_url("https://dem.ri.gov/shellfish")
        == "https://dem.ri.gov/shellfish"
    )
    assert closures.agency_url("http://health.ri.gov/beaches/") is None  # HTTP rejected
    assert (
        closures.agency_url("https://example.org/beach-status") is None
    )  # non-.gov rejected
    assert closures.agency_url("https://ri.gov.example.com/status") is None


def test_unavailable_silent_and_stale_feeds_never_infer_open():
    sources = [
        # Fresh live feed with explicit closed, open, and blank (must become unknown).
        {
            "agency": "RI Department of Health",
            "category": "beach",
            "status_url": "https://health.ri.gov/beaches/",
            "ok": True,
            "checked_at": (NOW - timedelta(hours=1)).isoformat(),
            "areas": [
                {"name": "Narragansett Town Beach", "status": "open"},
                {
                    "name": "Scarborough Beach",
                    "status": "closed",
                    "note": "Bacteria advisory",
                },
                {"name": "East Matunuck", "status": ""},
            ],
        },
        # Unavailable feed: even if cached areas once said open, all become unknown!
        {
            "agency": "RI Department of Environmental Management",
            "category": "shellfishing",
            "status_url": "https://dem.ri.gov/shellfish",
            "ok": False,
            "checked_at": (NOW - timedelta(minutes=30)).isoformat(),
            "areas": [{"name": "Point Judith Pond", "status": "open"}],
        },
        # Silent feed (ok=True, empty areas): must be marked silent, never open.
        {
            "agency": "RI Coastal Water Monitor",
            "category": "beach",
            "status_url": "https://health.ri.gov/coastal/",
            "ok": True,
            "checked_at": (NOW - timedelta(hours=1)).isoformat(),
            "areas": [],
        },
        # Stale feed (>12h old): cached open areas downgrade to unknown.
        {
            "agency": "RI Shellfish Division",
            "category": "shellfishing",
            "status_url": "https://dem.ri.gov/shellfish-archive",
            "ok": True,
            "checked_at": (NOW - timedelta(hours=24)).isoformat(),
            "areas": [{"name": "Ninigret Pond", "status": "open"}],
        },
        # Non-government URL: rejected.
        {
            "agency": "Local Blog",
            "category": "beach",
            "status_url": "https://beachblog.example.com/status",
            "ok": True,
            "checked_at": NOW.isoformat(),
            "areas": [{"name": "Town Beach", "status": "open"}],
        },
    ]

    result = closures.evaluate(sources, now=NOW)
    assert result["gaps"] == {
        "rejected_non_agency": 1,
        "unavailable_or_silent": 3,
    }
    by_agency = {f["agency"]: f for f in result["feeds"]}

    ridoh = by_agency["RI Department of Health"]
    assert ridoh["state"] == "live"
    statuses = {a["name"]: a["status"] for a in ridoh["areas"]}
    assert statuses == {
        "Narragansett Town Beach": "open",
        "Scarborough Beach": "closed",
        "East Matunuck": "unknown",
    }

    dem = by_agency["RI Department of Environmental Management"]
    assert dem["state"] == "unavailable"
    assert dem["areas"][0]["status"] == "unknown"
    assert "never means open" in dem["notice"].lower()

    silent = by_agency["RI Coastal Water Monitor"]
    assert silent["state"] == "silent"
    assert "never means open" in silent["notice"].lower()

    stale = by_agency["RI Shellfish Division"]
    assert stale["state"] == "stale"
    assert stale["areas"][0]["status"] == "unknown"


def test_refresh_isolates_outages_and_empty_responses():
    specs = [
        {
            "agency": "RI Department of Health",
            "category": "beach",
            "status_url": "https://health.ri.gov/beaches/",
            "feed_url": "https://health.ri.gov/beaches/feed.json",
            "parse": lambda _: [{"name": "Town Beach", "status": "open"}],
        },
        {
            "agency": "RI DEM",
            "category": "shellfishing",
            "status_url": "https://dem.ri.gov/shellfish",
            "feed_url": "https://dem.ri.gov/shellfish/feed.json",
        },
    ]

    def fake_get(url):
        if "health" in url:
            raise ConnectionError("timeout")
        return b""

    refreshed = closures.refresh(specs, fake_get, NOW)
    evaluated = closures.evaluate(refreshed, now=NOW)
    assert all(f["state"] == "unavailable" for f in evaluated["feeds"])
    assert len(evaluated["feeds"]) == 2


def test_council_build_renders_closures_only_when_enabled(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"documents": {}}))
    (tmp_path / "closures.json").write_text(
        json.dumps(
            [
                {
                    "agency": "RI Department of Health",
                    "category": "beach",
                    "status_url": "https://health.ri.gov/beaches/",
                    "ok": False,
                    "checked_at": NOW.isoformat(),
                    "areas": [{"name": "Narragansett Town Beach", "status": "open"}],
                }
            ]
        )
    )

    off_out = tmp_path / "off"
    council.build(tmp_path, off_out, NOW.date(), _settings(enabled=False), now=NOW)
    assert not (off_out / "closures").exists()

    on_out = tmp_path / "on"
    council.build(tmp_path, on_out, NOW.date(), _settings(enabled=True), now=NOW)
    raw = (on_out / "closures/index.html").read_text()
    page = BeautifulSoup(raw, "html.parser")
    assert page.select_one('a[href="https://health.ri.gov/beaches/"]')
    assert "Narragansett Town Beach · unknown" in page.text
    assert "Silence never means open" in page.text
    assert not re.search(
        r"github|crzyc|pages\.dev|author|generator", raw, re.IGNORECASE
    )
    assert not re.search(r"\bofficial\b", page.text, re.IGNORECASE)
    assert "Unofficial" in page.footer.text
