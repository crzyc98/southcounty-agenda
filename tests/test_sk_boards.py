"""Private South Kingstown replay. No state, reports or release evidence leave tmp_path."""

from datetime import datetime
from pathlib import Path

import pytest
import yaml
from bs4 import BeautifulSoup
from panel_helpers import approve

from sca import daily, extraction
from sca.build import council
from sca.build.site import build_site
from sca.editorial import WITHHELD
from sca.sources import ri

FIX = Path(__file__).parent / "fixtures/sk_boards"
TOWN = "South Kingstown"
NOW = datetime(2026, 12, 8, 8, tzinfo=daily.EASTERN)
FILINGS = {
    "school": ("School Committee", 3349, 1096839, "20261208170000", 21),
    "planning": ("Planning Board", 3343, 1096646, "20261208183000", 9),
    "zoning": ("Zoning Board of Review", 3356, 1096915, "20261216190000", 8),
}
# One substantive item per board, with every other item explicitly withheld.
SAMPLES = {
    "school": (
        "The school committee will discuss and may act on a tentative budget timeline.",
        "The school committee may act on the tentative schedule and process for preparing the budget.",
        "Discussion/Action: Tentative FY28 Budget Timeline and Process",
    ),
    "planning": (
        "The board will review district boundaries for a neighborhood project as part of its recommendations to the town council.",
        "The board will discuss next steps for the neighborhood project as part of its recommendations to the town council.",
        (
            "Recommendations to Town Council: 1. Old Tower Hill Road Neighborhood Project, Form-Based Code: "
            "a. Review of Use Table. b. Discussion and formulation of next steps. c. Review of District Boundaries."
        ),
    ),
    "zoning": (
        "The board will consider a request to allow a deck 10 feet from the rear property line instead of the required 30 feet.",
        "An applicant seeks a 20-foot exception to the 30-foot rear yard requirement for a deck.",
        (
            "The applicant seeks to construct a 12' x 14' deck attached to the existing dwelling. "
            "The deck will be 10' from the rear property line. The required rear yard setback is 30’, "
            "therefore, relief of 20' is requested."
        ),
    ),
}


def draft(name, doc, items):
    overview, line, overview_quote = SAMPLES[name]
    # The splitter separates section headings from numbered items with a dash.
    quote = overview_quote.replace("Town Council: 1.", "Town Council: — 1.")
    return {
        "drafter": "fixture-writer",
        "sha256": doc["sha256"],
        "generated_on": NOW.date().isoformat(),
        "overview": [overview],
        "evidence": [overview_quote],
        "items": [
            {"line": line, "evidence": quote}
            if quote in " ".join(item.split())
            else {"line": WITHHELD, "evidence": ""}
            for item in items
        ],
        "terms": {},
        "tags": [],
    }


@pytest.fixture
def replay(tmp_path, monkeypatch):
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    settings["towns"] = {TOWN: settings["towns"][TOWN]}
    towns = yaml.safe_load(Path("config/towns.yaml").read_text())
    pages = {}
    # Reconstruct expired Dec 8 rows from the state dashboard. Use the saved
    # Dec 16 row verbatim, including its dashboard link.
    listing = (FIX / "zoning-listing.html").read_text()
    for name, (board, entity, mid, stamp, _) in FILINGS.items():
        if name != "zoning":
            row = f"""<tr><td><a href="/OpenMeetingsPublic/OpenMeetingDashboard?subtopmenuId=201&amp;EntityID={entity}&amp;MeetingID={mid}">{TOWN} {board}</a></td>
            <td id="hdnCompletedDateSeq">{stamp}</td></tr>"""
            listing = listing.replace("</tbody>", row + "</tbody>")
        detail = (FIX / f"{name}-detail.html").read_bytes()
        pages[f"{ri.BASE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID={mid}"] = (
            detail
        )
        pages[ri.agenda_url(BeautifulSoup(detail, "html.parser"))] = (
            FIX / f"{name}.pdf"
        ).read_bytes()
    pages[ri.BASE + "/openmeetings"] = listing.encode()

    def get(url):
        if url.startswith(towns[TOWN]["council"]["agenda_url"]):
            return b'{"value":[]}'
        if url not in pages:
            raise ValueError("unavailable")
        return pages[url]

    def ocr(content, row):
        assert content == (FIX / "zoning.pdf").read_bytes()
        return (FIX / "zoning-ocr.txt").read_text()

    monkeypatch.setattr(extraction, "ocr_pdf", ocr)

    def run(offline=False):
        return daily.run(settings, towns, get, NOW, tmp_path, offline=offline)

    return run, settings, pages


def documents(root):
    return {
        d["body"]: d for d in daily.load(root / "state.json", {})["documents"].values()
    }


def test_board_replay_and_review(replay, tmp_path):
    run, settings, _pages = replay
    assert not run()["alerts"]
    docs = documents(tmp_path)
    assert len(docs) == len(daily.load(tmp_path / "queue.json", [])) == 3
    for name, (board, entity, mid, stamp, count) in FILINGS.items():
        doc = docs[f"{TOWN} {board}"]
        assert doc["state"]["source"].endswith(f"EntityID={entity}&MeetingID={mid}")
        when = datetime.strptime(stamp, "%Y%m%d%H%M%S")
        assert doc["date"] == when.date().isoformat()
        assert doc["state"]["time"] == when.strftime("%H:%M")
        record = daily.record(doc, tmp_path)
        assert len(record["items"]) == count
        if name == "planning":
            assert record["items"][-1] == "I. Adjournment:"
        sample = draft(name, doc, record["items"])
        assert sum(bool(item["evidence"]) for item in sample["items"]) == 1
        with pytest.raises(ValueError, match="Excerpt"):
            daily.check_draft(
                {**sample, "evidence": ["not in this filing"]}, doc, tmp_path, settings
            )
        daily.save(tmp_path / "drafts" / f"{doc['sha256']}.json", sample)
    assert run(True)["counts"]["awaiting_manual_review"] == 3
    for doc in docs.values():
        with pytest.raises(ValueError, match="different automated model"):
            daily.review(
                tmp_path, doc["sha256"], None, [], NOW, "fixture-writer (automated)"
            )
        approve(tmp_path, doc["sha256"], None, NOW)
    assert run(True)["gate"]["qualified"] == 3
    assert {entry["prompt"] for entry in daily.load(tmp_path / "reviews.json", [])} == {
        "board-v1"
    }
    out, published = tmp_path / "site/council", {}
    council.build(tmp_path, out, NOW.date(), settings, published=published)
    for name, (_, _, mid, _, _) in FILINGS.items():
        page = (out / published[str(mid)]).read_text()
        assert SAMPLES[name][1] in page
        assert "Homeschool Requests" not in page and "ZBR-26" not in page
    # Only the zoning filing is in the saved December 14 weekly edition.
    build_site(output=out.parent, councils=True, published=published)
    weekly = BeautifulSoup(
        (out.parent / "archive/2026-12-14/index.html").read_text(), "html.parser"
    )
    zoning = weekly.select_one("#meeting-1096915")
    assert (
        zoning.select_one("a.council")["href"]
        == "../../council/" + published["1096915"]
    )
    assert zoning.select_one("a.src")["href"].endswith("573389.pdf")
    settings["towns"][TOWN]["enabled"] = False
    assert run(True)["counts"]["source_only"] == 3


def test_board_revision_and_unavailable_source(replay, tmp_path):
    run, settings, pages = replay
    run()
    name = "South Kingstown Planning Board"
    doc = documents(tmp_path)[name]
    sample = draft("planning", doc, daily.record(doc, tmp_path)["items"])
    daily.save(tmp_path / "drafts" / f"{doc['sha256']}.json", sample)
    run(True)
    approve(tmp_path, doc["sha256"], None, NOW)
    detail = f"{ri.BASE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1096646"
    saved = pages.pop(detail)
    assert run()["alerts"]
    missing = documents(tmp_path)[name]
    assert missing["status"] == "source_only" and missing["url"] == doc["url"]
    out, published = tmp_path / "site", {}
    council.build(tmp_path, out, NOW.date(), settings, published=published)
    page = BeautifulSoup((out / published["1096646"]).read_text(), "html.parser")
    assert not page.select(".ai")
    assert page.select_one("a.btn.main")["href"] == doc["url"]
    pages[detail] = saved.replace(b"572829.pdf", b"999999.pdf")
    pages[doc["url"].replace("572829.pdf", "999999.pdf")] = (
        pages[doc["url"]] + b"\n% revision"
    )
    run()
    changed = documents(tmp_path)[name]
    assert changed["state"] == doc["state"] and changed["revised"]
    assert changed["status"] == "awaiting_draft" and "preview" not in changed
    settings["towns"][TOWN]["coverage"].remove("Planning Board")
    run(True)
    assert documents(tmp_path)[name]["reason"] == "Summaries disabled"


def test_wrong_entity_and_canceled_meeting_never_queue(replay, tmp_path):
    run, _, pages = replay
    index = ri.BASE + "/openmeetings"
    pages[index] = pages[index].replace(b"EntityID=3343", b"EntityID=3337")
    detail = f"{ri.BASE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1096915"
    pages[detail] = pages[detail].replace(b'value="0"', b'value="1"')
    assert not run()["alerts"]
    assert list(documents(tmp_path)) == ["South Kingstown School Committee"]


def test_zoning_identifiers_and_enforcement_are_withheld(replay, tmp_path):
    run, settings, _ = replay
    run()
    doc = documents(tmp_path)["South Kingstown Zoning Board of Review"]
    items = daily.record(doc, tmp_path)["items"]
    sample = draft("zoning", doc, items)
    sample["items"][4]["line"] = "The deck would be at 44 Lafayette Avenue."
    with pytest.raises(ValueError, match="Private board detail"):
        daily.check_draft(sample, doc, tmp_path, settings)
    sample = draft("zoning", doc, items)
    sample["items"][2] = {
        "line": "The board will consider an appeal.",
        "evidence": "Zoning Enforcement Officer",
    }
    with pytest.raises(ValueError, match="Sensitive items"):
        daily.check_draft(sample, doc, tmp_path, settings)
