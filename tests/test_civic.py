from pathlib import Path

from sca.sources.civic import candidates

FIXTURES = Path(__file__).parent / "fixtures"


def test_rss_id_matches_agenda_date_not_posting_date():
    config = {
        "agenda_url": "https://example.org/AgendaCenter",
        "rss": "https://example.org/rss",
    }

    def get(url):
        return (
            FIXTURES / ("north.xml" if url == config["rss"] else "north.html")
        ).read_bytes()

    row = {
        "town": "North Kingstown",
        "body": "North Kingstown Planning Commission",
        "date": "2026-12-15",
    }
    assert candidates(row, config, get) == [
        "https://example.org/AgendaCenter/ViewFile/Agenda/_12152026-3005"
    ]
    assert not candidates(dict(row, date="2026-12-10"), config, get)
    assert not candidates(
        dict(row, body="North Kingstown School Committee"), config, get
    )


def test_hopkinton_pdf_excludes_packet_and_html():
    row = {
        "town": "Hopkinton",
        "body": "Hopkinton Planning Board",
        "date": "2026-12-16",
    }
    assert candidates(
        row,
        {"agenda_url": "https://example.org/AgendaCenter"},
        lambda url: (FIXTURES / "hop.html").read_bytes(),
    ) == ["https://example.org/AgendaCenter/ViewFile/Agenda/_12162026-245"]
