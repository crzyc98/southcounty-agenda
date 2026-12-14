import json
import re
from datetime import date
from pathlib import Path

import pytest
import yaml
from bs4 import BeautifulSoup
from panel_helpers import evidence

from sca.build.council import build

SETTINGS = yaml.safe_load(Path("config/pilot.yaml").read_text())
URL = "https://clerkshq.com/Content/Westerly-ri/council/2026/dec14_26dk.htm"
ITEMS = ["1. CALL TO ORDER", "2. Condolence – A Private Resident", "3. Tax rolls"]
PREVIEW = {
    "source_version": "abcdef0123456789",
    "overview": ["The council will consider a change to the tax rolls."],
    "evidence": ["Tax rolls"],
    "items": [
        {"line": ITEMS[0], "evidence": ITEMS[0], "kind": "title_only"},
        {"line": "Withheld pending review.", "evidence": "", "kind": "withheld"},
        {"line": "A change to the tax rolls.", "evidence": "x", "kind": "summary"},
    ],
    "terms": {"tax rolls": "The list of taxable property."},
    "tags": ["taxes"],
    "generated_on": "2026-12-12",
    "label": "AI-generated preview. May contain errors.",
}


def site(tmp_path, status, digest=False):
    doc = {
        "town": "Westerly",
        "body": "Westerly Town Council",
        "date": "2026-12-14",
        "time": "18:00",
        "url": URL,
        "sha256": "abcdef0123456789",
        "versions": [{"sha256": "abcdef0123456789", "seen": "2026-12-12T19:08:20"}],
        "state": {
            "source": "https://opengov.sos.ri.gov/x?MeetingID=1",
            "time": "18:00",
        },
        "status": status,
        "preview": PREVIEW,
    }
    root = tmp_path / "pilot"
    (root / "text").mkdir(parents=True)
    evidence(root, doc)
    (root / "state.json").write_text(json.dumps({"documents": {URL: doc}}))
    (root / "text/abcdef0123456789.json").write_text(json.dumps({"items": ITEMS}))
    (root / "corrections.json").write_text(
        json.dumps([{"url": URL, "date": "2026-12-15", "note": "Fixed a figure."}])
    )
    out = tmp_path / "out"
    build(root, out, date(2026, 12, 13), SETTINGS, digest)
    return out


def read(path):
    return BeautifulSoup(path.read_text(), "html.parser")


def test_reviewed_preview_is_labeled_and_sourced(tmp_path):
    out = site(tmp_path, "reviewed", digest=True)
    page = read(out / "westerly/2026-12-14-1800/index.html")
    label = page.select_one(".label").text
    assert label.startswith(
        "AI preview · written Dec. 12, 2026 from the agenda retrieved Dec. 12, 2026"
    )
    assert "abcdef01" in label and "may contain errors" in label
    assert len(page.select(".label")) == 1
    assert page.select_one(".btn.main")["href"] == URL
    assert "Monday, December 14, 2026 · 6:00 PM" in page.text
    assert [li.text for li in page.select(".item-summary")] == [
        "A change to the tax rolls."
    ]
    assert "2 other agenda items are not summarized here" in page.text
    assert "CALL TO ORDER" not in page.text
    # Raw agenda titles are never printed: they can name private residents.
    assert "Private Resident" not in page.text and "3. Tax rolls" not in page.text
    assert "Fixed a figure." in page.text
    assert (
        page.select_one("#report")["data-page"] == "/council/westerly/2026-12-14-1800/"
    )
    home = read(out / "index.html")
    assert home.title.text.endswith("· South County Agenda · RI")
    assert "Washington County, Rhode Island" in home.select_one(".tagline").text
    assert "change to the tax rolls" in home.select_one(".list").text
    assert home.select_one(".list .label").text == label
    assert read(out / "westerly/index.html").select_one(".list .label").text == label
    assert len(read(out / "westerly/index.html").select(".list li")) == 1
    assert (
        "No council agenda is posted yet" in read(out / "charlestown/index.html").text
    )


def test_unreviewed_meetings_show_agenda_wording_only(tmp_path):
    out = site(tmp_path, "awaiting_manual_review")
    page = read(out / "westerly/2026-12-14-1800/index.html")
    assert not page.select(".ai") and "tax rolls" not in page.text.lower()
    assert "CALL TO ORDER" not in page.text and "No preview yet" in page.text
    assert not page.select("#report")  # the form needs the published site


def test_no_project_traces_or_official_claims(tmp_path):
    out = site(tmp_path, "reviewed")
    for path in out.rglob("*.html"):
        text = path.read_text()
        assert not re.search(
            r"github|crzyc|pages\.dev|author|generator", text, re.IGNORECASE
        )
        assert not re.search(r"\bofficial\b", read(path).text, re.IGNORECASE)
        assert "Unofficial" in read(path).footer.text


def test_council_venue_and_published_paths_follow_state_ids(tmp_path):
    out = site(tmp_path, "reviewed")
    root = tmp_path / "pilot"
    state = root / "state.json"
    docs = json.loads(state.read_text())["documents"]
    docs["other"] = {
        **docs[URL],
        "url": "https://example.org/other.pdf",
        "state": {
            "source": "https://opengov.sos.ri.gov/x?MeetingID=2",
            "time": "17:30",
        },
    }
    state.write_text(json.dumps({"documents": docs}))
    published = {"outdated": "stale/index.html"}
    venues = {
        "1": "Council <Hall>, 45 Broad Street, RI, 02891",
        "2": "  ",
        "3": "Wrong room",
    }
    build(
        root,
        out,
        date(2026, 12, 13),
        SETTINGS,
        True,
        venues=venues,
        published=published,
    )
    assert published == {
        "1": "westerly/2026-12-14-1800/index.html",
        "2": "westerly/2026-12-14-1730/index.html",
    }
    first = read(out / published["1"]).select_one(".lede")
    assert first.text.endswith("6:00 PM · Council <Hall>, 45 Broad Street")
    assert not first.find("hall")
    assert read(out / published["2"]).select_one(".lede").text.endswith("5:30 PM")
    assert [p.text for p in read(out / "index.html").select(".when")] == [
        "Monday, December 14, 2026 · 5:30 PM",
        first.text,
    ]

    # An ambiguous state reference cannot supply a venue or a weekly link.
    docs["other"]["state"]["source"] += "&MeetingID=1"
    state.write_text(json.dumps({"documents": docs}))
    build(root, out, venues=venues, published=published)
    assert list(published) == ["1"]

    # Two different filings cannot link to a single overwritten output path.
    docs["other"]["state"].update(
        source="https://example.org/?MeetingID=2", time="18:00"
    )
    state.write_text(json.dumps({"documents": docs}))
    build(root, out, venues=venues, published=published)
    assert published == {}


@pytest.mark.parametrize(
    "problem", ["version", "date", "missing", "alignment", "sensitive"]
)
def test_unverifiable_review_keeps_links_but_no_preview(tmp_path, problem):
    out = site(tmp_path, "reviewed")
    root = tmp_path / "pilot"
    state = root / "state.json"
    data = json.loads(state.read_text())
    preview = data["documents"][URL]["preview"]
    source = root / "text/abcdef0123456789.json"
    if problem == "version":
        preview["source_version"] = "superseded"
    elif problem == "date":
        del preview["generated_on"]
    elif problem == "missing":
        source.unlink()
    elif problem == "alignment":
        preview["items"].pop()
    else:
        source.write_text(
            json.dumps({"items": [ITEMS[0], "Closed session on Tax rolls", ITEMS[2]]})
        )
    state.write_text(json.dumps(data))
    build(root, out)
    page = read(out / "westerly/2026-12-14-1800/index.html")
    assert page.select_one(".btn.main")["href"] == URL
    assert "State meeting notice" in page.text
    assert not page.select(".ai, .items, .terms")
    for path in out.rglob("*.html"):
        assert "tax rolls" not in path.read_text().lower()


def test_old_review_cannot_expose_sensitive_item_as_summary(tmp_path):
    out = site(tmp_path, "reviewed")
    root = tmp_path / "pilot"
    source = root / "text/abcdef0123456789.json"
    source.write_text(json.dumps({"items": ["Employee suspension", *ITEMS[1:]]}))
    state = root / "state.json"
    data = json.loads(state.read_text())
    data["documents"][URL]["preview"]["items"][0] = {
        "kind": "summary",
        "line": "Private Resident faces a hearing.",
        "evidence": "Employee suspension",
    }
    evidence(root, data["documents"][URL])
    state.write_text(json.dumps(data))
    build(root, out)
    page = read(out / "westerly/2026-12-14-1800/index.html")
    assert "2 other agenda items" in page.text
    assert "Private Resident" not in str(page)
    assert len(page.select(".items li")) == 1
