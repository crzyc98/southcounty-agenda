"""Exercise a private five-council build without writing live review history."""

import re
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path

import pytest
import yaml
from bs4 import BeautifulSoup
from panel_helpers import evidence

from sca.build.council import build
from sca.daily import load, save
from sca.editorial import WITHHELD, validate_preview
from sca.verify_weekly import verify_councils

TOWNS = (
    "Charlestown",
    "North Kingstown",
    "Westerly",
    "Narragansett",
    "South Kingstown",
)
TITLES = [
    "Discussion of a change to the tax rolls",
    "Review of the road repair budget",
    "Pending litigation",
    "Personnel matter involving Private Resident",
]
LINES = [
    "The council may change the tax rolls.",
    "The council may review road repair costs.",
]


def reviewed_document(root, settings, town, mid, titles=TITLES, order=(0, 1, 2, 3)):
    body = f"{town} Town Council"
    ordered = [titles[i] for i in order]
    text = "\n".join([body, *ordered])
    version = sha256(text.encode()).hexdigest()
    agenda = f"https://example.org/agenda/{mid}.pdf"
    extracted = {"items": ordered, "text": text}
    save(root / "text" / f"{version}.json", extracted)
    record = {
        **extracted,
        "town": town,
        "body": body,
        "sha256": version,
        "document": agenda,
    }
    draft = {
        "sha256": version,
        "generated_on": "2026-12-12",
        "overview": [f"The {town} Town Council will discuss the tax rolls."],
        "evidence": [TITLES[0]],
        "items": [
            {"line": LINES[0], "evidence": "change to the tax rolls"},
            {"line": LINES[1], "evidence": "road repair budget"},
            {"line": TITLES[2], "evidence": TITLES[2]},
            {"line": WITHHELD, "evidence": ""},
        ],
        "terms": {"tax rolls": "A list of taxable property."},
        "tags": ["taxes"],
    }
    draft["items"] = [draft["items"][i] for i in order]
    doc = {
        "town": town,
        "body": body,
        "date": "2026-12-14",
        "url": agenda,
        "sha256": version,
        "versions": [{"sha256": version, "seen": "2026-12-11T08:00:00"}],
        "state": {
            "source": f"https://opengov.sos.ri.gov/x?MeetingID={mid}",
            "time": "19:00",
        },
        "status": "reviewed",
        "preview": validate_preview(draft, record, settings),
        "drafter": "private-model-id",
    }
    evidence(root, doc)
    return doc


def test_all_councils_render_reviewed_public_fields_only(tmp_path):
    root, out = tmp_path / "pilot", tmp_path / "public/council"
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    docs = {
        str(i): reviewed_document(root, settings, town, i)
        for i, town in enumerate(TOWNS, 1)
    }
    save(root / "state.json", {"documents": docs})
    published = {}
    build(root, out, date(2026, 12, 13), settings, digest=True, published=published)
    assert published.keys() == docs.keys()

    served = {}

    def fetch(route, mime):
        assert mime == "text/html"
        return served.setdefault(
            route, (out.parent / route / "index.html").read_bytes()
        )

    verify_councils(fetch, out.parent)
    assert set(served) == {
        "council/",
        "council/about/",
        "council/budgets/",
        *("council/" + path.removesuffix("index.html") for path in published.values()),
    }
    route = "council/" + published["5"].removesuffix("index.html")
    served[route] += b"<!-- Private Resident -->"
    with pytest.raises(ValueError, match="unexpected council content"):
        verify_councils(fetch, out.parent)

    home = BeautifulSoup((out / "index.html").read_text(), "html.parser")
    for mid, doc in docs.items():
        page = BeautifulSoup((out / published[mid]).read_text(), "html.parser")
        assert page.h1.text == doc["body"]
        assert "Monday, December 14, 2026 · 7:00 PM" in page.text
        assert [a["href"] for a in page.select(".btns a")] == [
            doc["url"],
            doc["state"]["source"],
        ]
        assert [li.text for li in page.select(".ai li")] == doc["preview"]["overview"]
        assert [li.text for li in page.select(".item-summary")] == LINES
        assert "2 other agenda items" in page.text
        assert page.select_one(".terms dt").text == "tax rolls"
        assert page.select_one(".terms dd").text == "A list of taxable property."
        label = page.select_one(".ai .label").text
        # Keep each index excerpt paired with its own date and document version.
        listing = home.find("a", href=published[mid]).find_parent("li")
        assert listing.select_one(".label").text == label
        assert doc["preview"]["overview"][0] in listing.text
        for field in (
            "AI",
            "Dec. 12, 2026",
            "Dec. 11, 2026",
            doc["sha256"][:8],
            "may contain errors",
        ):
            assert field in label

    about = BeautifulSoup((out / "about/index.html").read_text(), "html.parser")
    assert all(town in about.main.text for town in TOWNS)
    assert "Three other AI models" in about.main.text
    assert "without printing their titles" in about.main.text
    # Owner decisions for #24: unnamed, form-only contact, plain terms.
    for phrase in (
        "A South County resident runs the site",
        "Reports are private and never published",
        "the report form is the only way to contact it",
        "provided as is",
        "not legal advice",
    ):
        assert phrase in about.main.text
    assert "@" not in about.main.text and "mailto:" not in str(about)
    for path in out.rglob("*"):
        if path.is_file():
            markup = path.read_text()
            assert not re.search(
                r"github|crzyc98|private-model-id|sourceMappingURL|/Users/|pilot/",
                markup,
                re.IGNORECASE,
            )
            assert all(value not in markup for value in [*TITLES, WITHHELD])
            if path.suffix == ".html":
                page = BeautifulSoup(markup, "html.parser")
                assert "Unofficial" in page.footer.text
                assert not page.select('meta[name="author"],meta[name="generator"]')


def test_item_notice_matches_reviewed_source_and_expires(tmp_path):
    root, out = tmp_path / "pilot", tmp_path / "out"
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    instruction = (
        "To speak on this item in person, register with the town clerk "
        "by December 14, 2026 at 4:00 PM ET."
    )
    titles = [
        TITLES[0] + ". Watch the livestream.",
        TITLES[1] + ". " + instruction,
        TITLES[2],
        TITLES[3] + ". " + instruction,
    ]
    # Omit an intervening item to catch indexing into the unfiltered source list.
    doc = reviewed_document(root, settings, "North Kingstown", 1, titles, (0, 3, 1, 2))

    def render(timestamp, previews=True):
        save(root / "state.json", {"documents": {"1": doc}})
        published = {}
        build(
            root,
            out,
            settings=settings,
            now=datetime.fromisoformat(timestamp),
            published=published,
            previews=previews,
        )
        return BeautifulSoup((out / published["1"]).read_text(), "html.parser")

    before = "2026-12-14T20:59:59+00:00"
    page = render(before)
    first, second = page.select(".items li")
    assert [a["href"] for a in page.select(".notice-link")] == [doc["url"]] * 2
    assert first.select_one("[data-expires]") is None
    details = second.select_one("[data-expires]")
    assert details.has_attr("hidden")
    assert details["data-expires"] == "2026-12-14T16:00:00-05:00"
    assert (
        "In person" in details.text and "Register with the town clerk" in details.text
    )
    assert "December 14, 2026" in details.text
    assert "Private Resident" not in str(page)
    expired = render("2026-12-14T21:00:00+00:00")
    assert "Register with" not in str(expired)
    assert len(expired.select(".notice-link")) == 2
    assert not render(before, previews=False).select(".notice-link")
    doc["state"]["time"] = "15:00"
    assert not render(before).select("[data-expires]")
    doc["state"]["time"] = "19:00"
    doc["versions"].append({"sha256": "revised"})
    assert not render(before).select(".notice-link")

    written = [
        TITLES[0] + ". Deliver written comments on this item to the town clerk "
        "by December 14, 2026 at 4 PM ET.",
        *TITLES[1:],
    ]
    doc = reviewed_document(root, settings, "North Kingstown", 1, written)
    details = render(before).select_one("[data-expires]")
    assert "Deliver written comments to the town clerk" in details.text
    assert "registration" not in details.text.lower()
    doc = reviewed_document(root, settings, "Westerly", 1, written)
    assert not render(before).select(".notice-link, [data-expires]")


def test_publication_is_bound_to_each_scored_preview(tmp_path):
    root, out = tmp_path / "pilot", tmp_path / "site"
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    docs = {
        str(i): reviewed_document(root, settings, town, i)
        for i, town in enumerate(TOWNS, 1)
    }
    reviews = load(root / "reviews.json", [])
    reviews[0].pop("panel")
    for judge in ("gemini-4-neon", "claude-fable-5-2"):
        reviews[1]["panel"][judge]["violations"] = ["wrong stage"]
    docs["3"]["preview"]["overview"][0] = "Replaced after review."
    reviews.append(dict(reviews[3], violations=["withdrawn"]))
    save(root / "reviews.json", reviews)
    save(root / "state.json", {"documents": docs})
    published = {}
    build(root, out, date(2026, 12, 13), settings, digest=True, published=published)
    for key in docs:
        page = BeautifulSoup((out / published[key]).read_text(), "html.parser")
        assert bool(page.select(".ai")) == (key == "5")
        assert page.select_one(".btn.main")
