from datetime import date
from pathlib import Path

import pytest
import yaml

from sca.discovery import discover

FIXTURES = Path(__file__).parent / "fixtures"
TOWNS = yaml.safe_load(Path("config/towns.yaml").read_text())
IQM = "https://charlestownri.iqm2.com"
NK = "https://www.northkingstownri.gov/AgendaCenter"
NK_YEAR = (
    NK + "/UpdateCategoryList?year=2025&catID=16"
    "&startDate=&endDate=&term=&prevVersionScreen=false"
)
CLERK = "https://clerkshq.com"
WESTERLY = f"{CLERK}/Content/Westerly-ri/council/2026"
# Town pages saved on December 12, 2026. Files under discovery/ are trimmed copies.
PAGES = {
    "https://charlestownri.gov/agendasandminutes": "iqm_agendas.html",
    f"{IQM}/Services/RSS.aspx?Feed=Calendar": "iqm_rss.xml",
    f"{IQM}/Citizens/Calendar.aspx?From=1/1/2026&To=12/31/2026": (
        "discovery/charlestown-calendar-2026.html"
    ),
    f"{IQM}/Citizens/Calendar.aspx?From=1/1/2025&To=12/31/2025": (
        "discovery/charlestown-calendar-2025.html"
    ),
    NK: "discovery/northkingstown-agendacenter.html",
    NK_YEAR: "discovery/northkingstown-council-2025.html",
    f"{CLERK}/Westerly-RI": "clerk-westerly.html",
    f"{CLERK}/toc/Westerly-ri?path=Westerly_TCAgendas,": "clerk-westerly-toc.html",
    f"{CLERK}/toc/Westerly-ri?path=AgendaArchive,": "discovery/westerly-archive.html",
    f"{CLERK}/toc/Westerly-ri?path=AgendaArchive,2026_COUNCILAGENDAS,": (
        "discovery/westerly-archive-2026.html"
    ),
    f"{WESTERLY}/dec14_26dk.htm": "clerk-westerly-dec14_26dk.htm",
    f"{WESTERLY}/dec14_26dk2.htm": "clerk-westerly-dec14_26dk2.htm",
}


@pytest.fixture
def get():
    def fetch(url):
        fetch.asked.append(url)
        if url not in PAGES:
            raise ValueError(f"unexpected request {url}")
        return (FIXTURES / PAGES[url]).read_bytes()

    fetch.asked = []
    return fetch


def find(town, get, start, end):
    return discover(town, TOWNS[town], get, start, end)


def test_charlestown_lists_council_sessions_with_time_and_posting(get):
    rows = find("Charlestown", get, date(2026, 12, 8), date(2026, 12, 14))
    assert rows == [
        {
            "date": "2026-12-08",
            "time": "18:00",
            "url": f"{IQM}/Citizens/FileOpen.aspx?Type=14&ID=3604",
            "posted_at": "2026-12-03T14:55:43+00:00",
        },
        {
            "date": "2026-12-14",
            "time": "19:00",
            "url": f"{IQM}/Citizens/FileOpen.aspx?Type=14&ID=3605",
            "posted_at": "2026-12-10T14:24:18+00:00",
        },
    ]


def test_charlestown_history_spans_years_without_posting_times(get):
    rows = find("Charlestown", get, date(2025, 12, 1), date(2026, 12, 7))
    assert [(row["date"], row["time"]) for row in rows] == [
        ("2025-12-08", "18:15"),
        ("2025-12-08", "19:00"),
        ("2026-12-07", "18:00"),
    ]
    assert ["posted_at" in row for row in rows] == [False, False, True]


def test_north_kingstown_keeps_council_category_only(get):
    rows = find("North Kingstown", get, date(2026, 11, 9), date(2026, 12, 31))
    assert rows == [
        {
            "date": day,
            "time": None,
            "url": f"{NK}/ViewFile/Agenda/_{name}",
            "posted_at": posted,
        }
        for day, name, posted in [
            ("2026-11-09", "11092026-2986", "2026-11-05T16:40"),
            ("2026-11-23", "11232026-2996", "2026-11-19T16:57"),
            ("2026-12-07", "12072026-3002", "2026-12-03T16:18"),
            ("2026-12-14", "12142026-3006", "2026-12-10T16:15"),
        ]
    ]
    assert get.asked == [NK]  # the Arts Council's November 18 agenda is excluded


def test_north_kingstown_history_requests_each_earlier_year_once(get):
    rows = find("North Kingstown", get, date(2025, 12, 1), date(2026, 1, 12))
    assert [row["date"] for row in rows] == ["2025-12-15", "2026-01-12"]
    assert get.asked == [NK, NK_YEAR]
    assert find("North Kingstown", get, date(2012, 1, 1), date(2012, 12, 31)) == []


def test_westerly_separates_two_sessions_on_one_date(get):
    rows = find("Westerly", get, date(2026, 12, 8), date(2026, 12, 14))
    assert rows == [
        {"date": "2026-12-14", "time": "17:30", "url": f"{WESTERLY}/dec14_26dk2.htm"},
        {"date": "2026-12-14", "time": "18:00", "url": f"{WESTERLY}/dec14_26dk.htm"},
    ]


def test_westerly_history_reads_only_archive_years_in_range(get):
    rows = find("Westerly", get, date(2026, 3, 2), date(2026, 3, 2))
    assert rows == [
        {"date": "2026-03-02", "time": "18:00", "url": f"{WESTERLY}/mar02_26dk2.htm"},
        {"date": "2026-03-02", "time": "19:00", "url": f"{WESTERLY}/mar02_26dk.htm"},
    ]
    assert not any("2025_COUNCILAGENDAS" in url for url in get.asked)


def test_unsupported_platform_and_missing_index_fail_loudly(get):
    with pytest.raises(ValueError, match="No discovery for Hopkinton"):
        find("Hopkinton", get, date(2026, 12, 1), date(2026, 12, 31))
    with pytest.raises(ValueError, match="council agenda folder"):
        discover(
            "Westerly",
            TOWNS["Westerly"],
            lambda url: b"<html></html>",
            date(2026, 12, 1),
            date(2026, 12, 31),
        )
