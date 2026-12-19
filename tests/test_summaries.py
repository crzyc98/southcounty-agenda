import json

import pytest

from sca.summaries import build, validate

DRAFT = {
    "bullets": [
        "The board will review its budget.",
        "A public hearing covers parking.",
    ],
    "flags": ["hearing", "budget"],
    "evidence": ["budget review", "parking hearing"],
}


def meeting(mid, text="budget review and parking hearing"):
    return {
        "town": "Westerly",
        "body": "Westerly Town Council",
        "date": "2026-12-14",
        "time": "18:00",
        "source": f"https://example.org/?MeetingID={mid}",
        "agenda_url": None,
        "agenda_text": text,
    }


def test_rerun_and_changed_source(tmp_path):
    path = tmp_path / "meetings.json"
    path.write_text(json.dumps([meeting(1), meeting(2), meeting(3, None)]))
    output = tmp_path / "summaries.json"
    assert build(tmp_path, lambda _: DRAFT) == (1, 1)
    data = json.loads(output.read_text())
    assert data["meetings"]["2"]["duplicate_of"] == "1"
    assert data["meetings"]["3"]["status"] == "unavailable"
    assert data["worth_watching"] == ["1"]
    assert data["meetings"]["1"]["score"] == 7
    assert len(data["towns"]) == 9
    data["meetings"]["1"]["bullets"][0] = "Edited budget preview."
    data["towns"]["Westerly"] = "An edited intro."
    output.write_text(json.dumps(data))
    build(tmp_path, lambda _: pytest.fail("Unexpected generation"))
    assert json.loads(output.read_text()) == data
    path.write_text(json.dumps([meeting(1, "Revised agenda")]))
    assert build(tmp_path) == (0, 1)
    changed = json.loads(output.read_text())
    assert not changed["worth_watching"]
    assert changed["meetings"]["1"]["bullets"][0] == "Edited budget preview."
    assert changed["meetings"]["1"]["status"] == "review"


@pytest.mark.parametrize(
    "change",
    [
        {"bullets": ["only one"]},
        {"flags": ["fiction"]},
        {"evidence": ["invented", "parking hearing"]},
        {"flags": ["budget", "budget"]},
    ],
)
def test_invalid_content(change):
    with pytest.raises(ValueError):
        validate(DRAFT | change, meeting(1)["agenda_text"])


def test_missing_summary_keeps_notice(tmp_path):
    (tmp_path / "meetings.json").write_text(json.dumps([meeting(1)]))
    assert build(tmp_path) == (0, 1)
    result = json.loads((tmp_path / "summaries.json").read_text())
    assert result["meetings"]["1"]["status"] == "review"
    assert result["worth_watching"] == []


@pytest.mark.parametrize(
    "bullet",
    [
        "Review the budget.",
        "The meeting can be watched on YouTube.",
        "A hearing is set for 1/11/27.",
        "The board will review its budget",
    ],
)
def test_bullets_read_as_plain_sentences(bullet):
    with pytest.raises(ValueError):
        validate(
            {**DRAFT, "bullets": [bullet, DRAFT["bullets"][1]]},
            "budget review and parking hearing",
        )
    one = {
        "bullets": DRAFT["bullets"][:1],
        "evidence": DRAFT["evidence"][:1],
        "flags": [],
    }
    assert (
        validate(one, "budget review and parking hearing")["bullets"] == one["bullets"]
    )


def test_replace_draft_with_three_arrays_only(tmp_path):
    (tmp_path / "meetings.json").write_text(json.dumps([meeting(1)]))
    assert build(tmp_path) == (0, 1)
    path = tmp_path / "summaries.json"
    data = json.loads(path.read_text())
    data["meetings"]["1"] = DRAFT
    path.write_text(json.dumps(data))
    assert build(tmp_path) == (1, 0)
    rebuilt = json.loads(path.read_text())
    assert rebuilt["meetings"]["1"]["status"] == "ready"
    assert rebuilt["towns"]["Westerly"] == DRAFT["bullets"][0]
