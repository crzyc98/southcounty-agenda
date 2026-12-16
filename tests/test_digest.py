import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from bs4 import BeautifulSoup

from sca import digest, weekly
from sca.build import council
from sca.build.site import build_site
from sca.delivery import is_stale, save_ledger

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


def live_site(site_root, now=NOW):
    """Build the public pages from saved data, as the weekly workflow does."""
    published, collected = {}, {}
    council.build(
        output=site_root / "council",
        digest=True,
        published=published,
        collected=collected,
        now=now,
    )
    build_site(Path("data"), site_root, BASE, True, published=published, now=now)
    return collected


def test_sunday_edition_builds_from_saved_data(tmp_path):
    site_root, store = tmp_path / "site", tmp_path / "digest"
    collected = live_site(site_root)
    week = weekly.load_week(Path("data/2026-12-14/summaries.json"))
    # One cancelled council meeting must not reach readers.
    cancelled = next(m for m in week["meetings"] if m["full"] == "Town Council")
    cancelled["cancelled"] = True
    collected["notices"]["North Kingstown"] = [
        {
            "items": [
                {
                    "kind": kind,
                    "area": f"{kind} area",
                    "ends": "Dec 18, 2026 at 10:00 AM EST",
                    "closes": "2026-12-18T10:00:00-05:00",
                    "url": "https://www.northkingstownri.gov/bids.aspx?bidID=404",
                }
                for kind in ("bid", "hearing", "road closure")
            ]
        }
    ]
    # Live recaps age out of the saved data, so supply one.
    for m in collected["meetings"]:
        m["recap"] = None
    collected["meetings"][0]["recap"] = {
        "status": "verified",
        "items": [
            {
                "action_label": "Approved",
                "summary": f"Councilors approved item {n}.",
                "proposed_amount": None,
                "approved_amount": None,
                "vote": None,
                "minutes_url": "https://opengov.sos.ri.gov/minutes.pdf",
            }
            for n in range(5)
        ],
    }
    args = {"store": store, "site_root": site_root, "base_url": BASE, "now": NOW}
    edition = digest.prepare_edition(week, collected, **args)

    assert not is_stale(edition, NOW)
    agendas = {d["agenda_url"] for d in edition["decisions"]}
    assert cancelled["url"] not in agendas
    for m in week["meetings"]:
        if m["hearing"] and not m["cancelled"] and not m["date_conflict"]:
            assert m["url"] in agendas
    assert len(edition["decisions"]) < len(week["meetings"])
    notices = [d["title"] for d in edition["deadlines"] if d["title"].endswith("area")]
    assert notices == ["bid area"]
    assert len(edition["outcomes"]) == digest.MAX_OUTCOMES
    folder = store / "2026-12-13"
    assert json.loads((folder / "edition.json").read_text()) == edition
    assert "&#39;" not in (folder / "email.txt").read_text()

    # The web page shows the same entries, and the sitemap lists it.
    digest.publish_archive(store, site_root, BASE)
    page = BeautifulSoup(
        (site_root / "digest/2026-12-13/index.html").read_text(), "html.parser"
    )
    assert len(page.select("#decisions .digest-entry p:not(:has(a))")) == sum(
        bool(d["summary"]) for d in edition["decisions"]
    )
    assert f"{BASE}digest/2026-12-13/</loc>" in (site_root / "sitemap.xml").read_text()

    # Next Sunday does not repeat these recaps.
    records = digest.published_records(
        week,
        collected,
        carried={o["url"].removeprefix(BASE) for o in edition["outcomes"]},
    )
    assert records["outcomes"] == []

    # The saved edition stays fixed once delivery begins.
    save_ledger(store / "sends.json", {"2026-12-13": {"status": "attempting"}})
    assert digest.prepare_edition(week, collected, **args) is None


def test_archive_keeps_past_editions_and_drops_withdrawn_copy(tmp_path):
    site_root, store = tmp_path / "site", tmp_path / "digest"
    seed_site(site_root)
    (site_root / "sitemap.xml").write_text("<urlset>\n</urlset>")
    for day in ("2026-12-13", "2026-12-20"):
        folder = store / day
        folder.mkdir(parents=True)
        edition = digest.build_edition(
            {**sample_published(), "towns": ["Narragansett"]},
            edition_date=day,
            base_url=BASE,
            now=datetime.fromisoformat(day + "T08:00:00-05:00"),
            site_root=site_root,
        )
        (folder / "edition.json").write_text(json.dumps(edition))
    kept = "council/north-kingstown/2026-12-14-1800/index.html"
    (site_root / kept).write_text(
        "<p>Public hearing on zoning\n definitions for data centers.</p>"
    )
    digest.publish_archive(store, site_root, BASE)

    index = BeautifulSoup((site_root / "digest/index.html").read_text(), "html.parser")
    dates = [el.text for el in index.select(".pastlist .meta")]
    assert dates == ["2026-12-20", "2026-12-13"]
    page = (site_root / "digest/2026-12-13/index.html").read_text()
    assert "definitions for data centers" in page
    # These pages no longer carry the preview or the recap.
    assert "South Kingstown Town Council" in page
    assert "snow shoveling" not in page
    assert "seasonal trash removal" not in page


def test_sunday_problem_is_reported_without_stopping_the_site(tmp_path):
    folder = Path("data/2026-12-14")
    site_root = tmp_path / "site"
    collected = live_site(site_root)
    line, problems = weekly.sunday_edition(folder, collected, site_root, BASE, NOW)
    assert line.startswith("Rehearsed privately") and not problems
    assert not (site_root / "digest").exists()
    store = tmp_path / "digest"
    line, problems = weekly.sunday_edition(
        folder, collected, site_root, BASE, NOW, store
    )
    assert line.startswith("Saved") and not problems
    assert (store / "2026-12-13/email.html").exists()

    later = datetime(2026, 12, 20, 8, 0, tzinfo=EASTERN)
    line, problems = weekly.sunday_edition(
        folder, collected, site_root, BASE, later, store
    )
    assert line == "Not built."
    assert "coming week is not saved" in problems[0]
    assert not (store / "2026-12-20").exists()


def test_outcomes_from_one_meeting_share_a_heading_and_one_minutes_link(tmp_path):
    site_root = tmp_path / "site"
    seed_site(site_root)
    published = sample_published()
    first = published["outcomes"][0]
    second = {
        **first,
        "action": "Deferred",
        "summary": "Boon Street market: the license hearing was continued.",
        "approved_amount": None,
        "capped_amount": "$1,200.00",
    }
    published["outcomes"] = [first, second]
    edition = digest.build_edition(
        published,
        edition_date="2026-12-13",
        base_url=BASE,
        now=NOW,
        site_root=site_root,
    )
    web_html, email_html, email_text = digest.render_edition(edition)
    for html in (web_html, email_html):
        page = BeautifulSoup(html, "html.parser")
        assert len(page.find_all("a", string="Narragansett Town Council")) == 1
        assert len(page.find_all("a", href=first["minutes_url"])) == 1
        assert "Approved up to: $1,200.00" in page.text
        assert "Vote from minutes" not in page.text
        assert "Cited in minutes" not in page.text
    assert email_text.count("Narragansett Town Council (") == 1
    assert email_text.count("Minutes: ") == 1
    assert "Approved up to: $1,200.00" in email_text
