"""Trimmed CivicPlus bid listing and detail from North Kingstown, Dec. 13, 2026."""

from pathlib import Path

import pytest

from sca.bid_notices import SOURCES, fetch_notices

FIXTURES = Path("tests/fixtures/bids")
TOWN = "North Kingstown"
URL = SOURCES[TOWN][0]
DETAIL = "https://www.northkingstownri.gov/bids.aspx?bidID=404"
PAGES = {
    URL: (FIXTURES / "listing.html").read_bytes(),
    DETAIL: (FIXTURES / "detail.html").read_bytes(),
}


def test_bid_site_and_dates_from_town_only():
    # Two other open bids lack a project site. One gives a pre-bid venue.
    assert fetch_notices(TOWN, URL, PAGES.__getitem__) == [
        {
            "kind": "bid",
            "issuer": "Town of North Kingstown",
            "area": "NKGC Clubhouse",
            "starts": "2026-12-02T14:30:00-05:00",
            "ends": "2027-01-08T10:00:00-05:00",
            "url": DETAIL,
        }
    ]


@pytest.mark.parametrize("town", ["Narragansett", "South Kingstown"])
def test_explicit_empty_listing(town):
    page = f"""<title>Bid Postings • {town}</title>
        <div class="bidItems listItems"><div>
        There are no open bid postings at this time.
        </div></div>""".encode()
    assert fetch_notices(town, SOURCES[town][0], lambda url: page) == []


@pytest.mark.parametrize(
    ("key", "old", "new"),
    [
        (URL, b"3 Bids", b"4 Bids"),
        (URL, b"bidItems", b"unrecognized"),
        (URL, b"bids.aspx?", b"https://example.org/bids.aspx?"),
        (DETAIL, b"bidID=404", b"bidID=405"),
        (DETAIL, b"Open", b"Cancelled"),
        (DETAIL, b"1/8/2027", b"1/9/2027"),
        (DETAIL, b"12/2/2026", b"1/9/2027"),
        (DETAIL, b"Publication Date/Time:", b"Unknown:"),
        (DETAIL, b"12/2/2026 2:30 PM", b"11/1/2026 1:30 AM"),
    ],
)
def test_incomplete_or_changed_bid_source_fails_refresh(key, old, new):
    pages = {**PAGES, key: PAGES[key].replace(old, new)}
    with pytest.raises(ValueError):
        fetch_notices(TOWN, URL, pages.__getitem__)


def test_wrong_town_rejected_before_fetch():
    with pytest.raises(ValueError):
        fetch_notices("Narragansett", URL, lambda _: pytest.fail("wrong site"))


@pytest.mark.parametrize(
    "title",
    [
        b"Town Hall pre-bid meeting",
        b"Town Hall and Public Library",
        b"Canceled Town Hall repairs",
    ],
)
def test_ambiguous_site_is_skipped(title):
    page = PAGES[URL].replace(b"NKGC CLUBHOUSE", title)
    assert fetch_notices(TOWN, URL, {URL: page}.__getitem__) == []
