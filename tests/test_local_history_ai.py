from runpy import run_path

checks = run_path("scripts/local_history_ai.py")["checks"]


def test_preserve_numbers_and_proposals():
    row = {"kind": "agenda", "text": "Proposed to spend $1,500."}
    assert not checks(row, "The agenda proposed spending $1,500.")
    assert checks(row, "The council approved spending $500.") == ["numbers", "proposal"]


def test_hold_changed_action_and_draft_minutes():
    row = {"kind": "minutes", "text": "Approved the lease.", "draft_minutes": True}
    assert checks(row, "The council rejected the lease.") == ["action", "draft minutes"]
    assert checks(row, "The council approved the lease.") == ["draft minutes"]


def test_omitted_policy_waiver():
    row = {"kind": "agenda", "text": "Proposed to waive policy and authorize repairs."}
    assert checks(row, "The agenda proposed to authorize repairs.") == ["condition"]


def test_resume_and_invalidate(tmp_path):
    batch = run_path("scripts/local_history_ai.py")["cached_batch"]
    row = {
        "kind": "minutes",
        "text": "Approved repairs without borrowing.",
        "source": "A",
    }
    calls = []

    def rewrite(r):
        calls.append(r)
        return dict(r, summary="Approved repairs.")

    rows = [row, dict(row, source="B")]
    first = list(batch(rows, tmp_path, 1, rewrite))
    assert len(first) == 1 and first[0]["review_text"] == row["text"]
    assert len(list(batch(rows, tmp_path, 1, rewrite))) == 2
    assert list(batch([row], tmp_path, 1, rewrite)) == first
    assert calls == rows
