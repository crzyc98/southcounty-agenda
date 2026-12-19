"""Council agendas for Narragansett (state filing) and South Kingstown (CivicClerk)."""

from datetime import date, datetime
from hashlib import sha256
from pathlib import Path

import pytest
import yaml
from panel_helpers import approve

from sca import daily
from sca.discovery import discover
from sca.editorial import WITHHELD
from sca.extraction import extract
from sca.pilot_http import HOSTS

FIXTURES = Path(__file__).parent / "fixtures"
TOWNS = yaml.safe_load(Path("config/towns.yaml").read_text())
STATE = "https://opengov.sos.ri.gov"
API = "https://southkingstownri.api.civicclerk.com"
EVENTS = (
    f"{API}/v1/Events?$filter=categoryName%20eq%20%27Town%20Council%27%20and%20"
    "startDateTime%20ge%202026-12-13%20and%20startDateTime%20le%20"
    "2027-01-03T23%3A59%3A59Z&$orderby=startDateTime"
)
# Pages saved on December 13, 2026. The state listing is trimmed to council rows.
PAGES = {
    f"{STATE}/openmeetings": "discovery/state-upcoming.html",
    f"{STATE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1097051": (
        "discovery/state-detail-1097051.html"
    ),
    f"{STATE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1097130": (
        "discovery/state-detail-1097130.html"
    ),
    EVENTS: "discovery/southkingstown-events.json",
}
WINDOW = (date(2026, 12, 13), date(2027, 1, 3))


@pytest.fixture
def get():
    def fetch(url):
        if url not in PAGES:
            raise ValueError(f"unexpected request {url}")
        return (FIXTURES / PAGES[url]).read_bytes()

    return fetch


def test_south_kingstown_finds_the_newest_agenda_file(get):
    council = TOWNS["South Kingstown"]["council"]
    assert discover("South Kingstown", council, get, *WINDOW) == [
        {
            "date": "2026-12-14",
            "time": None,
            "url": f"{API}/v1/Meetings/GetMeetingFileStream(fileId=8504,plainText=false)",
            "key": f"{API}/v1/Events(2395)",
            "posted_at": "2026-12-10T15:13",
        }
    ]
    assert "southkingstownri.api.civicclerk.com" in HOSTS


def test_state_filing_is_the_source_and_the_yearly_schedule_is_skipped(get):
    # Narragansett's only upcoming council filing is its annual calendar.
    council = TOWNS["Narragansett"]["council"]
    assert discover("Narragansett", council, get, *WINDOW) == []
    # The same connector on a town with a real agenda on file.
    assert discover("South Kingstown", {"platform": "State"}, get, *WINDOW) == [
        {
            "date": "2026-12-14",
            "time": "19:00",
            "url": f"{STATE}/Common/DownloadMeetingFiles"
            "?FilePath=%5CNotices%5C3943%5C2026%5C573811.pdf",
            "key": f"{STATE}/OpenMeetingsPublic/OpenMeetingDashboard"
            "?subtopmenuId=201&EntityID=3354&MeetingID=1097130",
            "posted_at": "2026-12-10T15:34",
        }
    ]


def test_agendas_extract_and_split():
    narragansett = extract(
        (FIXTURES / "extraction_narragansett_1096781.pdf").read_bytes(),
        {"date": "2026-12-07", "time": "19:00"},
    )
    items = narragansett["items"]
    assert items[0].startswith("A. ORGANIZATIONAL ACTIONS — A.1 A MOTION TO APPOINT")
    assert any(
        i.startswith("D. CONSENT AGENDA — D.5 A MOTION TO APPROVE") for i in items
    )
    assert len(items) > 25 and not any("OPEN FORUM" in i for i in items)
    south = extract(
        (FIXTURES / "extraction_south_kingstown_8504.pdf").read_bytes(),
        {"date": "2026-12-14", "time": "19:00"},
    )
    assert len(south["items"]) == 15
    assert south["items"][9].startswith("10. Public Hearings")


def test_narragansett_single_item_work_session():
    # The live December 21, 2026 work session, state filing 1097441.
    pdf = (FIXTURES / "extraction_narragansett_1097441.pdf").read_bytes()
    assert sha256(pdf).hexdigest().startswith("95403c071bec76f7")
    session = extract(pdf, {"date": "2026-12-21", "time": "18:00"})
    assert session["method"] == "pdf_text"
    (item,) = session["items"]
    assert item.startswith("A. WORK SESSION — A.1 ANNUAL WORK SESSION with the School")
    assert item.endswith("as required by RIGL 16-2-21.")


def test_narragansett_revision_through_review(tmp_path):
    """Replay the two state PDFs in isolation. No live gate credit."""
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    settings["towns"] = {"Narragansett": settings["towns"]["Narragansett"]}
    dashboard = (
        f"{STATE}/OpenMeetingsPublic/OpenMeetingDashboard"
        "?subtopmenuId=201&EntityID=2104&MeetingID=1096781"
    )
    # Reconstruct the expired listing and the detail before and after revision.
    listing = f"""<table id="lstUpcomingMeetings"><tbody><tr>
        <td><a href="{dashboard}">Narragansett Town Council</a></td>
        <td><div id="hdnCompletedDateSeq">20261207190000</div></td>
        </tr></tbody></table>"""
    detail = f"{STATE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1096781"
    pages = {f"{STATE}/openmeetings": listing.encode()}
    links = ""
    for day, file_id, stamp, suffix in [
        (3, "573108", "05:13PM", "_original"),
        (4, "573220", "03:22PM", ""),
    ]:
        now = datetime(2026, 12, day, 18, tzinfo=daily.EASTERN)
        pdf = (FIXTURES / f"extraction_narragansett_1096781{suffix}.pdf").read_bytes()
        digest = sha256(pdf).hexdigest()
        url = f"{STATE}/Common/DownloadMeetingFiles?FilePath=%5CNotices%5C4815%5C2026%5C{file_id}.pdf"
        pages[url] = pdf
        links = (
            rf"""<a onclick="DownloadMeetingFiles('\\Notices\\4815\\2026\\{file_id}.pdf')">Agenda filed on Dec  {day} 2026, {stamp}</a>"""
            + links
        )
        pages[detail] = ("Annual Calendar: No " + links).encode()
        status = daily.run(settings, TOWNS, pages.__getitem__, now, tmp_path)
        assert not status["alerts"]
        assert (
            status["towns"]["Narragansett"]["revised" if suffix == "" else "new"] == 1
        )
        docs = daily.load(tmp_path / "state.json", {})["documents"]
        assert list(docs) == [dashboard]
        doc = docs[dashboard]
        assert doc["state"] == {"source": dashboard, "time": "19:00"}
        assert doc["url"] == url and doc["sha256"] == digest
        assert doc["status"] == "awaiting_draft" and "preview" not in doc
        (queued,) = daily.load(tmp_path / "queue.json", [])
        assert queued["sha256"] == digest
        extracted = daily.load(tmp_path / "text" / f"{digest}.json", {})
        assert extracted["method"] == "pdf_text" and len(extracted["items"]) == 41
        draft = {
            "sha256": digest,
            "drafter": "fixture-writer",
            "generated_on": now.date().isoformat(),
            "overview": ["The council may approve a road race."],
            "evidence": [
                "A MOTION TO APPROVE the Bobby Doyle 5 Mile Summer Classic Road Race"
            ],
            "items": [{"line": WITHHELD, "evidence": ""} for _ in extracted["items"]],
            "terms": {},
            "tags": [],
        }
        daily.save(tmp_path / "drafts" / f"{digest}.json", draft)
        screened = daily.run(settings, TOWNS, None, now, tmp_path, offline=True)
        assert screened["counts"]["awaiting_manual_review"] == 1
        result = approve(tmp_path, digest[:12], None, now)
        assert result["qualified"] == 1
    reviews = daily.load(tmp_path / "reviews.json", [])
    assert [r["meeting_id"] for r in reviews] == ["1096781", "1096781"]
    assert [r["sha256"] for r in reviews] == [v["sha256"] for v in doc["versions"]]
    assert len({r["sha256"] for r in reviews}) == 2
