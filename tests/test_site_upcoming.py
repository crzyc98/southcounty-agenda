import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

from sca import upcoming
from sca.build.site import build_site

NOW = datetime.fromisoformat("2026-12-14T09:00:00-05:00")
ICS = b"""BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;TZID=America/New_York:20261221T190000
SUMMARY:Town Council Meeting
UID:10781
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=America/New_York:20261228T190000
SUMMARY:Town Council Meeting
STATUS:CANCELLED
UID:10782
END:VEVENT
END:VCALENDAR"""


def test_town_calendar_beyond_sunday(tmp_path, monkeypatch):
    folder = tmp_path / "data/2026-12-14"
    shutil.copytree("data/2026-12-14", folder)
    raw = folder / "raw"
    raw.mkdir(exist_ok=True)
    (raw / "upcoming.html").write_text(
        (Path("tests/fixtures/upcoming.html").read_text()).replace("202612", "202712")
    )
    monkeypatch.setattr(
        upcoming,
        "Fetcher",
        lambda *a, **kw: (
            lambda url: (
                ICS if "narragansett" in url else b"BEGIN:VCALENDAR\nEND:VCALENDAR"
            )
        ),
    )
    assert not upcoming.save_upcoming(folder, None, NOW)
    site = tmp_path / "site"
    build_site(data=folder.parent, output=site, now=NOW)
    page = BeautifulSoup((site / "coming-up/index.html").read_text(), "html.parser")
    source = page.find(
        "a", href="https://www.narragansettri.gov/Calendar.aspx?EID=10781"
    )
    assert "Monday, December 21, 2026 · 7:00 PM" in source.parent.text
    assert "Agenda pending confirmation" in source.parent.text
    assert "10782" not in str(page)
    assert "10781" not in (site / "index.html").read_text()
    assert upcoming.coming_up(folder, [], NOW + timedelta(days=3)) == ([], None)


def test_state_dates_and_cancellations_override_town(tmp_path):
    [town] = list(
        upcoming.council_dates(
            lambda _: ICS, "Narragansett", *upcoming.CALENDARS["Narragansett"]
        )
    )
    state = {
        **town,
        "source": "https://opengov.sos.ri.gov/?MeetingID=123",
        "start": "2026-12-21T18:00:00-05:00",
    }
    for cancelled in (True, False):
        state["cancelled"] = cancelled
        snapshot = {
            "checked": NOW.isoformat(),
            "towns": [town, town],
            "state": [
                state,
                state,
                {
                    **state,
                    "source": "https://example.org/outside",
                    "start": "2027-01-13T12:00:00-05:00",
                },
            ],
        }
        (tmp_path / "upcoming.json").write_text(json.dumps(snapshot))
        rows, _ = upcoming.coming_up(tmp_path, [], NOW)
        assert [r["source"] for r in rows] == ([] if cancelled else [state["source"]])


def test_state_collection_beyond_week(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    page = BeautifulSoup(
        Path("tests/fixtures/upcoming.html").read_text(), "html.parser"
    )
    for tr in page.select("tr")[1:]:
        tr.decompose()
    page.select_one("#hdnCompletedDateSeq").string = "20261222100000"
    (raw / "upcoming.html").write_text(str(page))
    (tmp_path / "meetings.json").write_text("[]")
    monkeypatch.setattr(
        upcoming,
        "Fetcher",
        lambda *a, **kw: lambda url: b"BEGIN:VCALENDAR\nEND:VCALENDAR",
    )
    (raw / "detail-1096973.html").write_bytes(
        Path("tests/fixtures/detail-1096973.html").read_bytes()
    )
    assert not upcoming.save_upcoming(tmp_path, None, NOW)
    [row], _ = upcoming.coming_up(tmp_path, [], NOW)
    assert row["agenda"].startswith("https://opengov.sos.ri.gov/")
    assert row["start"] == "2026-12-22T10:00:00-05:00"

    detail = raw / "detail-1096973.html"
    detail.write_text(
        detail.read_text()
        + '<div id="trMeetingAnnualCalendar">Annual Calendar: Yes</div>'
    )
    assert not upcoming.save_upcoming(tmp_path, None, NOW)
    assert upcoming.coming_up(tmp_path, [], NOW)[0] == []
    assert upcoming.annual_calendar(
        BeautifulSoup("Annual Calendar: No", "html.parser"), 1097058
    )
