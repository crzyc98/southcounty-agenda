from pathlib import Path

import httpx
import pytest
import yaml
from defusedxml import DefusedXmlException

from sca.sources.iqm import candidates

FIXTURES = Path(__file__).parent / "fixtures"
AGENDAS_URL = "https://charlestownri.gov/agendasandminutes"
RSS_URL = "https://charlestownri.iqm2.com/Services/RSS.aspx?Feed=Calendar"


def _charlestown_config():
    return yaml.safe_load(Path("config/towns.yaml").read_text())["Charlestown"]


def _fixture_get(seen=None):
    pages = {
        AGENDAS_URL: (FIXTURES / "iqm_agendas.html").read_bytes(),
        RSS_URL: (FIXTURES / "iqm_rss.xml").read_bytes(),
    }

    def get(url):
        if seen is not None:
            seen.append(url)
        if url not in pages:
            raise AssertionError(f"Unexpected URL: {url}")
        return pages[url]

    return get


def test_charlestown_week_discovery():
    config = _charlestown_config()
    seen = []
    get = _fixture_get(seen)

    assert candidates(
        {
            "town": "Charlestown",
            "body": "Charlestown Town Council",
            "date": "2026-12-14",
            "time": "19:00",
        },
        config,
        get,
    ) == ["https://CharlestownRI.IQM2.com/Citizens/FileOpen.aspx?Type=14&ID=3605"]
    assert seen == [AGENDAS_URL, RSS_URL]

    assert candidates(
        {
            "town": "Charlestown",
            "body": "Charlestown Zoning Board of Review",
            "date": "2026-12-15",
            "time": "18:00",
        },
        config,
        get,
    ) == ["https://CharlestownRI.IQM2.com/Citizens/FileOpen.aspx?Type=14&ID=3597"]

    assert candidates(
        {
            "town": "Charlestown",
            "body": "Charlestown Planning Commission",
            "date": "2026-12-16",
            "time": "19:00",
        },
        config,
        get,
    ) == ["https://CharlestownRI.IQM2.com/Citizens/FileOpen.aspx?Type=14&ID=3602"]

    assert (
        candidates(
            {
                "town": "Charlestown",
                "body": "Cross Mills Public Library",
                "date": "2026-12-15",
                "time": "19:00",
            },
            config,
            get,
        )
        == []
    )


def test_body_normalization_and_minutes_exclusion():
    config = _charlestown_config()
    get = _fixture_get()

    assert candidates(
        {
            "town": "Charlestown",
            "body": "Town of Charlestown Parks and Recreation Commission",
            "date": "2026-12-01",
            "time": "18:00",
        },
        config,
        get,
    ) == ["https://CharlestownRI.IQM2.com/Citizens/FileOpen.aspx?Type=14&ID=3601"]

    # Sep 14, 2026 has both Agenda and Minutes entries for Town Council.
    assert candidates(
        {
            "town": "Charlestown",
            "body": "Charlestown Town Council",
            "date": "2026-09-14",
            "time": "19:00",
        },
        config,
        get,
    ) == ["https://CharlestownRI.IQM2.com/Citizens/FileOpen.aspx?Type=14&ID=3585"]


def test_same_day_multiple_meetings_time_disambiguation():
    config = _charlestown_config()
    get = _fixture_get()

    assert candidates(
        {
            "town": "Charlestown",
            "body": "Charlestown Town Council",
            "date": "2026-11-09",
            "time": "19:00",
        },
        config,
        get,
    ) == ["https://CharlestownRI.IQM2.com/Citizens/FileOpen.aspx?Type=14&ID=3599"]

    assert candidates(
        {
            "town": "Charlestown",
            "body": "Charlestown Town Council",
            "date": "2026-11-09",
            "time": "18:30",
        },
        config,
        get,
    ) == ["https://CharlestownRI.IQM2.com/Citizens/FileOpen.aspx?Type=14&ID=3600"]

    assert candidates(
        {
            "town": "Charlestown",
            "body": "Charlestown Town Council",
            "date": "2026-11-09",
        },
        config,
        get,
    ) == [
        "https://CharlestownRI.IQM2.com/Citizens/FileOpen.aspx?Type=14&ID=3599",
        "https://CharlestownRI.IQM2.com/Citizens/FileOpen.aspx?Type=14&ID=3600",
    ]


def test_standard_rss_xml_and_direct_iqm_config():
    rss_xml = b"""<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0">
      <channel>
        <title>Charlestown, RI - Meeting Calendar</title>
        <item>
          <title>Town Council Subcommittee - Ord #385 - Agenda - Dec 14, 2026 7:00 PM</title>
          <link>https://CharlestownRI.IQM2.com/Citizens/Detail_Meeting.aspx?ID=4001</link>
          <description>&lt;a href='https://CharlestownRI.IQM2.com/Citizens/FileOpen.aspx?Type=14&amp;ID=4001'&gt;Public Agenda&lt;/a&gt;</description>
        </item>
        <item>
          <title>Town Council - Minutes - Dec 14, 2026 7:00 PM</title>
          <description>&lt;a href='https://CharlestownRI.IQM2.com/Citizens/FileOpen.aspx?Type=15&amp;ID=4002'&gt;Public Minutes&lt;/a&gt;</description>
        </item>
      </channel>
    </rss>"""

    seen = []

    def get(url):
        seen.append(url)
        return rss_xml

    found = candidates(
        {
            "town": "Charlestown",
            "body": "Charlestown Town Council Subcommittee - Ord #385",
            "date": "2026-12-14",
            "time": "19:00",
        },
        {
            "platform": "IQM2",
            "agenda_url": "https://www.charlestownri.iqm2.com/Citizens/Calendar.aspx",
        },
        get,
    )
    assert seen == [RSS_URL]
    assert found == [
        "https://CharlestownRI.IQM2.com/Citizens/FileOpen.aspx?Type=14&ID=4001"
    ]


def test_security_and_error_handling():
    meeting = {
        "town": "Charlestown",
        "body": "Charlestown Town Council",
        "date": "2026-12-14",
        "time": "19:00",
    }

    xxe = b"""<?xml version="1.0"?>
    <!DOCTYPE rss [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
    <rss version="2.0"><channel><item><title>&xxe;</title></item></channel></rss>"""
    with pytest.raises(DefusedXmlException):
        candidates(meeting, {"agenda_url": RSS_URL}, lambda _url: xxe)

    with pytest.raises(ValueError, match="No IQM2 portal link"):
        candidates(
            meeting,
            {"agenda_url": AGENDAS_URL},
            lambda _url: b"<html><body>No link</body></html>",
        )

    with pytest.raises(ValueError, match="Invalid IQM2 RSS feed"):
        candidates(meeting, {"agenda_url": RSS_URL}, lambda _url: b"<rss><unclosed>")

    def fail(url):
        request = httpx.Request("GET", url)
        raise httpx.HTTPStatusError(
            "boom", request=request, response=httpx.Response(503, request=request)
        )

    with pytest.raises(httpx.HTTPError):
        candidates(meeting, {"agenda_url": RSS_URL}, fail)


def test_wrong_time_does_not_pick_another_session():
    meeting = {
        "town": "Charlestown",
        "body": "Town Council",
        "date": "2026-11-09",
        "time": "17:00",
    }
    assert candidates(meeting, _charlestown_config(), _fixture_get()) == []
