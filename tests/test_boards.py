"""Boards beyond the council: own source, own switch, no credit toward the council gate."""

import copy
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml
from bs4 import BeautifulSoup
from panel_helpers import approve
from test_editorial import DRAFT, ITEMS, SETTINGS, TEXT

from sca import daily
from sca.build import council
from sca.discovery import discover
from sca.sources import ri

NOW = datetime(2026, 12, 12, 7, 13, tzinfo=ZoneInfo("America/New_York"))
BOARD = "Planning Board"
URLS = {
    daily.BOARD: "https://example.org/council.pdf",
    BOARD: "https://example.org/planning.pdf",
}
TOWNS = {town: {"platform": "ClerkBase"} for town in SETTINGS["towns"]}
TOWNS["Westerly"] = {
    "platform": "ClerkBase",
    "boards": {BOARD: {"platform": "State", "state_body": "Westerly Planning Bd."}},
}
COVERED = copy.deepcopy(SETTINGS)
COVERED["towns"]["Westerly"]["coverage"] = [BOARD]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A council and a planning agenda for the same town, day and hour."""
    world = {"bytes": dict.fromkeys(URLS.values(), b"v1"), "broken": set()}
    world["filings"] = {
        ("Westerly", "westerly town council", "2026-12-14"): [
            ("18:00", "https://state/?MeetingID=1")
        ],
        ("Westerly", "westerly planning bd.", "2026-12-14"): [
            ("18:00", "https://state/?MeetingID=2")
        ],
    }

    def discover(town, config, get, start, end, board=daily.BOARD):
        if town != "Westerly":
            return []
        if board in world["broken"]:
            raise ValueError("index moved")
        assert config["platform"] == ("State" if board == BOARD else "ClerkBase")
        return [{"date": "2026-12-14", "time": None, "url": URLS[board]}]

    monkeypatch.setattr(daily, "discover", discover)
    monkeypatch.setattr(
        daily,
        "extract",
        lambda data, row: {"text": TEXT, "items": ITEMS, "method": "pdf_text"},
    )
    monkeypatch.setattr(daily, "state_filings", lambda *_: world["filings"])
    world["run"] = lambda now=NOW, settings=COVERED, offline=False: daily.run(
        settings,
        TOWNS,
        lambda url: url.encode() + world["bytes"][url],
        now,
        tmp_path,
        offline,
    )
    world["docs"] = lambda: {
        board: json.loads((tmp_path / "state.json").read_text())["documents"][url]
        for board, url in URLS.items()
    }
    world["root"] = tmp_path
    return world


def draft(world, board):
    doc = world["docs"]()[board]
    path = world["root"] / "drafts" / f"{doc['sha256']}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        json.dumps({**DRAFT, "drafter": "model-a", "sha256": doc["sha256"]})
    )
    return doc["sha256"][:12]


def test_board_matches_its_own_state_filing_and_switch(world):
    status = world["run"](settings=SETTINGS)
    docs = world["docs"]()
    assert status["towns"]["Westerly"]["documents"] == 2
    assert docs[BOARD]["body"] == "Westerly Planning Board"
    # Same day and hour as the council: only the filed body tells them apart.
    assert docs[BOARD]["state"]["source"].endswith("MeetingID=2")
    assert docs[daily.BOARD]["state"]["source"].endswith("MeetingID=1")
    # Not switched on: the agenda link stands alone and nothing is drafted.
    assert docs[BOARD]["reason"] == "Summaries disabled"
    assert docs[daily.BOARD]["status"] == "awaiting_draft"
    queue = json.loads((world["root"] / "queue.json").read_text())
    assert [q["body"] for q in queue] == ["Westerly Town Council"]

    world["run"](offline=True)
    assert world["docs"]()[BOARD]["status"] == "awaiting_draft"
    queue = json.loads((world["root"] / "queue.json").read_text())
    assert {q["body"] for q in queue} == {
        "Westerly Town Council",
        "Westerly Planning Board",
    }


def test_board_and_council_reviews_each_count(world):
    daily.save(world["root"] / "state.json", {"documents": {}, "towns": {}})
    world["run"]()
    council_draft, board_draft = draft(world, daily.BOARD), draft(world, BOARD)
    world["run"](offline=True)
    root = world["root"]
    assert approve(root, board_draft, 3, NOW)["qualified"] == 1
    assert world["docs"]()[BOARD]["status"] == "reviewed"
    assert approve(root, council_draft, 3, NOW)["qualified"] == 2

    world["bytes"][URLS[BOARD]] = b"v2"
    world["run"](NOW + timedelta(hours=5))
    doc = world["docs"]()[BOARD]
    assert doc["revised"] and "preview" not in doc
    assert doc["status"] == "awaiting_draft"
    redraft = draft(world, BOARD)
    world["run"](offline=True)
    failed = daily.review(root, redraft, 3, ["rule 1: wrong"], NOW)
    assert failed["qualified"] == 2
    assert world["docs"]()[BOARD]["status"] == "awaiting_draft"


def test_unavailable_board_source_leaves_council_and_links_intact(world):
    world["run"]()
    world["broken"] = {BOARD}
    del world["filings"][("Westerly", "westerly planning bd.", "2026-12-14")]
    status = world["run"](NOW + timedelta(hours=5))
    assert not status["towns"]["Westerly"]["ok"]
    assert status["alerts"] == ["Westerly Planning Board discovery failed: index moved"]
    docs = world["docs"]()
    # The saved agenda link survives a failed index read.
    assert docs[BOARD]["url"] == URLS[BOARD]
    assert docs[daily.BOARD]["status"] == "awaiting_draft"

    world["broken"] = set()
    status = world["run"](NOW + timedelta(hours=12))
    assert world["docs"]()[BOARD]["status"] == "source_only"
    assert status["warnings"] == [
        "Westerly Planning Board 2026-12-14: No single matching state filing"
    ]


def test_yearly_schedules_are_not_kept_as_meetings(world, monkeypatch):
    def unread(data, row):
        raise ValueError("First time in document '6:30 p.m' differs from 00:00")

    # Saved by an earlier run that could not tell what the filing was.
    monkeypatch.setattr(daily, "extract", unread)
    world["run"]()
    assert world["docs"]()[BOARD]["problem"]

    def read(data, meeting):
        if URLS[BOARD].encode() in data:
            return "Town Planning Board\n2027 Work Session & Regular Meeting Schedule"
        return "Town Council\nDecember 14, 2026\nApprove the 2027 meeting schedule"

    monkeypatch.setattr(daily.pdf, "extract", read)
    saved = json.loads((world["root"] / "state.json").read_text())
    for days in (2, 5):  # still ahead, then past and no longer listed
        daily.save(world["root"] / "state.json", saved)
        if days == 5:
            monkeypatch.setattr(daily, "discover", lambda *_, **__: [])
        status = world["run"](NOW + timedelta(days=days - 1))
        documents = json.loads((world["root"] / "state.json").read_text())["documents"]
        assert list(documents) == [URLS[daily.BOARD]]
        assert not any("Planning" in warning for warning in status["warnings"])


def test_a_filing_with_a_preview_is_never_dropped_as_a_schedule(world, monkeypatch):
    world["run"]()
    draft(world, BOARD)
    world["run"](offline=True)
    monkeypatch.setattr(daily, "is_schedule", lambda *_: True)
    world["run"](NOW + timedelta(hours=5))
    saved = json.loads((world["root"] / "state.json").read_text())["documents"]
    assert "preview" in saved[URLS[BOARD]]


def test_board_pages_get_their_own_address(world):
    world["run"]()
    out = world["root"] / "site"
    published = {}
    council.build(
        world["root"], out, NOW.date(), COVERED, digest=True, published=published
    )
    assert published == {
        "1": "westerly/2026-12-14-1800/index.html",
        "2": "westerly/2026-12-14-1800-planning-board/index.html",
    }
    page = BeautifulSoup((out / published["2"]).read_text(), "html.parser")
    assert page.h1.text == "Westerly Planning Board"
    assert page.select_one("a.btn.main")["href"] == URLS[BOARD]
    assert (
        page.select_one("#report")["data-page"]
        == "/council/westerly/2026-12-14-1800-planning-board/"
    )
    town = BeautifulSoup((out / "westerly/index.html").read_text(), "html.parser")
    assert "the council and the Planning Board" in town.select_one(".lede").text
    other = (out / "charlestown/index.html").read_text()
    assert "What is on the council’s agenda" in other


# North Kingstown pages and filings saved on December 13, 2026, trimmed.
NK = Path(__file__).parent / "fixtures/nk_boards"
STATE = "https://opengov.sos.ri.gov"
CENTER = "https://www.northkingstownri.gov/AgendaCenter"
PAGES = {
    CENTER: "agenda_center.html",
    f"{STATE}/openmeetings": "openmeetings.html",
    **{
        f"{STATE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID={mid}": (
            f"detail-{mid}.html"
        )
        for mid in (1096498, 1097013, 1097180)
    },
}


def nk(url):
    return (NK / PAGES[url]).read_bytes()


def test_north_kingstown_boards_are_found_at_their_own_sources():
    town = yaml.safe_load(Path("config/towns.yaml").read_text())["North Kingstown"]
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    assert settings["towns"]["North Kingstown"]["coverage"] == list(town["boards"])

    def find(board, start, end):
        source = {**town, **(town["boards"][board] or {})}
        return discover("North Kingstown", source, nk, start, end, board=board)

    (planning,) = find("Planning Commission", date(2026, 12, 13), date(2026, 12, 20))
    assert planning == {
        "date": "2026-12-15",
        "time": None,
        "url": f"{CENTER}/ViewFile/Agenda/_12152026-3005",
        "posted_at": planning["posted_at"],
    }
    # The town files this board with the state under a longer name.
    (zoning,) = find("Zoning Board of Review", date(2026, 12, 8), date(2026, 12, 8))
    assert zoning["url"] == f"{CENTER}/ViewFile/Agenda/_12082026-2998"
    with pytest.raises(ValueError, match="Missing Agenda Center category"):
        discover(
            "North Kingstown",
            town,
            nk,
            date(2026, 12, 8),
            date(2026, 12, 8),
            board="Zoning Board of Review",
        )

    # Subcommittees file under other bodies, and the agenda comes from the state.
    (school,) = find("School Committee", date(2026, 12, 15), date(2026, 12, 15))
    assert (school["date"], school["time"]) == ("2026-12-15", "19:00")
    assert school["key"].endswith("EntityID=2290&MeetingID=1097180")
    assert school["url"].startswith(f"{STATE}/Common/DownloadMeetingFiles?")

    filings = daily.state_filings(
        nk, {"North Kingstown": town}, date(2026, 12, 13), date(2026, 12, 20)
    )
    assert filings[
        ("North Kingstown", "north kingstown planning commission", "2026-12-15")
    ] == [
        (
            "18:30",
            (
                f"{STATE}/OpenMeetingsPublic/OpenMeetingDashboard"
                "?subtopmenuId=201&EntityID=2287&MeetingID=1097013"
            ),
        )
    ]


def test_narragansett_boards_replay_from_state_filings(tmp_path):
    """Three real filings saved on December 13, 2026. No draft, no gate credit."""
    saved = Path(__file__).parent / "fixtures/narragansett_boards"
    towns = yaml.safe_load(Path("config/towns.yaml").read_text())
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    settings["towns"] = {"Narragansett": settings["towns"]["Narragansett"]}
    assert settings["towns"]["Narragansett"]["coverage"] == list(
        towns["Narragansett"]["boards"]
    )
    filed = {
        "School Committee": (1096612, "school", "2026-12-16", "19:00", 23),
        "Planning Board": (1096956, "planning", "2026-12-15", "18:00", 20),
        "Zoning Board": (1096940, "zoning", "2026-12-17", "18:30", 18),
    }
    pages = {f"{STATE}/openmeetings": saved / "openmeetings.html"}
    for mid, name, *_ in filed.values():
        detail = saved / f"detail-{mid}.html"
        pages[f"{STATE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID={mid}"] = (
            detail
        )
        agenda = ri.agenda_url(BeautifulSoup(detail.read_bytes(), "html.parser"))
        pages[agenda] = saved / f"{name}_{mid}.pdf"

    def get(url):
        if url not in pages:
            raise ValueError("not saved")
        return pages[url].read_bytes()

    now = datetime(2026, 12, 13, 8, tzinfo=daily.EASTERN)
    status = daily.run(settings, towns, get, now, tmp_path)
    # The council's own filings were not saved. That must not stop the boards.
    assert status["alerts"] == ["Narragansett discovery failed: not saved"]
    documents = json.loads((tmp_path / "state.json").read_text())["documents"]
    found = {d["body"].removeprefix("Narragansett "): d for d in documents.values()}
    assert set(found) == set(filed)
    for board, (mid, _, day, clock, count) in filed.items():
        doc = found[board]
        assert (doc["date"], doc["status"]) == (day, "awaiting_draft")
        assert doc["state"]["time"] == clock
        assert doc["state"]["source"].endswith(f"MeetingID={mid}")
        text = json.loads((tmp_path / "text" / f"{doc['sha256']}.json").read_text())
        assert len(text["items"]) == count
    queue = json.loads((tmp_path / "queue.json").read_text())
    assert {q["body"] for q in queue} == {f"Narragansett {b}" for b in filed}

    # Switched off, a board keeps its agenda link and leaves the queue.
    settings["towns"]["Narragansett"]["coverage"].remove("Zoning Board")
    daily.run(settings, towns, get, now, tmp_path, offline=True)
    documents = json.loads((tmp_path / "state.json").read_text())["documents"]
    zoning = next(d for d in documents.values() if d["body"].endswith("Zoning Board"))
    assert (zoning["status"], zoning["reason"]) == ("source_only", "Summaries disabled")
    assert zoning["url"].startswith(f"{STATE}/Common/DownloadMeetingFiles?")
