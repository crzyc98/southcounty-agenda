import json
from hashlib import sha256

import pytest

from sca.coverage_audit import audit, measure


def test_shared_district_and_unknown_year(tmp_path):
    state = tmp_path / "state-history"
    state.mkdir()
    row = {
        "filing": "1",
        "entity": 455,
        "town": "Chariho",
        "towns": ["Richmond", "Charlestown", "Hopkinton"],
        "body": "Chariho Regional School Committee",
        "date": "2022-03-01",
        "time": "19:00",
    }
    for name, value in {
        "records": {},
        "plan": [],
        "board-plan": [row, row],
        "dashboard-plan": [row] * 100,
    }.items():
        (state / f"{name}.json").write_text(json.dumps(value))
    result = audit(tmp_path, [2022, 2023])
    assert result["unique_filings"] == 1
    first, gap = result["coverage"]
    assert len(first["towns"]) == 3 and first["dashboard_at_limit"]
    assert first["observed"]["unprocessed"] == 1
    assert gap["observed"] is None and gap["expected_sessions"] is None
    (state / "board-plan.json").write_text(json.dumps([row, {**row, "time": "20:00"}]))
    with pytest.raises(ValueError, match="Conflicting"):
        audit(tmp_path)


def test_slots_revisions_and_unavailable_files(tmp_path):
    (tmp_path / "objects").mkdir()
    (tmp_path / "versions").mkdir()
    key = sha256(b"minutes").hexdigest()
    (tmp_path / "objects" / key).write_bytes(b"minutes")
    (tmp_path / "versions/1.json").write_text(
        json.dumps([{"record": {"agenda": {"sha256": "a" * 64}}}])
    )
    rows = [
        {"filing": str(n), "date": "2022-01-01", "time": "10:00"} for n in range(1, 6)
    ]
    regular = {"annual_calendar": False, "cancelled": False}
    records = {
        "1": {
            **regular,
            "agenda": {"sha256": "b" * 64},
            "minutes": {"sha256": key, "draft": False},
        },
        "2": {**regular, "minutes": {"sha256": key, "draft": True}},
        "3": {**regular, "cancelled": True},
        "4": {"annual_calendar": True},
        "5": {},
    }
    counts = measure(tmp_path, rows, records)
    assert counts["observed_session_slots"] == 1
    assert counts["draft_minutes"] == counts["final_minutes"] == 1
    assert counts["annual_calendars"] == counts["cancellations"] == 1
    assert counts["inaccessible"] == counts["revisions"] == counts["unknown_type"] == 1


def test_town_date_comparison_keeps_source_disagreements(tmp_path):
    from sca.coverage_audit import reconcile

    folder = tmp_path / "history"
    folder.mkdir()
    manifest = {
        "start": "2026-01-01",
        "end": "2026-02-01",
        "documents": [
            {"board": "Town Council", "kind": "agenda", "date": "2026-01-01"},
            {"board": "Town Council", "kind": "agenda", "date": "2026-01-02"},
        ],
    }
    (folder / "manifest.json").write_text(json.dumps(manifest))
    rows = [
        {"town": "North Kingstown", "date": day}
        for day in ("2026-01-02", "2026-01-03", "2026-02-02")
    ]
    result = reconcile(tmp_path, rows)[0]
    assert result["common_dates"] == 1
    assert result["town_only"] == ["2026-01-01"]
    assert result["state_only"] == ["2026-01-03"]


def test_unmatched_board_search_is_visible(tmp_path):
    state = tmp_path / "state-history"
    (state / "boards").mkdir(parents=True)
    for name in ("plan", "board-plan", "dashboard-plan"):
        (state / f"{name}.json").write_text("[]")
    (state / "records.json").write_text("{}")
    gap = {"body": "Missing Planning Board", "year": 2024}
    (state / "boards" / "missing.gap").write_text(json.dumps(gap))
    assert audit(tmp_path)["board_search_gaps"] == [gap]
