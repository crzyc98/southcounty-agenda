"""An approval applies to one verified minutes source and one session."""

import json

import pytest
from bs4 import BeautifulSoup

from sca import recaps
from sca.build.council import build
from sca.daily import save

TOWN = "North Kingstown"
BODY = f"{TOWN} Town Council"
FILING = "1096248"
DOC = {
    "body": BODY,
    "town": TOWN,
    "date": "2026-11-23",
    "time": "19:00",
    "url": "https://www.northkingstownri.gov/AgendaCenter/ViewFile/Agenda/_11232026-1",
}
CHECK = {"ok": True, "body": BODY, "date": DOC["date"], "meeting_id": FILING}
MINUTES = "https://opengov.sos.ri.gov/Common/DownloadMeetingFiles?FilePath=nk.pdf"


def test_matching_filing_does_not_override_contradictory_session_time():
    state = {}
    recaps.qualify(state, BODY)
    record = {"status": "pending", "check": {**CHECK, "time": "17:00"}}
    result = recaps.public_recap(DOC, record, state, meeting_id=FILING)
    assert result["status"] == "index_only"


def test_failed_check_cannot_replace_official_index_with_unrelated_site():
    record = {"check": {"ok": False}, "minutes_index": "https://example.org/news"}
    result = recaps.public_recap(DOC, record, {}, meeting_id=FILING)
    assert result["index_url"] == recaps.MINUTES_INDEX[TOWN]


@pytest.mark.parametrize(
    ("filing", "session", "url"),
    [
        (FILING, {"meeting_id": FILING}, MINUTES),
        (None, {"time": "19:00"}, MINUTES),
        (FILING, {}, MINUTES),
        (None, {"time": "17:00"}, MINUTES),
        (FILING, {"meeting_id": FILING, "time": "17:00"}, MINUTES),
        (FILING, {"meeting_id": FILING}, "https://example.org/unrelated.pdf"),
    ],
)
def test_review_cannot_substitute_for_session_or_source_match(filing, session, url):
    state = {}
    recaps.qualify(state, BODY)
    fixture = recaps.FIXTURES / "north_kingstown_council.json"
    source = {
        "body": BODY,
        "date": DOC["date"],
        "passages": [json.loads(fixture.read_text())["discussion"]],
        "url": url,
        **session,
    }
    draft = {"drafter": "writer", "items": [{"passage": 0, "action": "discussion"}]}
    packet, _ = recaps.evaluate(state, source, draft)
    record = {
        "check": {**CHECK, "meeting_id": filing, "time": "19:00"},
        "source": source,
        "draft": draft,
        "review": {
            "id": packet["id"],
            "reviewer": "judge (automated)",
            "checks": [dict(c, confirmed=True) for c in packet["claims"]],
        },
        "captions": {
            "verified": True,
            "url": "https://www.youtube.com/watch?v=JgXwQExgY5E",
            "notes": [{"line": "Members discussed parks.", "evidence": "parks"}],
        },
    }
    result = recaps.public_recap(DOC, record, state, meeting_id=filing)
    if session in ({"meeting_id": FILING}, {"time": "19:00"}) and url == MINUTES:
        assert result["status"] == "verified"
    else:
        assert result["status"] == "index_only"
        assert not result.get("captions")


def test_duplicate_filing_cannot_fall_back_to_clock_match(tmp_path):
    state = {}
    recaps.qualify(state, BODY)
    docs, records = {}, {}
    for clock in ("17:00", "19:00"):
        url = DOC["url"] + clock.replace(":", "")
        docs[url] = {
            **DOC,
            "url": url,
            "time": clock,
            "state": {"source": f"https://opengov.sos.ri.gov/x?MeetingID={FILING}"},
        }
        records[url] = {"status": "pending", "check": {**CHECK, "time": clock}}
    save(tmp_path / "state.json", {"documents": docs})
    save(tmp_path / "recaps.json", records)
    save(tmp_path / "recap-gate.json", state)
    settings = {"content": {"recap": True}, "towns": {TOWN: {"enabled": True}}}
    build(tmp_path, tmp_path / "out", settings=settings)
    pages = list((tmp_path / "out/north-kingstown").glob("*/index.html"))
    assert len(pages) == 2
    for page in pages:
        html = BeautifulSoup(page.read_text(), "html.parser")
        assert "Minutes not yet posted" not in html.text
        assert html.select_one("#recap a")["href"] == recaps.MINUTES_INDEX[TOWN]


def test_staging_uses_saved_approval_and_withdraws_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(recaps, "STATE", tmp_path / "recap-gate.json")
    doc = {
        **DOC,
        "state": {"source": f"https://opengov.sos.ri.gov/x?MeetingID={FILING}"},
    }
    save(tmp_path / "state.json", {"documents": {DOC["url"]: doc}})
    settings = {"content": {"recap": True}, "towns": {TOWN: {"enabled": True}}}
    state = {}
    recaps.qualify(state, BODY)

    def render():
        build(tmp_path, tmp_path / "out", settings=settings)
        path = tmp_path / "out/north-kingstown/2026-11-23-1900/index.html"
        return BeautifulSoup(path.read_text(), "html.parser").select_one("#recap")

    assert (
        recaps.stage(state, FILING, {"status": "pending", "check": CHECK}) == "pending"
    )
    assert "Minutes not yet posted" in render().text
    fixture = recaps.FIXTURES / "north_kingstown_council.json"
    source = {
        "body": BODY,
        "date": DOC["date"],
        "meeting_id": FILING,
        "url": MINUTES,
        "passages": [json.loads(fixture.read_text())["approval"]],
    }
    draft = {
        "drafter": "writer",
        "items": [
            {"passage": 0, "action": "approval", "approved_amount": "$251,340.85"}
        ],
    }
    packet, _ = recaps.evaluate(state, source, draft)
    review = {
        "id": packet["id"],
        "reviewer": "judge (automated)",
        "checks": [dict(c, confirmed=True) for c in packet["claims"]],
    }
    record = {"status": "posted", "check": CHECK, "source": source, "draft": draft}
    assert recaps.stage(state, FILING, record) == "index_only"
    assert "Approved spending" not in render().text
    assert recaps.stage(state, FILING, {**record, "review": review}) == "verified"
    assert "Approved spending: $251,340.85" in render().text
    assert recaps.stage(state, FILING, {"check": {"ok": False}}) == "index_only"
    assert "Approved spending" not in render().text
    assert "251,340" not in (tmp_path / "recaps.json").read_text()
