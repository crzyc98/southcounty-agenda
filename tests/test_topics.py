"""Topic pages built from consistent agenda tags (#39)."""

import copy
import json
import re
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from bs4 import BeautifulSoup
from panel_helpers import approve

from sca import topics
from sca.build import council

EASTERN = ZoneInfo("America/New_York")
NOW = datetime(2027, 4, 15, 9, 0, tzinfo=EASTERN)


def _settings(*, enabled=True):
    settings = copy.deepcopy(yaml.safe_load(Path("config/pilot.yaml").read_text()))
    settings["content"]["topics"] = enabled
    return settings


def _make_doc(root, town, day, mid, tags, *, status="awaiting_manual_review"):
    version = f"{mid:064x}"
    url = f"https://example.org/agendas/{mid}.pdf"
    state_url = f"https://opengov.sos.ri.gov/OpenMeetingsPublic/OpenMeetingDashboard?MeetingID={mid}"
    doc = {
        "town": town,
        "body": f"{town} Town Council",
        "date": day,
        "time": "18:00",
        "url": url,
        "sha256": version,
        "versions": [{"sha256": version, "seen": f"{day}T09:00:00-05:00"}],
        "state": {"source": state_url, "time": "18:00"},
        "status": status,
        "drafter": "model-a",
        "preview": {
            "source_version": version,
            "overview": [f"{town} council preview for {day}."],
            "evidence": [f"{town} council item"],
            "items": [
                {
                    "line": "1. Call to Order",
                    "evidence": "1. Call to Order",
                    "kind": "title_only",
                },
                {
                    "line": f"Summary for {day}.",
                    "evidence": f"{town} council item",
                    "kind": "summary",
                },
            ],
            "terms": {},
            "tags": tags,
            "generated_on": day,
            "prompt": "preview-v1",
            "label": "AI-generated preview. May contain errors.",
        },
    }
    (root / "text").mkdir(exist_ok=True)
    (root / "text" / f"{version}.json").write_text(
        json.dumps({"items": ["1. Call to Order", f"2. {town} council item"]})
    )
    return url, doc


def _populate(root, specs):
    docs = {}
    for town, day, mid, tags in specs:
        url, doc = _make_doc(root, town, day, mid, tags)
        docs[url] = doc
    (root / "state.json").write_text(json.dumps({"documents": docs}))
    for _, _, mid, _ in specs:
        approve(root, f"{mid:064x}", None, NOW)


def test_topics_switch_is_off_by_default():
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    assert settings["content"]["topics"] is False


def test_requires_several_months_of_consistent_tags_before_publishing(tmp_path):
    settings = _settings(enabled=True)
    _populate(
        tmp_path,
        [
            ("Westerly", "2026-12-14", 1, ["budget"]),
            ("Westerly", "2027-01-12", 2, ["budget"]),
        ],
    )
    out = tmp_path / "site"
    council.build(tmp_path, out, date(2027, 4, 15), settings)
    # Only two months covered (< MIN_MONTHS=3): topics stay unpublished.
    assert not (out / "topics").exists()
    home = BeautifulSoup((out / "index.html").read_text(), "html.parser")
    assert "Topics" not in {a.text for a in home.select("header nav a")}


def test_inconsistent_tags_prevent_publishing_and_report_gap(tmp_path):
    settings = _settings(enabled=True)
    _populate(
        tmp_path,
        [
            ("Westerly", "2026-12-14", 1, ["budget"]),
            ("Westerly", "2027-01-12", 2, ["budget"]),
            ("Westerly", "2027-02-09", 3, ["budget", "invented-tag"]),
        ],
    )
    documents = json.loads((tmp_path / "state.json").read_text())["documents"]
    reviews = json.loads((tmp_path / "reviews.json").read_text())
    result = topics.collect(documents, reviews, settings)
    assert result["ready"] is False
    assert result["gaps"]["inconsistent_tags"] == ["invented-tag"]

    out = tmp_path / "site"
    council.build(tmp_path, out, date(2027, 4, 15), settings)
    assert not (out / "topics").exists()


def test_topic_pages_link_dated_records_display_gaps_and_follow_editorial_rules(
    tmp_path,
):
    settings = _settings(enabled=True)
    _populate(
        tmp_path,
        [
            ("Westerly", "2026-12-14", 10, ["budget", "taxes"]),
            ("North Kingstown", "2027-01-11", 11, ["budget"]),
            # 2027-02 intentionally missing to test gap reporting.
            ("Narragansett", "2027-03-08", 12, ["coastal", "budget"]),
            ("South Kingstown", "2027-03-22", 13, []),  # untagged reviewed meeting
        ],
    )
    out = tmp_path / "site"
    council.build(tmp_path, out, date(2027, 4, 15), settings)

    index_path = out / "topics/index.html"
    assert index_path.is_file()
    index = BeautifulSoup(index_path.read_text(), "html.parser")
    assert "2026-12-14 through 2027-03-08" in index.text
    assert "2027-02" in index.text  # missing month displayed
    assert "1 reviewed meeting has no topic tags" in index.text
    assert "Charlestown" in index.text  # uncovered enabled town displayed
    assert "New Shoreham" in index.text  # disabled town displayed

    budget = BeautifulSoup(
        (out / "topics/budget/index.html").read_text(), "html.parser"
    )
    entries = budget.select("ul.list li")
    assert len(entries) == 3
    assert "2027-03-08" in entries[0].text  # newest first
    assert entries[0].select_one('a[href="https://example.org/agendas/12.pdf"]')
    assert entries[0].select_one(
        'a[href="../../narragansett/2027-03-08-1800/index.html"]'
    )
    assert "AI preview · written 2027-03-08" in entries[0].text
    assert "may contain errors" in entries[0].text

    # Empty topic still renders cleanly with an explicit coverage statement.
    housing = BeautifulSoup(
        (out / "topics/housing/index.html").read_text(), "html.parser"
    )
    assert "No reviewed meetings have been tagged housing" in housing.text

    # Editorial hygiene across all generated topic pages.
    for page_path in (out / "topics").rglob("*.html"):
        raw = page_path.read_text()
        soup = BeautifulSoup(raw, "html.parser")
        assert not re.search(
            r"github|crzyc|pages\.dev|author|generator", raw, re.IGNORECASE
        )
        assert not re.search(r"\bofficial\b", soup.text, re.IGNORECASE)
        assert "Unofficial" in soup.footer.text

    # Turning the switch off hides topic pages completely.
    off_out = tmp_path / "site-off"
    council.build(tmp_path, off_out, date(2027, 4, 15), _settings(enabled=False))
    assert not (off_out / "topics").exists()


def test_topics_handles_bad_urls_stale_versions_and_unsafe_overviews(tmp_path):
    settings = _settings(enabled=True)
    docs = {}
    for town, day, mid, tags in [
        ("Westerly", "2026-12-14", 20, ["budget"]),
        ("North Kingstown", "2027-01-11", 21, ["budget"]),
        ("Narragansett", "2027-02-08", 22, ["budget"]),
        ("South Kingstown", "2027-03-08", 23, ["budget"]),
    ]:
        url, doc = _make_doc(tmp_path, town, day, mid, tags)
        docs[url] = doc

    # 1. Non-web state filing link does not crash; state_url stays None.
    docs["https://example.org/agendas/20.pdf"]["state"]["source"] = "?MeetingID=20"

    # 2. Invalid/missing document URL increments skipped_unverified instead of raising.
    docs["https://example.org/agendas/21.pdf"]["url"] = "javascript:alert(1)"

    # 4. Non-council board overview with a private street address is suppressed.
    board_doc = docs["https://example.org/agendas/23.pdf"]
    board_doc["body"] = "South Kingstown Zoning Board of Review"
    board_doc["preview"]["overview"] = ["Variance request for 44 Lafayette Avenue."]

    (tmp_path / "state.json").write_text(json.dumps({"documents": docs}))
    for mid in (20, 21, 22, 23):
        approve(tmp_path, f"{mid:064x}", None, NOW)

    state = json.loads((tmp_path / "state.json").read_text())
    reviews = json.loads((tmp_path / "reviews.json").read_text())
    docs = state["documents"]

    # 3. Stale versions[-1] (after approval) excludes the outdated preview.
    docs["https://example.org/agendas/22.pdf"]["versions"].append(
        {"sha256": "f" * 64, "seen": "2027-02-09T09:00:00-05:00"}
    )

    result = topics.collect(docs, reviews, settings, min_months=2)
    assert result["gaps"]["skipped_unverified"] == 1
    budget = next(t for t in result["topics"] if t["slug"] == "budget")
    assert len(budget["entries"]) == 2
    by_town = {e["town"]: e for e in budget["entries"]}
    assert by_town["Westerly"]["state_url"] is None
    assert by_town["South Kingstown"]["overview"] == ""
