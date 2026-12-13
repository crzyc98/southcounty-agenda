"""Council agendas for Narragansett (state filing) and South Kingstown (CivicClerk)."""

from datetime import date
from pathlib import Path

import pytest
import yaml

from sca.discovery import discover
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
