import json
from functools import partial

import httpx
import pytest

from sca.summaries import build, claude, validate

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


def test_mock_claude_continues_after_failure(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-only")
    monkeypatch.setenv("ANTHROPIC_MODEL", "test-model")
    (tmp_path / "meetings.json").write_text(
        json.dumps([meeting(1, "different"), meeting(2)])
    )

    def respond(request):
        payload = json.loads(request.content)
        if payload["messages"][0]["content"] == "different":
            return httpx.Response(503)
        return httpx.Response(
            200,
            json={"stop_reason": "end_turn", "content": [{"text": json.dumps(DRAFT)}]},
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert build(tmp_path, partial(claude, client)) == (1, 1)
    result = (tmp_path / "summaries.json").read_text()
    assert "test-only" not in result
    assert json.loads(result)["worth_watching"] == ["2"]
