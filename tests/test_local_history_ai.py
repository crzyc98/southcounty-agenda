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
