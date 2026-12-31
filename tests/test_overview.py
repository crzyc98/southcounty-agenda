"""Early recaps from the town's own overview, until minutes are posted."""

from contextlib import nullcontext
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

from sca import overview, recaps
from sca.build.council import build
from sca.daily import EASTERN, load, save
from sca.minutes import collect

TOWN = "North Kingstown"
BODY = f"{TOWN} Town Council"
FILING = "1096248"
DAY = date(2026, 11, 23)
NOW = datetime(2026, 11, 25, 9, tzinfo=EASTERN)
DOC = {
    "town": TOWN,
    "body": BODY,
    "date": "2026-11-23",
    "time": "19:00",
    "url": "https://www.northkingstownri.gov/AgendaCenter/ViewFile/Agenda/_11232026-1",
    "state": {
        "source": f"https://opengov.sos.ri.gov/x?MeetingID={FILING}",
        "time": "19:00",
    },
}
PASSAGES = [
    "The Finance Director gave a budget report. The town forecasts a balanced budget.",
    "The Town Council unanimously approved Phase 1 improvements at Wilson Park.",
    "The Town Council approved the First Read of an ordinance on stop signs.",
]
URL = "https://www.northkingstownri.gov/DocumentCenter/View/14904"
PAGE = b"""<a href="/DocumentCenter/View/1">November 2</a>
<a href="/DocumentCenter/View/12">November 23</a>
<a href="/DocumentCenter/View/14904">November 23</a>"""
DRAFT = {
    "drafter": "writer",
    "items": [
        {
            "passage": 1,
            "action": "approval",
            "summary": "Wilson Park: phase 1 improvements were approved.",
        },
        {
            "passage": 0,
            "action": "discussion",
            "summary": "Town budget: a balanced budget is forecast.",
        },
    ],
}


def fake_pdf(monkeypatch, *pages):
    """Each page is a list of (distance from the line above, text)."""

    def lines(rows):
        top, result = 0, []
        for gap, text in rows:
            top += gap
            result.append({"top": top, "text": text})
        return result

    made = [
        SimpleNamespace(extract_text_lines=lambda rows=rows, **_: lines(rows))
        for rows in pages
    ]
    monkeypatch.setattr(
        overview.pdfplumber,
        "open",
        lambda _: nullcontext(SimpleNamespace(pages=made)),
    )


def source():
    return {
        "body": BODY,
        "date": "2026-11-23",
        "time": "19:00",
        "meeting_id": FILING,
        "url": URL,
        "passages": PASSAGES,
    }


def early(draft=DRAFT, **review):
    packet = overview.packet(source(), draft)
    return {
        "source": source(),
        "draft": draft,
        "review": {
            "id": packet["id"],
            "reviewer": "judge (automated)",
            "checks": [dict(c, confirmed=True) for c in packet["claims"]],
            **review,
        },
    }


def test_paragraphs_cross_pages_and_drop_notices(monkeypatch):
    head = [(10, "MEETING OVERVIEW"), (12, "Meeting Date: Monday, November 23, 2026")]
    first = [
        *head,
        (12, "Recording: https://example.org"),
        (30, "The first report was"),
        (12, "long."),
        (25, "Next, the odor discussion"),
        (12, "continued and"),
        (30, "1 Correction: The original named another road."),
        (12, "Page 1 of 2"),
    ]
    second = [
        (40, "ended."),
        (25, "A third topic"),
        (12, "closed the night."),
        (12, "without a vote."),
        (25, "The next North Kingstown Town Council meeting is December 7."),
        (30, "11/23/26 Town Council Meeting Overview • Page 2 of 2"),
    ]
    fake_pdf(monkeypatch, first, second)
    assert overview.paragraphs(b"%PDF-", DAY) == [
        "The first report was long.",
        "Next, the odor discussion continued and ended.",
        "A third topic closed the night. without a vote.",
    ]
    with pytest.raises(ValueError, match="another meeting"):
        overview.paragraphs(b"%PDF-", date(2025, 11, 23))


def test_collect_matches_the_date_and_withdraws_changed_text(tmp_path, monkeypatch):
    text = {"now": PASSAGES}

    def read(data, day):
        if data == b"last year":
            raise ValueError("Overview is for another meeting")
        return text["now"]

    monkeypatch.setattr(overview, "paragraphs", read)
    pages = {"/457/": PAGE, "View/12": b"last year", "View/14904": b"%PDF-"}

    def get(url):
        return next(v for k, v in pages.items() if k in url)

    records = {FILING: {"status": "pending", "check": {"ok": True}}}
    docs = {"a": DOC}
    assert overview.collect(docs, records, get, NOW, tmp_path) == []
    assert load(tmp_path / "overviews.json", {})[FILING]["source"] == source()
    (row,) = overview.queue(records, tmp_path)
    assert row["kind"] == "overview" and row["filing"] == FILING

    records[FILING]["early"] = early()
    overview.collect(docs, records, get, NOW, tmp_path)
    assert overview.queue(records, tmp_path) == []

    # An outage keeps the recap. A correction by the town withdraws it.
    outage = overview.collect(docs, records, lambda url: 1 / 0, NOW, tmp_path)
    assert outage and "early" in records[FILING]
    text["now"] = [*PASSAGES[:2], "The item was corrected."]
    overview.collect(docs, records, get, NOW, tmp_path)
    assert "early" not in records[FILING]
    assert len(overview.queue(records, tmp_path)) == 1


def test_two_sessions_on_one_date_are_skipped(tmp_path):
    other = {**DOC, "state": {"source": DOC["state"]["source"] + "9"}}
    overview.collect({"a": DOC, "b": other}, {}, lambda url: 1 / 0, NOW, tmp_path)
    assert load(tmp_path / "overviews.json", None) == {}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"action": "approval", "passage": 0}, "Unsupported"),
        ({"action": "first_reading", "passage": 1}, "Unsupported"),
        ({"passage": 9}, "citation"),
        ({"summary": "Wilson Park: phase 2 was approved."}, "Number"),
        ({"summary": "The council approved park work."}, "subject"),
        ({"summary": "Wilson Park: approved unanimously."}, "Invalid"),
        ({"summary": "Fuel: $500 was approved."}, "Invalid"),
        ({"summary": "Lawsuit: litigation was approved."}, "Invalid"),
        ({"vote": "5-0"}, "only"),
    ],
)
def test_claims_refuse_unsupported_lines(change, message):
    item = {**DRAFT["items"][0], **change}
    with pytest.raises(ValueError, match=message):
        overview.claims(source(), {"drafter": "writer", "items": [item]})


def test_only_an_independent_complete_review_is_shown():
    assert overview.verified(early())
    checks = early()["review"]["checks"]
    for bad in (
        {"reviewer": "writer (automated)"},
        {"id": "other"},
        {"checks": checks[:-1]},
        {"checks": [*checks[:-1], {**checks[-1], "confirmed": False}]},
    ):
        assert not overview.verified(early(**bad))
    assert overview.public(DOC, {"early": early()}, FILING)["url"] == URL
    assert (
        overview.public({**DOC, "date": "2026-11-09"}, {"early": early()}, "1") is None
    )


def test_page_shows_the_early_recap_until_the_minutes_recap(tmp_path, monkeypatch):
    state = {}
    recaps.qualify(state, BODY)
    save(tmp_path / "state.json", {"documents": {DOC["url"]: DOC}})
    save(tmp_path / "recap-gate.json", state)
    settings = {"content": {"recap": True}, "towns": {TOWN: {"enabled": True}}}
    check = {"ok": True, **{k: source()[k] for k in ("body", "date", "meeting_id")}}

    def render(record):
        save(tmp_path / "recaps.json", {FILING: record})
        build(tmp_path, tmp_path / "out", settings=settings)
        path = tmp_path / "out/north-kingstown/2026-11-23-1900/index.html"
        return BeautifulSoup(path.read_text(), "html.parser").select_one("#recap")

    for record in ({"status": "pending", "check": check}, {"check": {"ok": False}}):
        page = render({**record, "early": early()})
        assert "Wilson Park: phase 1 improvements were approved." in page.text
        assert "not the official minutes" in page.text
        assert "Discussed" in page.text and "no vote" not in page.text
        assert page.select_one(f'a[href="{URL}"]')
        assert page.select_one(f'a[href="{recaps.MINUTES_INDEX[TOWN]}"]')
    page = render({"status": "pending", "check": check, "early": early(id="other")})
    assert "Wilson Park" not in page.text and "Minutes not yet posted" in page.text

    # A failed minutes recap must not remove the early one.
    monkeypatch.setattr(recaps, "STATE", tmp_path / "recap-gate.json")
    save(tmp_path / "recaps.json", {FILING: {"check": check, "early": early()}})
    assert recaps.stage(state, FILING, {"check": {"ok": False}}) == "index_only"
    assert "early" in load(tmp_path / "recaps.json", {})[FILING]


def test_minutes_come_first_in_the_queue(tmp_path, monkeypatch):
    save(tmp_path / "state.json", {"documents": {"a": DOC}, "towns": {}})
    save(tmp_path / "recaps.json", {FILING: {"check": {"ok": False}, "early": early()}})
    save(tmp_path / "minutes" / f"{FILING}.json", {"source": source()})
    monkeypatch.setattr(collect, "collect_body", lambda *_: [])
    monkeypatch.setattr(
        overview,
        "collect",
        lambda *_: (
            save(
                tmp_path / "overviews.json",
                {FILING: {"source": {**source(), "passages": ["New"]}}},
            )
            or []
        ),
    )
    settings = {"towns": {TOWN: {"enabled": True}}}
    waiting, _ = collect.collect(settings, None, NOW, tmp_path)
    assert [row.get("kind") for row in waiting] == [None]


def test_minutes_recap_may_cite_the_overview_for_what_a_decision_does():
    state = {}
    recaps.qualify(state, BODY)
    cases = load(recaps.FIXTURES / "north_kingstown_council.json", {})
    minutes = {
        **{k: DOC[k] for k in ("body", "date", "time")},
        "meeting_id": FILING,
        "url": "https://opengov.sos.ri.gov/minutes.pdf",
        "passages": [cases["approval"]],
        "overview": {"url": URL, "passages": PASSAGES},
    }
    item = {
        "passage": 0,
        "action": "approval",
        "summary": "Wilson Park: phase 1 improvements were approved.",
        "overview": 1,
    }
    draft = {"drafter": "writer", "items": [item]}
    packet, facts = recaps.evaluate(state, minutes, draft)
    assert {"passage": 0, "field": "overview", "value": 1} in packet["claims"]
    assert facts == []
    record = {
        "status": "posted",
        "check": {"ok": True, **{k: minutes[k] for k in ("body", "date", "time")}},
        "source": minutes,
        "draft": draft,
        "review": {
            "id": packet["id"],
            "reviewer": "judge (automated)",
            "checks": [dict(c, confirmed=True) for c in packet["claims"]],
        },
    }
    record["check"]["meeting_id"] = FILING
    shown = recaps.public_recap(DOC, record, state, meeting_id=FILING)
    assert shown["items"][0]["overview_url"] == URL

    # A citation must exist, and the link must be the town's own site.
    for bad in (9, -1, True, "1"):
        with pytest.raises(ValueError, match="Invalid overview citation"):
            recaps.claims(
                BODY,
                minutes["passages"],
                {"drafter": "writer", "items": [{**item, "overview": bad}]},
                minutes["overview"],
            )
    with pytest.raises(ValueError, match="Invalid overview citation"):
        recaps.claims(BODY, minutes["passages"], draft)
    minutes["overview"]["url"] = "https://example.org/overview.pdf"
    hidden = recaps.public_recap(DOC, record, state, meeting_id=FILING)
    assert hidden["status"] == "index_only"


def test_attach_adds_the_overview_and_queues_the_recap(tmp_path, monkeypatch):
    monkeypatch.setattr(overview, "paragraphs", lambda data, day: PASSAGES)
    path = tmp_path / "minutes" / f"{FILING}.json"
    path.parent.mkdir()
    minutes = {"body": BODY, "date": DOC["date"], "passages": ["9. An item"]}
    save(path, {"sha256": "x", "source": minutes})
    save(tmp_path / "state.json", {"documents": {"a": DOC}})

    def get(url):
        return PAGE if "/457/" in url else b"%PDF-"

    overview.attach(FILING, get, tmp_path)
    saved = load(path, {})
    assert saved["sha256"] == "x"
    assert saved["source"]["overview"]["passages"] == PASSAGES
    records = {FILING: {"status": "posted", "source": minutes}}
    assert [r["filing"] for r in collect.queue(records, tmp_path)] == [FILING]
    assert load(tmp_path / "recap-queue.json", []) == collect.queue(records, tmp_path)

    other = {**DOC, "state": {"source": "https://opengov.sos.ri.gov/x?MeetingID=2"}}
    save(tmp_path / "state.json", {"documents": {"a": DOC, "b": other}})
    with pytest.raises(ValueError, match="one session"):
        overview.attach(FILING, get, tmp_path)


def test_support_uses_only_an_overview_of_the_same_council():
    entry = {"source": source()}
    assert overview.support(BODY, entry) == {"url": URL, "passages": PASSAGES}
    assert overview.support("Narragansett Town Council", entry) is None
    assert overview.support(BODY, None) is None
