"""Exercise a private five-council build without writing live review history."""

import re
from datetime import date
from hashlib import sha256
from pathlib import Path

import yaml
from bs4 import BeautifulSoup

from sca.build.council import build
from sca.daily import save
from sca.editorial import WITHHELD, validate_preview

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


def reviewed_document(root, settings, town, mid):
    body = f"{town} Town Council"
    text = "\n".join([body, *TITLES])
    version = sha256(text.encode()).hexdigest()
    agenda = f"https://example.org/agenda/{mid}.pdf"
    extracted = {"items": TITLES, "text": text}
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
    return {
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
        assert [li.text for li in page.select(".items li")] == LINES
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
    assert "different AI model" in about.main.text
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
