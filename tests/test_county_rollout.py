"""Countywide rollout switches and source-failure fallback (#37)."""

import copy
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml
from bs4 import BeautifulSoup
from panel_helpers import approve

from sca import daily
from sca.build import council
from sca.build.site import build_site
from sca.sources import ri

EASTERN = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=EASTERN)
SITE_DATA = Path(__file__).parent / "fixtures/site"

ROLLOUT_TOWNS = {
    "New Shoreham": 2160,
    "Richmond": 3138,
    "Hopkinton": 1479,
    "Exeter": 1182,
}
ACTIVE_TOWNS = {
    "Charlestown",
    "North Kingstown",
    "Westerly",
    "Narragansett",
    "South Kingstown",
}


def _load_configs():
    return (
        yaml.safe_load(Path("config/pilot.yaml").read_text()),
        yaml.safe_load(Path("config/towns.yaml").read_text()),
    )


def _state_html(rows):
    body = "".join(
        f'<tr><td><span id="hdnCompletedDateSeq">{stamp}</span>'
        f'<a href="/OpenMeetingsPublic/OpenMeetingDashboard?EntityID={entity}'
        f'&MeetingID={mid}">{name}</a></td></tr>'
        for stamp, entity, mid, name in rows
    )
    return f'<table id="lstUpcomingMeetings"><tbody>{body}</tbody></table>'.encode()


def _detail_html(pdf_path, *, filed="Dec 14 2026, 02:30PM", annual=False):
    escaped = pdf_path.replace("\\", "\\\\")
    calendar = "Annual Calendar: Yes" if annual else "Annual Calendar: No"
    return (
        f"<html><body><p>{calendar}</p>"
        f"""<a onclick="DownloadMeetingFiles('{escaped}')">Agenda filed on {filed}</a>"""
        "</body></html>"
    ).encode()


def test_all_nine_towns_have_switches_and_rollout_towns_start_disabled():
    settings, towns = _load_configs()
    assert set(settings["towns"]) == set(towns)
    assert len(settings["towns"]) == 9

    for town in ACTIVE_TOWNS:
        assert settings["towns"][town]["enabled"] is True

    for town, entity in ROLLOUT_TOWNS.items():
        cfg = settings["towns"][town]
        assert cfg["enabled"] is False
        assert not cfg.get("coverage")  # lighter coverage: town council only
        assert towns[town]["council"] == {"platform": "State", "entity": entity}


def test_disabled_rollout_towns_stay_silent_and_hidden(tmp_path, monkeypatch):
    settings, towns = _load_configs()
    discovered = []

    def fake_discover(town, config, get, start, end, board=daily.BOARD):
        discovered.append((town, board))
        return []

    monkeypatch.setattr(daily, "discover", fake_discover)
    monkeypatch.setattr(daily, "state_filings", lambda *_: {})

    status = daily.run(settings, towns, lambda _: b"", NOW, tmp_path)
    assert set(status["towns"]) == ACTIVE_TOWNS
    assert {town for town, _ in discovered} == ACTIVE_TOWNS
    assert status["alerts"] == []

    out = tmp_path / "site-council"
    council.build(tmp_path, out, NOW.date(), settings)
    home = BeautifulSoup((out / "index.html").read_text(), "html.parser")
    nav_towns = {a.text for a in home.select("nav a")}
    for town in ROLLOUT_TOWNS:
        assert town not in nav_towns
        assert not (out / council.slug(town)).exists()


@pytest.mark.parametrize("town,entity", list(ROLLOUT_TOWNS.items()))
def test_enabling_a_rollout_town_discovers_only_its_council_from_state(
    town, entity, tmp_path, monkeypatch
):
    settings, towns = _load_configs()
    settings = copy.deepcopy(settings)
    for name in settings["towns"]:
        settings["towns"][name]["enabled"] = name == town

    mid = 900000 + entity
    annual_mid = mid + 1
    wrong_entity_mid = mid + 2
    other_board_mid = mid + 3
    pdf_path = f"\\Notices\\{entity}\\2026\\574001.pdf"
    pdf_url = (
        f"{ri.BASE}/Common/DownloadMeetingFiles?"
        f"FilePath=%5CNotices%5C{entity}%5C2026%5C574001.pdf"
    )
    pages = {
        ri.BASE + "/openmeetings": _state_html(
            [
                ("20261221183000", entity, mid, f"{town} Town Council"),
                ("20261222183000", entity, annual_mid, f"{town} Town Council"),
                (
                    "20261223183000",
                    entity + 99,
                    wrong_entity_mid,
                    f"{town} Town Council",
                ),
                (
                    "20261221190000",
                    entity + 1,
                    other_board_mid,
                    f"{town} Planning Board",
                ),
            ]
        ),
        f"{ri.BASE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID={mid}": _detail_html(
            pdf_path
        ),
        f"{ri.BASE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID={annual_mid}": _detail_html(
            pdf_path, annual=True
        ),
        pdf_url: b"%PDF-1.4 sample council agenda",
    }

    monkeypatch.setattr(
        daily,
        "extract",
        lambda data, row: {
            "text": f"{town} Town Council agenda for {row['date']}",
            "items": ["1. Call to Order", "2. Budget resolution"],
            "method": "pdf_text",
        },
    )

    status = daily.run(settings, towns, pages.__getitem__, NOW, tmp_path)
    assert list(status["towns"]) == [town]
    assert status["towns"][town]["ok"] is True
    assert status["towns"][town]["new"] == 1
    assert status["alerts"] == []
    assert status["counts"]["awaiting_draft"] == 1

    queue = json.loads((tmp_path / "queue.json").read_text())
    assert len(queue) == 1
    assert queue[0]["town"] == town
    assert queue[0]["body"] == f"{town} Town Council"
    assert queue[0]["date"] == "2026-12-21"
    assert queue[0]["time"] == "18:30"

    out = tmp_path / "site-council"
    council.build(tmp_path, out, NOW.date(), settings)
    assert (out / council.slug(town) / "index.html").is_file()


def test_disabling_town_withdraws_preview_and_keeps_source_link(tmp_path):
    settings, _ = _load_configs()
    settings = copy.deepcopy(settings)
    url = "https://opengov.sos.ri.gov/Common/DownloadMeetingFiles?FilePath=a.pdf"
    state_url = "https://opengov.sos.ri.gov/OpenMeetingsPublic/OpenMeetingDashboard?EntityID=3138&MeetingID=1097095"
    version = "a" * 64
    doc = {
        "town": "Richmond",
        "body": "Richmond Town Council",
        "date": "2026-12-21",
        "time": "18:00",
        "url": url,
        "sha256": version,
        "versions": [{"sha256": version, "seen": "2026-12-16T09:00:00-05:00"}],
        "state": {"source": state_url, "time": "18:00"},
        "status": "awaiting_manual_review",
        "drafter": "model-a",
        "preview": {
            "source_version": version,
            "overview": ["The council will consider a road contract."],
            "evidence": ["Road contract"],
            "items": [
                {
                    "line": "1. Call to Order",
                    "evidence": "1. Call to Order",
                    "kind": "title_only",
                },
                {
                    "line": "A road contract.",
                    "evidence": "Road contract",
                    "kind": "summary",
                },
            ],
            "terms": {},
            "tags": ["roads"],
            "generated_on": "2026-12-16",
            "prompt": "preview-v1",
            "label": "AI-generated preview. May contain errors.",
        },
    }
    (tmp_path / "text").mkdir()
    (tmp_path / "text" / f"{version}.json").write_text(
        json.dumps({"items": ["1. Call to Order", "2. Road contract"]})
    )
    (tmp_path / "state.json").write_text(json.dumps({"documents": {url: doc}}))
    approve(tmp_path, version, None, NOW)

    settings["towns"]["Richmond"]["enabled"] = True
    on_dir = tmp_path / "on"
    council.build(tmp_path, on_dir, NOW.date(), settings)
    on_page = BeautifulSoup(
        (on_dir / "richmond/2026-12-21-1800/index.html").read_text(), "html.parser"
    )
    assert "road contract" in on_page.text.lower()
    assert on_page.select_one(".btn.main")["href"] == url

    settings["towns"]["Richmond"]["enabled"] = False
    off_dir = tmp_path / "off"
    council.build(tmp_path, off_dir, NOW.date(), settings)
    off_page = BeautifulSoup(
        (off_dir / "richmond/2026-12-21-1800/index.html").read_text(), "html.parser"
    )
    assert "road contract" not in off_page.text.lower()
    assert "No preview yet" in off_page.text
    assert off_page.select_one(".btn.main")["href"] == url


def test_countywide_source_failures_preserve_all_nine_towns_weekly_listings(
    tmp_path, monkeypatch
):
    settings, towns = _load_configs()
    settings = copy.deepcopy(settings)
    for cfg in settings["towns"].values():
        cfg["enabled"] = True

    failing_towns = {"Exeter", "Hopkinton", "New Shoreham", "Charlestown"}

    def fake_discover(town, config, get, start, end, board=daily.BOARD):
        if town in failing_towns:
            raise RuntimeError("upstream 500")
        return []

    monkeypatch.setattr(daily, "discover", fake_discover)
    monkeypatch.setattr(daily, "state_filings", lambda *_: {})

    status = daily.run(settings, towns, lambda _: b"", NOW, tmp_path)
    assert len(status["towns"]) == 9
    for town in failing_towns:
        assert status["towns"][town]["ok"] is False
    for town in set(towns) - failing_towns:
        assert status["towns"][town]["ok"] is True
    assert len(status["alerts"]) == len(failing_towns)

    # Weekly listings and town pages across all nine towns stay intact even when
    # council sources fail.
    site_out = tmp_path / "public"
    published = {}
    council.build(
        tmp_path, site_out / "council", NOW.date(), settings, published=published
    )
    build_site(
        data=SITE_DATA,
        output=site_out,
        base="https://example.org/",
        councils=True,
        published=published,
    )
    towns_index = BeautifulSoup(
        (site_out / "towns/index.html").read_text(), "html.parser"
    )
    assert len(towns_index.select(".townlist a")) == 9
    for town in towns:
        assert (site_out / "towns" / council.slug(town) / "index.html").is_file()
        assert (site_out / "towns" / council.slug(town) / "feed.xml").is_file()
    home = BeautifulSoup((site_out / "index.html").read_text(), "html.parser")
    assert len(home.select(".row")) == 48
    assert all(row.select_one("a.src")["href"] for row in home.select(".row"))
