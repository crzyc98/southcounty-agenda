import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from bs4 import BeautifulSoup

from sca import digest

EASTERN = ZoneInfo("America/New_York")
BASE = "https://southcountyagenda.org/"
NOW = datetime(2026, 12, 13, 8, 0, tzinfo=EASTERN)


def seed_site(site_root):
    for rel in (
        "council/north-kingstown/2026-12-14-1800/index.html",
        "council/narragansett/2026-11-02-1900/index.html",
        "council/south-kingstown/2026-12-14-1930/index.html",
    ):
        path = site_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<html></html>")


def sample_published():
    return {
        "decisions": [
            {
                "town": "North Kingstown",
                "body": "North Kingstown Town Council",
                "date": "2026-12-14",
                "when": "Monday, Dec. 14, 2026 · 6:00 PM",
                "summary": "Public hearing on zoning definitions for data centers.",
                "url": "council/north-kingstown/2026-12-14-1800/",
                "agenda_url": "https://www.northkingstownri.gov/AgendaCenter/ViewFile/Agenda/_12142026-3006",
            },
            {
                "town": "South Kingstown",
                "body": "South Kingstown Town Council",
                "date": "2026-12-14",
                "when": "Monday, Dec. 14, 2026 · 7:30 PM",
                "summary": "Public hearing on snow shoveling exemption eligibility.",
                "url": "council/south-kingstown/2026-12-14-1930/",
                "agenda_url": "https://southkingstownri.api.civicclerk.com/v1/Meetings/GetMeetingFileStream(fileId=8504,plainText=false)",
            },
            # Unpublished draft must be skipped.
            {
                "town": "Exeter",
                "body": "Exeter Town Council",
                "date": "2026-12-15",
                "when": "Tuesday, Dec. 15, 2026 · 7:00 PM",
                "url": "council/exeter/2026-12-15-1900/",
                "published": False,
            },
        ],
        "deadlines": [
            {
                "town": "North Kingstown",
                "kind": "bid",
                "title": "Golf Course Clubhouse Roof Replacement",
                "deadline": "Dec. 16, 2026 at 10:00 AM EST",
                "expires": "2026-12-16T10:00:00-05:00",
                "url": "https://www.northkingstownri.gov/Bids.aspx?BidID=123",
            },
            # Expired deadline must be skipped.
            {
                "town": "Narragansett",
                "kind": "hearing",
                "title": "Expired Hearing Notice",
                "deadline": "Dec. 10, 2026 at 5:00 PM EST",
                "expires": "2026-12-10T17:00:00-05:00",
                "url": "https://www.narragansettri.gov/CivicAlerts.aspx?AID=1",
            },
        ],
        "outcomes": [
            {
                "status": "verified",
                "town": "Narragansett",
                "body": "Narragansett Town Council",
                "date": "2026-11-02",
                "action": "Approved",
                "summary": "Extended the seasonal trash removal contract for one year.",
                "approved_amount": "$50,387.50",
                "vote": "5-0 · Motion: J. Durkin / Second: R. Torrealday",
                "url": "council/narragansett/2026-11-02-1900/#recap",
                "minutes_url": "https://opengov.sos.ri.gov/Common/DownloadMeetingFiles?FilePath=narr-min.pdf",
            },
            # Unverified / pending outcome must be skipped.
            {
                "status": "pending",
                "town": "North Kingstown",
                "body": "North Kingstown Town Council",
                "date": "2026-12-07",
                "action": "Approved",
                "summary": "Unverified item.",
                "url": "council/north-kingstown/2026-12-14-1800/#recap",
                "minutes_url": "https://opengov.sos.ri.gov/Common/DownloadMeetingFiles?FilePath=nk.pdf",
            },
        ],
        "events": [
            {
                "town": "North Kingstown",
                "category": "Recreation",
                "title": "Learn to Compost FREE COURSE",
                "organizer": "Town of North Kingstown",
                "date": "2026-12-16",
                "when": "Wed, Dec 16, 2026 · 5:00 PM–6:00 PM",
                "ends": "2026-12-16T18:00:00-05:00",
                "location": "80 Boston Neck Road",
                "url": "https://www.northkingstownri.gov/Calendar.aspx?EID=2239",
            },
            # Canceled event must be skipped.
            {
                "town": "South Kingstown",
                "category": "Library",
                "title": "Canceled Craft Hour",
                "organizer": "South Kingstown Public Library",
                "date": "2026-12-15",
                "when": "Tue, Dec 15, 2026 · 2:00 PM",
                "ends": "2026-12-15T15:00:00-05:00",
                "cancelled": True,
                "url": "https://skpl.libcal.com/event/1",
            },
        ],
        "news": [
            {
                "headline": "Towns weigh winter road salt contracts",
                "source": "South County Independent",
                "town": "South Kingstown",
                "published_at": "2026-12-12T09:00:00-05:00",
                "url": "https://www.independentri.com/news/winter-salt",
                "body": "Full article text that must never be reproduced.",
            },
            # Stale headline (>7 days old) must be skipped even when news is approved.
            {
                "headline": "Old October town story",
                "source": "South County Independent",
                "town": "Narragansett",
                "published_at": "2026-10-15T09:00:00-04:00",
                "url": "https://www.independentri.com/news/old-story",
            },
        ],
    }


def test_sunday_edition_orders_sections_names_towns_and_defers_news(tmp_path):
    site_root = tmp_path / "site"
    seed_site(site_root)

    edition = digest.build_edition(
        sample_published(),
        edition_date="2026-12-13",
        base_url=BASE,
        now=NOW,
        site_root=site_root,
    )
    assert edition["towns"] == ["Narragansett", "North Kingstown", "South Kingstown"]
    assert len(edition["decisions"]) == 2
    assert len(edition["deadlines"]) == 1
    assert len(edition["outcomes"]) == 1
    assert len(edition["events"]) == 1
    # News is deferred by default.
    assert edition["news"] == []

    web_html, email_html, email_text = digest.render_edition(edition)
    web_page = BeautifulSoup(web_html, "html.parser")
    email_page = BeautifulSoup(email_html, "html.parser")

    expected_order = [
        "Upcoming decisions",
        "Open deadlines",
        "Verified outcomes",
        "Community events",
    ]
    assert [h.text for h in web_page.select("main section > h2")] == expected_order
    assert [h.text for h in email_page.select("h2")] == expected_order
    assert "Covers Narragansett, North Kingstown and South Kingstown." in web_page.text
    assert (
        "Covers Narragansett, North Kingstown and South Kingstown." in email_page.text
    )
    assert "Covers: Narragansett, North Kingstown and South Kingstown" in email_text
    assert "winter road salt" not in web_html.lower()
    assert "winter road salt" not in email_html.lower()
    assert "winter road salt" not in email_text.lower()
    for text in (web_page.text, email_page.text, email_text):
        assert not re.search(r"\bofficial\b", text, re.IGNORECASE)
    for raw in (web_html, email_html, email_text):
        assert not re.search(
            r"github|crzyc|pages\.dev|author|generator", raw, re.IGNORECASE
        )


def test_news_headlines_only_appear_when_approved_and_current(tmp_path):
    site_root = tmp_path / "site"
    seed_site(site_root)

    edition = digest.build_edition(
        sample_published(),
        edition_date="2026-12-13",
        base_url=BASE,
        now=NOW,
        site_root=site_root,
        news_enabled=True,
    )
    assert len(edition["news"]) == 1
    assert edition["news"][0]["headline"] == "Towns weigh winter road salt contracts"
    web_html, email_html, email_text = digest.render_edition(edition)
    for rendered in (web_html, email_html, email_text):
        assert "Towns weigh winter road salt contracts" in rendered
        assert "Old October town story" not in rendered
        assert "never be reproduced" not in rendered


def test_rejects_non_sunday_unpublished_internal_links_and_link_mismatch(tmp_path):
    site_root = tmp_path / "site"
    seed_site(site_root)

    with pytest.raises(ValueError, match="Sunday date"):
        digest.build_edition(
            sample_published(),
            edition_date="2026-12-14",
            base_url=BASE,
            now=NOW,
            site_root=site_root,
        )

    broken = sample_published()
    broken["decisions"][0]["url"] = "council/north-kingstown/missing-page/"
    with pytest.raises(ValueError, match="Unpublished internal link"):
        digest.build_edition(
            broken,
            edition_date="2026-12-13",
            base_url=BASE,
            now=NOW,
            site_root=site_root,
        )

    edition = digest.build_edition(
        sample_published(),
        edition_date="2026-12-13",
        base_url=BASE,
        now=NOW,
        site_root=site_root,
    )
    web_html, email_html, email_text = digest.render_edition(edition)
    tampered_email = email_html.replace(
        "https://www.northkingstownri.gov/Bids.aspx?BidID=123",
        "https://evil.example.com/phish",
    )
    with pytest.raises(ValueError, match="Email HTML links differ"):
        digest.verify_edition_links(edition, web_html, tampered_email, email_text)

    tampered_text = email_text.replace(
        "https://www.northkingstownri.gov/Calendar.aspx?EID=2239", ""
    )
    with pytest.raises(ValueError, match="Plain-text email links differ"):
        digest.verify_edition_links(edition, web_html, email_html, tampered_text)


def test_write_archive_retains_prior_dated_web_editions(tmp_path):
    site_root = tmp_path / "site"
    email_root = tmp_path / "pilot/digest"
    store = email_root / "editions.json"
    seed_site(site_root)

    first = digest.build_edition(
        sample_published(),
        edition_date="2026-12-13",
        base_url=BASE,
        now=NOW,
        site_root=site_root,
    )
    web1, html1, txt1 = digest.write_archive(
        first, site_output=site_root, email_output=email_root, archive_store=store
    )
    assert web1.exists() and html1.exists() and txt1.exists()

    second_data = {
        "towns": ["North Kingstown", "Narragansett", "South Kingstown"],
        "decisions": [],
        "deadlines": [],
        "outcomes": [],
        "events": [],
    }
    second = digest.build_edition(
        second_data,
        edition_date="2026-12-20",
        base_url=BASE,
        now=datetime(2026, 12, 20, 8, 0, tzinfo=EASTERN),
        site_root=site_root,
    )
    web2, html2, txt2 = digest.write_archive(
        second, site_output=site_root, email_output=email_root, archive_store=store
    )

    # Both dated web editions remain on disk and appear newest-first in the archive index.
    assert web1.exists() and web2.exists()
    assert html2.exists() and txt2.exists()
    index = BeautifulSoup((site_root / "digest/index.html").read_text(), "html.parser")
    dates = [el.text for el in index.select(".pastlist .meta")]
    assert dates == ["2026-12-20", "2026-12-13"]
