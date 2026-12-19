import json
from datetime import date
from pathlib import Path

import httpx
import yaml
from bs4 import BeautifulSoup

from sca.__main__ import collect
from sca.sources.ri import listings

FIXTURES = Path(__file__).parent / "fixtures"
MONDAY = date(2026, 12, 14)


def test_week_and_entity_mapping():
    page = BeautifulSoup((FIXTURES / "upcoming.html").read_text(), "html.parser")
    towns = yaml.safe_load(Path("config/towns.yaml").read_text())
    errors = []
    found = {mid: town for town, _, _, _, mid in listings(page, MONDAY, towns, errors)}
    assert found == {
        1096973: "Narragansett",
        1096441: "Hopkinton",
        1096587: "Richmond",
        1097020: "New Shoreham",
        1097150: "Charlestown",
        1097229: "Narragansett",
        1093755: "Hopkinton",
    }
    assert not errors
    page.select_one("#hdnCompletedDateSeq").decompose()
    assert len(list(listings(page, MONDAY, towns, errors))) == 6
    assert len(errors) == 1


def test_partial_week_retries_and_cache(tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr("sca.download.time.sleep", waits.append)
    requests = []

    def respond(request):
        assert "SouthCountyAgenda" in request.headers["User-Agent"]
        requests.append(request.url)
        if len(waits) == 1:
            return httpx.Response(503)
        mid = request.url.params.get("MeetingID")
        file = FIXTURES / (f"detail-{mid}.html" if mid else "upcoming.html")
        if not file.exists():
            return httpx.Response(404)
        return httpx.Response(200, content=file.read_bytes())

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert collect(MONDAY, tmp_path, client) == (7, 5)
        assert waits[:2] == [1, 2]
        path = tmp_path / "meetings.json"
        previous = json.loads(path.read_text())
        previous[0]["agenda_text"] = "saved"
        previous[1]["agenda_text"] = "outdated"
        previous[1]["agenda_url"] = "old"
        path.write_text(json.dumps(previous))
        requests.clear()
        assert collect(MONDAY, tmp_path, client) == (7, 5)
        assert len(requests) == 5
    rows = json.loads((tmp_path / "meetings.json").read_text())
    assert rows[0]["agenda_text"] == "saved"
    assert rows[1]["agenda_text"] is None
    assert rows[0]["verified_at"] == previous[0]["verified_at"] == rows[0]["fetched_at"]
    assert rows[2]["verified_at"] is None
    assert rows[0]["time"] == "10:00"
    assert rows[0]["date"] == "2026-12-14"
    assert "MeetingID=1096973" in rows[0]["source"]
    assert rows[1]["agenda_url"].endswith(
        "FilePath=%5CNotices%5C5314%5C2026%5C572518.pdf"
    )
    assert "Ashaway" in rows[1]["location"]
    assert rows[2]["agenda_url"] is None
    assert len(json.loads((tmp_path / "failures.json").read_text())) == 5


def test_refresh_keeps_started_meetings_and_marks_cancellations(tmp_path, monkeypatch):
    monkeypatch.setattr("sca.download.time.sleep", lambda _: None)
    cancel = b'<input id="HdnCancelMeetingFlag" value="1">'

    def respond(request):
        mid = request.url.params.get("MeetingID")
        file = FIXTURES / (f"detail-{mid}.html" if mid else "upcoming.html")
        if not file.exists():
            return httpx.Response(404)
        extra = cancel if mid == "1096441" and cancelled else b""
        return httpx.Response(200, content=file.read_bytes() + extra)

    path = tmp_path / "meetings.json"
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        cancelled = False
        collect(MONDAY, tmp_path, client)
        saved = json.loads(path.read_text())
        assert not any(row["cancelled"] for row in saved)
        saved[0]["agenda_text"] = "read on Saturday"
        gone = {**saved[1], "source": saved[1]["source"] + "9", "date": "2026-12-18"}
        path.write_text(json.dumps([*saved, gone]))
        for file in (tmp_path / "raw").iterdir():
            file.unlink()  # a refresh starts from an empty cache
        cancelled = True
        # Monday at noon: the 10:00 meeting has started, the rest have not.
        collect(MONDAY, tmp_path, client, "2026-12-14T12:00")
    rows = json.loads(path.read_text())
    assert len(rows) == 7
    assert rows[0] == saved[0]
    (off,) = [row for row in rows if row["cancelled"]]
    assert "MeetingID=1096441" in off["source"]
    errors = json.loads((tmp_path / "failures.json").read_text())
    assert [e["source"] for e in errors if "No longer listed" in e["error"]] == [
        gone["source"]
    ]


def test_failed_detail_keeps_last_success(tmp_path, monkeypatch):
    monkeypatch.setattr("sca.download.time.sleep", lambda _: None)

    def respond(request):
        mid = request.url.params.get("MeetingID")
        if mid and (fail or mid != "1096973"):
            return httpx.Response(404)
        return httpx.Response(
            200,
            content=(
                FIXTURES / (f"detail-{mid}.html" if mid else "upcoming.html")
            ).read_bytes(),
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        fail = False
        collect(MONDAY, tmp_path, client)
        path = tmp_path / "meetings.json"
        stamp = json.loads(path.read_text())[0]["verified_at"]
        assert stamp
        (tmp_path / "raw/detail-1096973.html").unlink()
        fail = True
        collect(MONDAY, tmp_path, client)
        assert json.loads(path.read_text())[0]["verified_at"] == stamp


def test_annual_calendar_mark_is_saved_only_when_set(tmp_path, monkeypatch):
    monkeypatch.setattr("sca.download.time.sleep", lambda _: None)
    mark = '<table><tr id="trMeetingAnnualCalendar"><td>Annual Calendar:</td><td> {} </td></tr></table>'

    def respond(request):
        mid = request.url.params.get("MeetingID")
        file = FIXTURES / (f"detail-{mid}.html" if mid else "upcoming.html")
        if not file.exists():
            return httpx.Response(404)
        answer = {"1096441": "Yes", "1096973": "No"}.get(mid)
        extra = mark.format(answer).encode() if answer else b""
        return httpx.Response(200, content=file.read_bytes() + extra)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        collect(MONDAY, tmp_path, client)
    rows = json.loads((tmp_path / "meetings.json").read_text())
    marked = [r for r in rows if "annual_calendar" in r]
    assert [r["source"].rsplit("=", 1)[1] for r in marked] == ["1096441"]
    assert marked[0]["annual_calendar"] is True
    # The mark changes nothing else about the filing.
    assert marked[0]["date"] == "2026-12-14" and marked[0]["cancelled"] is False
    assert marked[0]["agenda_url"] and marked[0]["verified_at"]
