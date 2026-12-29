"""Yearly schedules that towns file as if they were meetings."""

import json

import httpx
import pytest

from sca import agendas, upcoming, weekly
from sca.build.site import build_site
from sca.sources import pdf

DAY = "2027-01-01"


@pytest.mark.parametrize(
    "title",
    [
        "2027 Work Session & Regular Meeting Schedule\nCouncil Chambers",
        "Planning Board\nMeeting Schedule\n2027 Calendar Year\nJanuary 13",
        "Charlestown Fire District\n2027 Schedule of Meetings\n1/13/2027",
        "Board of Review\n2027 Meeting Calendar\nMarch 18, 2027",
        "SCHEDULE OF OPEN MEETINGS - 2027\nFinance Thursday 01/21/27",
        "Town of Richmond,\n2027 RCC Meeting Dates\nRhode Island",
        "Regular Meeting Schedule 2027\nJanuary 26",
    ],
)
def test_real_schedule_titles(title):
    assert pdf.yearly_schedule(title, DAY)


@pytest.mark.parametrize(
    "text",
    [
        # Agendas that only mention a schedule.
        "Town Council\nJanuary 1, 2027\n2027 Meeting Schedule",
        "Town Council\nJanuary 4, 2027\n3. Approve the 2027 meeting schedule",
        "Library Board\nDiscussion of the 2027 Meeting Calendar and budget",
        "Town Council\nRegular Meeting\nJanuary 4, 2027",
    ],
)
def test_agendas_are_not_schedules(text):
    assert not pdf.yearly_schedule(text, DAY)


def filing(key, **extra):
    return {
        "town": "Hopkinton",
        "body": f"Hopkinton Board {key}",
        "date": DAY,
        "time": "10:00",
        "location": None,
        "agenda_url": f"https://example.org/{key}",
        "agenda_text": None,
        "source": f"https://example.org/?MeetingID={key}",
        "cancelled": False,
        **extra,
    }


def test_schedules_leave_the_week_and_the_site_says_so(tmp_path, monkeypatch):
    texts = {
        "1": "Fire District\n2027 Schedule of Meetings\n1/13/2027 Monthly meeting",
        "2": "Planning Board\n2027 Meeting Schedule\nSecond Tuesdays",
        "3": None,  # unreadable, but the state marks it
        "4": "Special meeting\nJanuary 1, 2027\nThe budget is on the agenda.",
        "5": "Library Board\nJanuary 12, 2027\nThe budget is on the agenda.",
    }
    rows = [
        filing(k, **({"annual_calendar": True} if k in "34" else {})) for k in texts
    ]
    folder = tmp_path / "data/2026-12-28"
    folder.mkdir(parents=True)

    def collect(*_):
        (folder / "meetings.json").write_text(json.dumps(rows))
        (folder / "failures.json").write_text("[]")
        return len(rows), 0

    def extract(content, meeting):
        text = texts[content.decode()]
        if not text:
            raise ValueError("Insufficient readable PDF text")
        pdf.check_header(text, meeting["date"])
        return text

    monkeypatch.setattr(weekly, "collect", collect)
    monkeypatch.setattr(weekly, "save_upcoming", lambda *_: [])
    monkeypatch.setattr(agendas.civic, "candidates", lambda *_: [])
    monkeypatch.setattr(agendas.docx, "is_docx", lambda _: False)
    monkeypatch.setattr(agendas.pdf, "extract", extract)
    monkeypatch.setattr(
        agendas, "download", lambda client, raw, url: url.rsplit("/", 1)[1].encode()
    )

    def listed():
        return [
            r["source"].rsplit("=", 1)[1]
            for r in json.loads((folder / "meetings.json").read_text())
        ]

    # A marked filing with an agenda for that date is still a meeting.
    problems = weekly.refresh(folder, None, "2026-12-28T19:00")
    assert listed() == ["4", "5"]
    assert len(problems) == 2  # the pending preview and the ordinary conflict
    queue = json.loads((folder / "summaries.json").read_text())["midweek"]
    assert list(queue) == ["4"]

    # With only schedules left, the week still publishes and says why.
    rows = rows[:3]
    assert weekly.refresh(folder, None, "2026-12-29T06:41") == []
    assert listed() == []
    site = tmp_path / "site"
    build_site(folder.parent, site, "https://example.org/")
    page = (site / "index.html").read_text()
    assert "No meetings were listed" in page
    assert "3 yearly meeting schedules filed with the state" in page
    assert "BEGIN:VEVENT" not in (site / "calendar.ics").read_text()
    assert json.loads((site / "meetings.json").read_text())["meetings"] == []


def test_a_week_with_nothing_left_needs_a_clean_state_list(tmp_path, monkeypatch):
    folder = tmp_path / "2026-12-28"
    folder.mkdir()
    for name in ("meetings", "agendas", "failures"):
        (folder / f"{name}.json").write_text("[]")
    monkeypatch.setattr(weekly, "enrich", lambda *_: None)
    monkeypatch.setattr(weekly, "save_upcoming", lambda *_: [])
    now = "2026-12-31T06:41"
    monkeypatch.setattr(weekly, "collect", lambda *_: (0, 1))
    with pytest.raises(RuntimeError, match="No meetings"):
        weekly.refresh(folder, None, now)
    monkeypatch.setattr(weekly, "collect", lambda *_: (0, 0))
    assert weekly.refresh(folder, None, now) == []
    with pytest.raises(RuntimeError, match="No meetings"):
        weekly.refresh(folder, None)


def test_lookahead_recognizes_schedules(tmp_path, monkeypatch):
    def check(text):
        def extract(content, meeting):
            pdf.check_header(text, meeting["date"])
            return text

        monkeypatch.setattr(upcoming.pdf, "extract", extract)
        monkeypatch.setattr(upcoming, "download", lambda *_: b"%PDF-")
        return upcoming.document_problem(None, tmp_path, "https://example.org", DAY)

    assert check("2027 Meeting Calendar\nJanuary 20") == "schedule"
    assert check("2027 Meeting Schedule\nSecond Tuesdays") == "schedule"
    assert check("Library Board\nJanuary 12, 2027") == "conflict"
    assert check("Library Board\nJanuary 1, 2027") is None

    def offline(*_):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(upcoming, "download", offline)
    assert upcoming.document_problem(None, tmp_path, "https://example.org", DAY) is None
