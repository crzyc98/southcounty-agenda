from datetime import datetime, timedelta

import httpx
import pytest
from bs4 import BeautifulSoup

from sca import notices
from sca.build.council import build
from sca.daily import save

TOWN = "North Kingstown"
BASE = "https://www.northkingstownri.gov"
BIDS = BASE + "/Bids.aspx"
NEWS = BASE + "/RSSFeed.aspx?ModID=1&CID=All-0"
NOW = datetime.fromisoformat("2026-12-14T09:00:00-05:00")
TOWNS = {TOWN: {"enabled": True, "coverage": ["Planning Commission"]}}
ROW = {
    "kind": "road closure",
    "issuer": "Town of North Kingstown",
    "area": "Main Street",
    "starts": "2026-12-14T08:00:00-05:00",
    "ends": "2026-12-14T18:00:00-05:00",
    "url": BASE + "/CivicAlerts.aspx?AID=7",
}


@pytest.fixture
def refresh(monkeypatch):
    def fetch(town, url, get):
        assert town == TOWN
        return get(url)

    for module, url in ((notices.bid_notices, BIDS), (notices.notice_sources, NEWS)):
        monkeypatch.setattr(module, "SOURCES", {TOWN: [url]})
        monkeypatch.setattr(module, "fetch_notices", fetch)

    def run(rows, previous=None, now=NOW):
        def get(url):
            if url == BIDS:
                return [
                    ROW
                    | {
                        "kind": "bid",
                        "area": "Town Hall",
                        "url": BASE + "/bids.aspx?bidID=4",
                    }
                ]
            if rows is None:
                raise httpx.ReadTimeout("private error")
            return rows

        return notices.refresh(TOWNS, previous or {}, get, now)

    return run


def page(root, state, now=NOW, previews=True):
    save(root / "state.json", {"documents": {}})
    save(root / "notices.json", state)
    build(root, root / "out", settings={"towns": TOWNS}, now=now, previews=previews)
    html = (root / "out/north-kingstown/index.html").read_text()
    return BeautifulSoup(html, "html.parser")


def test_failure_withdraws_only_that_source_and_recovery_replaces_it(tmp_path, refresh):
    saved = refresh([ROW])
    before = page(tmp_path, saved)
    assert len(before.select(".dated-notice[hidden]")) == 2
    assert "setTimeout" in before.select_one(".town-notices script").string
    assert before.select(".dated-notice h3 a")[1]["href"] == ROW["url"]
    assert "Town of North Kingstown" in before.text
    assert "6:00 PM EST" in before.text
    assert not page(tmp_path, saved, previews=False).select(".town-notices")

    later = NOW + timedelta(hours=1)
    failed = refresh(None, saved, later)
    assert failed[NEWS] == {"failed": True, "checked": NOW.isoformat(), "items": []}
    after = page(tmp_path, failed, later)
    source = after.select(".notice-source")[1]
    assert "9:00 AM EST" in source.text
    assert source.a["href"] == BASE + "/CivicAlerts.aspx"
    assert "Town Hall" in after.text
    assert "Main Street" not in str(after) and "private error" not in str(after)
    assert (
        "Last successful"
        not in page(tmp_path, refresh(None)).select(".notice-source")[1].text
    )
    assert refresh([], failed, later)[NEWS] == {
        "failed": False,
        "checked": later.isoformat(),
        "items": [],
    }


@pytest.mark.parametrize(
    "bad",
    [
        {"url": "https://www.northkingstownri.gov.example.com/post"},
        {"url": "https://www.narragansettri.gov/post"},
        {"url": "https://www.northkingstownri.gov@evil.example/post"},
        {"issuer": " "},
        {"area": None},
        {"kind": "rumor"},
        {"starts": "2026-12-14"},
        {"ends": "unknown"},
        {"ends": ROW["starts"]},
    ],
)
def test_invalid_details_fail_closed_at_refresh_and_build(tmp_path, refresh, bad):
    assert refresh([ROW | bad])[NEWS]["failed"]
    state = refresh([ROW])
    state[NEWS]["items"][0].update(bad)
    assert len(page(tmp_path, state).select(".dated-notice")) == 1


def test_expiry_and_missed_run(tmp_path, refresh):
    hearing = ROW | {"kind": "hearing", "starts": ROW["ends"]}
    saved = refresh([hearing])
    assert "Hearing" in page(tmp_path, saved).text
    assert not page(tmp_path, saved, NOW + timedelta(hours=9)).select(".dated-notice")
    future = refresh([ROW | {"ends": "2027-01-01T00:00:00-05:00"}])
    assert (
        page(tmp_path, future).select(".dated-notice")[1]["data-expires"]
        == "2026-12-15T09:00:00-05:00"
    )
    assert not page(tmp_path, future, NOW + timedelta(days=1)).select(".dated-notice")
