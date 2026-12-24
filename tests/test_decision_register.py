import json

import pytest

from sca.decision_register import agenda_action, evidence, reconcile


def test_replay_replaces_counts_and_preserves_lineage():
    row = {
        "meeting_id": "1",
        "source": "minutes",
        "passage": 2,
        "document_sha256": "a" * 64,
        "action": "deferral",
    }
    first = reconcile({}, [row, row])
    assert first["counts"] == {"deferral": 1}
    revised = {**row, "document_sha256": "b" * 64, "action": "approval"}
    second = reconcile(first, [revised])
    assert second["counts"] == {"approval": 1}
    assert second["changes"][-1]["invalidated"] == list(first["current"].values())
    assert reconcile(second, [revised]) == second
    removed = reconcile(second, [])
    assert not removed["counts"] and not removed["current"]
    assert len(removed["versions"]) == 2
    assert removed["changes"][-1]["invalidated"] == list(second["current"].values())
    with pytest.raises(ValueError, match="Conflicting"):
        reconcile(first, [row, revised])


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("III. Public Hearing on zoning", "scheduled_hearing"),
        (
            "C. PUBLIC HEARING/DECISION — motion to schedule a public hearing",
            "agenda_item",
        ),
        ("Comments will be deferred to the public hearing", "agenda_item"),
        ("Proposed ordinance for public hearing next month", "proposal"),
        ("Approval of budget", "agenda_item"),
    ],
)
def test_agenda_never_establishes_an_action(title, expected):
    assert agenda_action(title) == expected


def test_minutes_require_identical_final_reviewed_source(tmp_path):
    url = "https://opengov.sos.ri.gov/example"
    meeting = {
        "town": "North Kingstown",
        "body": "North Kingstown Town Council",
        "id": "123",
        "date": "2026-12-01",
        "clock": "18:00",
        "state_url": url,
    }
    source = {
        "url": url,
        "passages": ["Board discussed sidewalks", "Executive session"],
    }
    items = [{"passage": n, "action": "discussion"} for n in range(2)]
    records = {"123": {"source": source, "draft": {"items": items}}}
    saved = tmp_path / "minutes" / "123.json"
    saved.parent.mkdir()
    saved.write_text(json.dumps({"source": source, "pdf_sha256": "a" * 64}))

    def rows(**kwargs):
        return list(
            evidence(
                {**meeting, "recap": {"items": items, "minutes_url": url, **kwargs}},
                {},
                tmp_path,
                records,
            )
        )

    assert rows(status="pending") == []
    assert rows(status="verified", draft_minutes=True) == []
    (row,) = rows(status="verified", draft_minutes=False)
    assert row["passage"] == 0 and row["decision_date"] is None
    assert row["filed_at"] is None and row["retrieved_at"] is None
    assert "sidewalks" not in json.dumps(row)
    source["passages"][0] = "Replacement"
    assert rows(status="verified", draft_minutes=False) == []


def test_explicit_verified_dispositions_only():
    from sca.decision_register import application_id, verified_action

    for text, expected in (
        ("The applicant withdrew the application.", "withdrawal"),
        ("The application was denied.", "denial"),
    ):
        item = {"action": "discussion", "summary": text}
        assert verified_action(item, text) == expected
        assert verified_action(item, "Proposed motion: " + text) == "discussion"
        assert verified_action({**item, "summary": None}, text) == "discussion"
    assert application_id("Application No. PB-26-01") == "PB-26-01"
    assert application_id("PB-26-01 versus PB-26-02") is None
