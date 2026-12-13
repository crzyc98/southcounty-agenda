"""Town News Flash feeds saved December 13, 2026, plus synthetic dated entries."""

from pathlib import Path

import pytest

from sca.notice_sources import SOURCES, fetch_notices

FIXTURES = Path(__file__).parent / "fixtures" / "notices"
TOWN = "North Kingstown"
URL = SOURCES[TOWN][0]
LINK = "https://www.northkingstownri.gov/CivicAlerts.aspx?aid=123"
HEARING = (
    "The Town Council will hold a public hearing on a townwide budget "
    "on December 17, 2026, at 6:30 p.m."
)
CLOSURE = "Main Street will be closed on June 10, 2027 from 9 AM until 3:30 PM."


@pytest.mark.parametrize("town", SOURCES)
def test_saved_feed_needs_explicit_area_and_dates(town):
    # North Kingstown has no entries. Narragansett gives a hearing venue but
    # no affected area. South Kingstown's advisory has no closure end time.
    path = FIXTURES / (town.lower().replace(" ", "") + ".xml")
    assert fetch_notices(town, SOURCES[town][0], lambda url: path.read_bytes()) == []


def parse(title, description, link=LINK):
    empty = (FIXTURES / "northkingstown.xml").read_text()
    item = f"""<item>
        <title>{title}</title><link>{link}</link>
        <pubDate>Wed, 18 Nov 2026 10:48:27 -0500</pubDate>
        <description>{description}</description>
        </item>"""
    data = empty.replace("</channel>", item + "</channel>").encode()
    return fetch_notices(TOWN, URL, lambda url: data)


def test_hearing_uses_announced_time_not_post_date():
    assert parse("Public Hearing", HEARING) == [
        {
            "kind": "hearing",
            "issuer": "North Kingstown Town Council",
            "area": "townwide",
            "starts": "2026-12-17T18:30:00-05:00",
            "ends": "2026-12-17T18:30:00-05:00",
            "url": LINK,
        }
    ]


def test_road_closure():
    assert parse("Road Closure - Main Street", CLOSURE) == [
        {
            "kind": "road closure",
            "issuer": "Town of North Kingstown",
            "area": "Main Street",
            "starts": "2027-06-10T09:00:00-04:00",
            "ends": "2027-06-10T15:30:00-04:00",
            "url": LINK,
        }
    ]


@pytest.mark.parametrize(
    ("title", "description"),
    [
        ("Cancelled Public Hearing", HEARING),
        ("Public Hearing", HEARING.replace("townwide ", "")),
        ("Public Hearing", HEARING.replace("townwide budget", "1 Main Street")),
        ("Public Hearing", HEARING.replace("December 17", "February 30")),
        ("Road Closure - Church Street", CLOSURE),
        ("Road Closure", CLOSURE.replace("3:30 PM", "5 AM")),
        ("Road Closure", CLOSURE.replace("3:30 PM", "further notice")),
        ("Road Closure", CLOSURE + " Weather permitting."),
        (
            "Road Closure",
            CLOSURE.replace("June 10, 2027", "March 8, 2026").replace("9 AM", "2 AM"),
        ),
    ],
)
def test_ambiguous_incomplete_or_private(title, description):
    assert parse(title, description) == []


@pytest.mark.parametrize(
    "data",
    [b"<", b"<rss><channel/></rss>", (FIXTURES / "narragansett.xml").read_bytes()],
)
def test_unexpected_feed_fails_check(data):
    with pytest.raises(ValueError):
        fetch_notices(TOWN, URL, lambda url: data)


def test_wrong_town_link_fails_check():
    with pytest.raises(ValueError):
        parse("Road Closure", CLOSURE, LINK.replace("north", "south"))
