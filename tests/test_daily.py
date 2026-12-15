import json
from datetime import datetime, timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo

import pytest
from panel_helpers import approve, ballots
from test_editorial import DRAFT, ITEMS, SETTINGS, TEXT

from sca import daily, panel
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
    result = approve(world["root"], version[:12], None, NOW)
    assert result["qualified"] == 0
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
    assert approve(world["root"], version[:12], 4, NOW)["qualified"] == 1
    status = world["run"](offline=True)
    assert world["doc"]()["status"] == "reviewed"
    assert status["metrics"]["mean_review_minutes"] == 4
    assert status["gate"] == {
        "qualified": 1,
        "threshold": 8,
        "floor": 7,
        "passed": True,
    }
    root = world["root"]
    assert council_gate_passed(root)
    clean = daily.load(root / "reviews.json", [])[0]
    assert daily.gate([clean, clean])["qualified"] == 1
    for change in (
        {"backfill": True},
        {"drafter": None},
        {"panel": {}},
        {"meeting_id": None},
        {"totals": {}},
        {"url": "moved"},
    ):
        assert not daily.gate([{**clean, **change}])["passed"]
    failed = {**clean, "violations": ["wrong stage"]}
    assert daily.gate([failed, clean])["passed"]
    assert daily.gate([clean, failed])["passed"]
    daily.save(root / "reviews.json", [failed])
    assert not council_gate_passed(root)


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
    approve(root, version, None, NOW)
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
    assert correct()["qualified"] == 0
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
    approve(root, version, None, now)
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


def test_historical_reviews_cannot_launch():
    counts = {}
    history = daily.load(daily.ROOT / "reviews.json", [])
    legacy = [entry for entry in history if "panel" not in entry]
    assert not daily.gate(legacy, audit=counts)["passed"]
    assert counts["unscored_or_invalid"] and counts["failed"]


@pytest.mark.parametrize(
    "scores,veto,passed",
    [
        ((9, 8, 9), 0, True),
        ((8, 7, 8), 0, True),
        ((9, 9, 6), 0, False),
        ((10, 7, 7), 0, False),
        ((10, 10, 10), 1, True),
        ((10, 10, 10), 2, False),
        ((10, 9, 6), 1, False),
    ],
)
def test_panel_decision_and_retry(world, scores, veto, passed):
    root = world["root"]
    daily.save(root / "state.json", {"documents": {}, "towns": {}})
    world["run"]()
    version = write_draft(world)
    world["run"](offline=True)
    votes = ballots(world["doc"](), scores)
    first = next(iter(votes.values()))
    first["notes"] = ["Explain the zoning term"]
    for vote in list(votes.values())[:veto]:
        vote["violations"] = ["rule 1: wrong figure"]
    result = daily.review(root, version, None, [], NOW, ballots=votes)
    assert result["passed"] == passed
    world["run"](offline=True)
    entry = daily.load(root / "reviews.json", [])[0]
    assert list(entry["totals"].values()) == list(scores)
    assert panel.matches(world["doc"](), [entry]) == passed
    if not passed:
        reason = daily.load(root / "queue.json", [])[0]["rejections"][0]
        assert ("wrong figure" if veto else "Explain the zoning term") in reason
        write_draft(world, tags=[])
        world["run"](offline=True)
        with pytest.raises(ValueError, match="match"):
            daily.review(root, version, None, [], NOW, ballots=votes)
        assert approve(root, version, None, NOW)["passed"]


def test_incomplete_invalid_and_self_reviews_stay_pending(world):
    world["run"]()
    version = write_draft(world)
    world["run"](offline=True)
    doc = world["doc"]()
    votes = ballots(doc)
    model = panel.MODELS[0]
    for invalid in [
        None,
        {},
        {**votes, "other": votes[model]},
        {**votes, model: {**votes[model], "scores": [True, 2, 2, 2, 2]}},
        {**votes, model: {**votes[model], "scores": [3, 2, 2, 2, 2]}},
    ]:
        with pytest.raises(ValueError):
            daily.review(world["root"], version, None, [], NOW, ballots=invalid)
    votes[model]["scores"] = [0, 2, 2, 2, 2]
    assert not panel.evaluate(panel.subject(doc), votes)[1]
    votes[panel.MODELS[1]]["scores"] = [2, 0, 2, 2, 2]
    assert panel.evaluate(panel.subject(doc), votes)[1]
    doc["drafter"] = model.upper() + " (automated)"
    with pytest.raises(ValueError, match="different"):
        panel.evaluate(panel.subject(doc), ballots(doc))
    assert world["doc"]()["status"] == "awaiting_manual_review"
    assert not (world["root"] / "reviews.json").exists()
