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
    assert rows[0]["time"] == "10:00"
    assert rows[0]["date"] == "2026-12-14"
    assert "MeetingID=1096973" in rows[0]["source"]
    assert rows[1]["agenda_url"].endswith(
        "FilePath=%5CNotices%5C5314%5C2026%5C572518.pdf"
    )
    assert "Ashaway" in rows[1]["location"]
    assert rows[2]["agenda_url"] is None
    assert len(json.loads((tmp_path / "failures.json").read_text())) == 5
