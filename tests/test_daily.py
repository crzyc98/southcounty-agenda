import json
from datetime import datetime, timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo

import pytest
from test_editorial import DRAFT, ITEMS, SETTINGS, TEXT

from sca import daily
from sca.build import council
from sca.weekly import council_gate_passed

URL = "https://clerkshq.com/Content/Westerly-ri/council/2026/dec14_26dk.htm"
NOW = datetime(2026, 12, 12, 7, 13, tzinfo=ZoneInfo("America/New_York"))
TOWNS = {town: {"platform": "ClerkBase"} for town in SETTINGS["towns"]}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """One Westerly agenda at a fake town index, with a matching state filing."""
    world = {"bytes": b"agenda v1", "extracted": 0, "broken": set(), "rows": None}

    def discover(town, config, get, start, end, board=daily.BOARD):
        if town in world["broken"]:
            raise ValueError("index moved")
        if town != "Westerly" or board != daily.BOARD:
            return []
        if world["rows"] is not None:
            return world["rows"]
        return [{"date": "2026-12-14", "time": "18:00", "url": URL}]

    def extract(data, row):
        world["extracted"] += 1
        assert row == {"date": "2026-12-14", "time": "18:00"}
        return {"text": TEXT, "items": ITEMS, "method": "clerk_html"}

    monkeypatch.setattr(daily, "discover", discover)
    monkeypatch.setattr(daily, "extract", extract)
    monkeypatch.setattr(
        daily,
        "state_filings",
        lambda *_: {
            ("Westerly", "westerly town council", "2026-12-14"): [
                ("18:00", "https://state/?MeetingID=1097106")
            ]
        },
    )
    world["run"] = lambda now=NOW, settings=SETTINGS, offline=False: daily.run(
        settings, TOWNS, lambda url: world["bytes"], now, tmp_path, offline
    )
    world["doc"] = lambda: json.loads((tmp_path / "state.json").read_text())[
        "documents"
    ][URL]
    world["root"] = tmp_path
    return world


def write_draft(world, **changes):
    version = sha256(world["bytes"]).hexdigest()
    path = world["root"] / "drafts" / f"{version}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        json.dumps({**DRAFT, "drafter": "model-a", "sha256": version, **changes})
    )
    return version


def test_new_document_is_queued_then_screened_and_reused(world):
    status = world["run"]()
    assert status["towns"]["Westerly"] == {
        "ok": True,
        "documents": 1,
        "new": 1,
        "revised": 0,
        "last_new": "2026-12-12",
    }
    assert status["alerts"] == [] and status["counts"]["awaiting_draft"] == 1
    (entry,) = json.loads((world["root"] / "queue.json").read_text())
    assert entry["sha256"] == sha256(b"agenda v1").hexdigest()
    assert "Michael T. Niemeyer" in entry["names"] and "taxes" in entry["tags"]

    version = write_draft(world)
    world["run"](offline=True)
    doc = world["doc"]()
    assert doc["status"] == "awaiting_manual_review"
    assert doc["preview"]["source_version"] == version
    assert doc["state"] == {
        "source": "https://state/?MeetingID=1097106",
        "time": "18:00",
    }
    assert json.loads((world["root"] / "queue.json").read_text()) == []
    assert version[:12] in (world["root"] / "REVIEW.md").read_text()

    status = world["run"](NOW + timedelta(hours=5))
    assert world["extracted"] == 1  # unchanged hash: nothing extracted again
    assert status["towns"]["Westerly"]["new"] == 0
    assert world["doc"]()["preview"] == doc["preview"]


def test_revised_document_drops_the_old_preview(world):
    world["run"]()
    write_draft(world)
    world["run"](offline=True)
    world["bytes"] = b"agenda v2"
    status = world["run"](NOW + timedelta(hours=5))
    doc = world["doc"]()
    assert status["towns"]["Westerly"]["revised"] == 1
    assert doc["revised"] and len(doc["versions"]) == 2
    assert "preview" not in doc and doc["status"] == "awaiting_draft"


def test_rejected_drafts_retry_then_fall_back_to_source_only(world):
    world["run"]()
    for attempt in range(daily.ATTEMPTS):
        write_draft(world, tags=["taxes"], overview=[f"Approved {attempt}."] * 2)
        world["run"](offline=True)
        world["run"](offline=True)  # the same bad draft is not counted twice
        doc = world["doc"]()
        assert "preview" not in doc and len(doc["rejected"]) == attempt + 1
    assert doc["status"] == "source_only" and "rejected 3 times" in doc["reason"]
    (queue,) = [json.loads((world["root"] / "queue.json").read_text())]
    assert queue == []


def test_switches_and_source_problems_publish_nothing(world, monkeypatch):
    world["run"]()
    write_draft(world)
    off = {**SETTINGS, "content": {"preview": False}}
    world["run"](settings=off, offline=True)
    assert world["doc"]()["reason"] == "Summaries disabled"
    assert "preview" not in world["doc"]()

    monkeypatch.setattr(daily, "state_filings", lambda *_: {})
    status = world["run"](NOW + timedelta(hours=5))
    assert world["doc"]()["status"] == "source_only"
    assert status["warnings"] == [
        "Westerly Town Council 2026-12-14: No single matching state filing"
    ]


def test_failed_source_and_silence_raise_alerts(world):
    world["run"]()
    world["broken"] = {"Charlestown"}
    world["rows"] = []
    status = world["run"](NOW + timedelta(days=daily.SILENT))
    assert not status["towns"]["Charlestown"]["ok"]
    assert status["alerts"] == [
        "Charlestown discovery failed: index moved",
        "North Kingstown: no new council documents for 14 days",
        "Westerly: no new council documents for 14 days",
        "Narragansett: no new council documents for 14 days",
        "South Kingstown: no new council documents for 14 days",
    ]


def test_revised_agenda_at_a_new_address_stays_one_document(world):
    row = {"date": "2026-12-14", "time": "18:00", "key": "https://state/meeting"}
    world["rows"] = [{**row, "url": "https://state/file-1.pdf"}]
    world["run"]()
    world["rows"] = [{**row, "url": "https://state/file-2.pdf"}]
    world["bytes"] = b"agenda v2"
    status = world["run"](NOW + timedelta(hours=5))
    documents = json.loads((world["root"] / "state.json").read_text())["documents"]
    (doc,) = documents.values()
    assert status["towns"]["Westerly"]["revised"] == 1
    assert doc["url"] == "https://state/file-2.pdf" and doc["revised"]
    assert "key" not in doc


def test_backfill_never_earns_credit(world):
    world["run"]()
    version = write_draft(world)
    world["run"](offline=True)
    result = daily.review(
        world["root"], version[:12], None, [], NOW, "model-b (automated)"
    )
    assert result["streak"] == 0
    assert "drafter" not in world["doc"]()["preview"]


def test_independent_review_and_gate(world):
    daily.save(world["root"] / "state.json", {"documents": {}, "towns": {}})
    world["run"]()
    version = write_draft(world)
    world["run"](offline=True)
    with pytest.raises(ValueError):
        daily.review(world["root"], "nomatch", 4, [], NOW)
    for reviewer in ("owner", "MODEL-A (automated)"):
        with pytest.raises(ValueError, match="different automated model"):
            daily.review(world["root"], version[:12], 4, [], NOW, reviewer)
    assert (
        daily.review(world["root"], version[:12], 4, [], NOW, "model-b (automated)")[
            "streak"
        ]
        == 1
    )
    status = world["run"](offline=True)
    assert world["doc"]()["status"] == "reviewed"
    assert status["metrics"]["mean_review_minutes"] == 4
    assert status["gate"] == {"streak": 1, "needed": 20, "passed": False}

    entry = json.loads((world["root"] / "reviews.json").read_text())[0]
    clean = {**entry, "violations": []}
    other = [
        {**clean, "url": f"u{n}", "sha256": f"s{n}", "meeting_id": str(n)}
        for n in range(19)
    ]
    # Repeats of one agenda earn nothing. A violation resets the streak.
    assert daily.gate([clean, clean, {**clean, "url": "moved"}])["streak"] == 1
    moved = {**clean, "url": "moved", "sha256": "changed"}
    assert daily.gate([clean, moved])["streak"] == 1
    for change in (
        {"backfill": True},
        {"drafter": None},
        {"reviewer": "model-a (automated)"},
        {"meeting_id": None},
    ):
        assert daily.gate([{**clean, **change}])["streak"] == 0
    assert not daily.gate(other)["passed"]
    assert daily.gate([clean, *other])["passed"]
    root = world["root"]
    daily.save(root / "status.json", {"gate": daily.gate([clean, *other])})
    assert not council_gate_passed(root)
    daily.save(root / "reviews.json", [clean, *other])
    assert council_gate_passed(root)
    failed = {**clean, "url": "bad", "sha256": "bad", "violations": ["rule 2"]}
    assert daily.gate([clean, *other, failed, clean])["streak"] == 0
    daily.save(root / "reviews.json", [clean, *other, failed])
    assert not council_gate_passed(root)
    assert not council_gate_passed(root, historical=True)  # stale status
    daily.save(root / "status.json", {"gate": daily.gate([clean, *other, failed])})
    assert not council_gate_passed(root)
    assert council_gate_passed(root, historical=True)


def test_failed_review_withholds_the_preview_and_requeues(world):
    world["run"]()
    version = write_draft(world)
    world["run"](offline=True)
    daily.review(world["root"], version[:12], 6, ["rule 5: names a resident"], NOW)
    world["run"](offline=True)
    doc = world["doc"]()
    assert "preview" not in doc and doc["status"] == "awaiting_draft"
    (entry,) = json.loads((world["root"] / "queue.json").read_text())
    assert entry["rejections"] == ["Review: rule 5: names a resident"]
    saved = json.loads((world["root"] / "reviews.json").read_text())[0]
    assert saved["preview"]["source_version"] == version  # evidence is kept


@pytest.mark.parametrize("hours", [48, 49])
def test_reader_report_withdraws_a_published_preview(world, hours):
    root = world["root"]
    world["run"]()
    version = write_draft(world)
    world["run"](offline=True)
    daily.review(root, version, None, [], NOW, "model-b (automated)")
    report = {"createdAt": NOW.isoformat(), "body": "Private reader text"}
    reported = datetime.fromisoformat(report["createdAt"])
    now = NOW + timedelta(hours=hours)

    def correct(reviewer="model-b (reader report)", category="figure", violations=None):
        return daily.review(
            root,
            version,
            None,
            ["rule 1: wrong figure"] if violations is None else violations,
            now,
            reviewer,
            category,
            reported,
        )

    for invalid in ("model-a (reader report)", "owner", "model-b (automated)"):
        with pytest.raises(ValueError, match="independent"):
            correct(reviewer=invalid)
    with pytest.raises(ValueError):
        correct(category=report["body"])
    with pytest.raises(ValueError):
        correct(violations=[])
    assert world["doc"]()["status"] == "reviewed"
    assert len(daily.load(root / "reviews.json", [])) == 1
    assert correct()["streak"] == 0
    world["run"](now, offline=True)
    assert "preview" not in world["doc"]()
    assert daily.load(root / "queue.json", [])[0]["sha256"] == version
    (note,) = daily.load(root / "corrections.json", [])
    assert note["date"] == "2026-12-14"
    assert note["meeting_id"] == "1097106"
    assert note["within_48_hours"] is (hours <= 48)
    assert note["withdrawn_at"] == now.isoformat()
    assert note["reported_at"] == report["createdAt"]

    def render(*, previews=True):
        out = root / "site"
        council.build(root, out, now.date(), digest=True, previews=previews)
        for path in out.rglob("*"):
            if path.is_file():
                text = path.read_text()
                assert report["body"] not in text and "rule 1: wrong figure" not in text
        page = (out / "westerly/2026-12-14-1800/index.html").read_text()
        assert "2026-12-14: The preview misstated a figure." in page
        return page

    assert "No preview yet" in render()
    write_draft(world, tags=[])
    world["run"](now, offline=True)
    assert "No preview yet" in render()
    daily.review(root, version, None, [], now, "model-b (automated)")
    assert "AI preview" in render()
    assert "No preview yet" in render(previews=False)
    # The dated note follows the state filing when the town moves its PDF.
    world["rows"] = [
        {
            "key": URL,
            "date": "2026-12-14",
            "time": "18:00",
            "url": "https://example.org/revision.pdf",
        }
    ]
    world["bytes"] = b"revision"
    world["run"](now)
    assert "revision.pdf" in render()


def test_audit_detects_disagreement_without_rewriting_status(tmp_path, monkeypatch):
    monkeypatch.setattr(daily, "ROOT", tmp_path)
    monkeypatch.setattr("sys.argv", ["sca.daily", "audit"])
    status = tmp_path / "status.json"
    daily.save(status, {"gate": daily.gate([])})
    daily.main()
    daily.save(status, {"gate": {"streak": 20, "needed": 20, "passed": True}})
    before = status.read_bytes()
    with pytest.raises(SystemExit, match="disagrees"):
        daily.main()
    assert status.read_bytes() == before


def test_gate_audit_explains_zero_without_crediting_retries():
    entry = {
        "body": "Example Town Council",
        "url": "a",
        "sha256": "a",
        "violations": [],
    }
    live = dict(
        entry,
        url="b",
        sha256="b",
        meeting_id="2",
        backfill=False,
        drafter="one",
        reviewer="two (automated)",
    )
    counts = {}
    history = [entry, dict(live, violations=["rule 1"]), live]
    assert daily.gate(history, audit=counts)["streak"] == 0
    assert counts == {"missing_provenance": 1, "violation_reset": 1, "repeat": 1}
    fresh = dict(live, url="c", sha256="c", meeting_id="3")
    assert daily.gate([*history, fresh])["streak"] == 1
