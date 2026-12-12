from pathlib import Path

import httpx
import pytest
import yaml

from sca.sources.clerk import candidates, extract

FIXTURES = Path(__file__).parent / "fixtures"
TOWNS = yaml.safe_load(Path("config/towns.yaml").read_text())
SITE = "https://clerkshq.com"
PAGES = {
    f"{SITE}/Westerly-RI": "clerk-westerly.html",
    f"{SITE}/toc/Westerly-ri?path=Westerly_TCAgendas,": "clerk-westerly-toc.html",
    f"{SITE}/Richmond-RI": "clerk-richmond.html",
    f"{SITE}/toc/Richmond-ri?path=Richmond_TownCouncil,": "clerk-richmond-toc.html",
    f"{SITE}/toc/Richmond-ri?path=Richmond_TownCouncil,Richmond_Agenda,": (
        "clerk-richmond-toc-agendas.html"
    ),
    f"{SITE}/SouthKingstown-RI": "clerk-southkingstown.html",
    f"{SITE}/toc/SouthKingstown-ri?path=SouthKingstown_Docket,": (
        "clerk-southkingstown-toc.html"
    ),
}
REGULAR = f"{SITE}/Content/Westerly-ri/council/2026/dec14_26dk.htm"
JOINT = f"{SITE}/Content/Westerly-ri/council/2026/dec14_26dk2.htm"


def get(url):
    if url not in PAGES:
        raise httpx.HTTPError(f"unexpected request {url}")
    return (FIXTURES / PAGES[url]).read_bytes()


def meeting(town, day, time, body="Town Council"):
    return {"town": town, "body": f"{town} {body}", "date": day, "time": time}


def fixture(name):
    return (FIXTURES / name).read_bytes()


def test_candidates_come_from_the_council_agenda_folder():
    westerly = meeting("Westerly", "2026-12-14", "18:00")
    assert candidates(westerly, TOWNS["Westerly"], get) == [REGULAR, JOINT]
    richmond = meeting("Richmond", "2026-12-15", "18:00")
    assert candidates(richmond, TOWNS["Richmond"], get) == [
        f"{SITE}/Content/Richmond-ri/council/2026/dec15_26ag.htm"
    ]


def test_no_candidates_for_other_dates_bodies_or_stale_folders():
    towns = TOWNS
    assert (
        candidates(meeting("Westerly", "2026-12-21", "18:00"), towns["Westerly"], get)
        == []
    )
    school = meeting("Westerly", "2026-12-14", "17:30", "School Committee")
    assert candidates(school, towns["Westerly"], lambda url: pytest.fail(url)) == []
    stale = meeting("South Kingstown", "2026-12-14", "19:00")
    assert candidates(stale, towns["South Kingstown"], get) == []


def test_extract_tells_same_day_meetings_apart():
    regular = meeting("Westerly", "2026-12-14", "18:00")
    joint = meeting("Westerly", "2026-12-14", "17:30")
    text = extract(fixture("clerk-westerly-dec14_26dk.htm"), regular)
    assert "REGULAR MEETING\nWESTERLY TOWN COUNCIL" in text
    assert "ClerkBase" not in text
    assert "JOINT MEETING WITH SCHOOL COMMITTEE" in extract(
        fixture("clerk-westerly-dec14_26dk2.htm"), joint
    )
    with pytest.raises(ValueError, match="17:30"):
        extract(fixture("clerk-westerly-dec14_26dk.htm"), joint)
    with pytest.raises(ValueError, match="18:00"):
        extract(fixture("clerk-westerly-dec14_26dk2.htm"), regular)


def test_extract_rejoins_split_words_and_rejects_other_dates():
    page = fixture("clerk-richmond-dec15_26ag.htm")
    text = extract(page, meeting("Richmond", "2026-12-15", "18:00"))
    assert "December 15, 2026" in text
    assert "Wyoming, RI 02898" in text
    with pytest.raises(ValueError, match="2026-12-16"):
        extract(page, meeting("Richmond", "2026-12-16", "18:00"))
    with pytest.raises(ValueError):
        extract(
            b"<html><body><p>Not found</p></body></html>",
            meeting("Richmond", "2026-12-15", "18:00"),
        )
