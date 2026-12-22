import json
from datetime import datetime
from pathlib import Path

import pytest

from sca import panel, runner


def _ballot(token: str, scores=None, violations=None, notes=None):
    return {
        "token": token,
        "scores": [2, 2, 2, 2, 1] if scores is None else scores,
        "violations": [] if violations is None else violations,
        "notes": [] if notes is None else notes,
    }


def test_inspect_queues_idle_and_exit_code(tmp_path, capsys):
    pilot = tmp_path / "pilot"
    data = tmp_path / "data"
    pilot.mkdir()
    data.mkdir()
    (pilot / "queue.json").write_text("[]\n")
    (pilot / "recap-queue.json").write_text("[]\n")
    (pilot / "state.json").write_text('{"documents": {}}\n')

    code = runner.main(
        [
            "status",
            "--root",
            str(pilot),
            "--data",
            str(data),
            "--json",
            "--exit-code",
        ]
    )
    assert code == 2
    out = json.loads(capsys.readouterr().out)
    assert out["has_work"] is False
    assert out["counts"] == {
        "council_drafts": 0,
        "council_reviews": 0,
        "recaps": 0,
        "midweek": 0,
    }


def test_inspect_queues_detects_all_four_work_types(tmp_path):
    pilot = tmp_path / "pilot"
    week = tmp_path / "data" / "2026-12-21"
    pilot.mkdir()
    week.mkdir(parents=True)

    (pilot / "queue.json").write_text(
        json.dumps(
            [
                {
                    "sha256": "a" * 64,
                    "town": "Narragansett",
                    "body": "Narragansett Town Council",
                    "date": "2026-12-21",
                    "input": "pilot/text/aaa.json",
                    "output": "pilot/drafts/aaa.json",
                    "rejections": [{"reason": "test"}],
                }
            ]
        )
    )
    doc = {
        "town": "Narragansett",
        "body": "Narragansett Town Council",
        "date": "2026-12-21",
        "url": "https://example.org/agenda.pdf",
        "sha256": "b" * 64,
        "drafter": "claude-sonnet-5-6",
        "preview": {"source_version": "b" * 64, "overview": ["One."]},
        "state": {
            "source": "https://opengov.sos.ri.gov/?MeetingID=1097461",
            "time": "19:00",
        },
        "status": "awaiting_manual_review",
    }
    (pilot / "state.json").write_text(json.dumps({"documents": {"k": doc}}))
    (pilot / "recap-queue.json").write_text(
        json.dumps(
            [
                {
                    "filing": "570000",
                    "kind": "overview",
                    "town": "North Kingstown",
                    "body": "North Kingstown Town Council",
                    "date": "2026-12-14",
                    "input": "pilot/overviews.json",
                    "output": "pilot/recap-drafts/570000.json",
                }
            ]
        )
    )

    row = {
        "town": "Hopkinton",
        "body": "Hopkinton Town Council",
        "date": "2026-12-21",
        "time": "18:30",
        "source": "https://opengov.sos.ri.gov/?MeetingID=1097448",
        "agenda_text": "Agenda text here",
        "cancelled": False,
    }
    from sca.summaries import fingerprint

    (week / "meetings.json").write_text(json.dumps([row]))
    (week / "summaries.json").write_text(
        json.dumps({"midweek": {"1097448": fingerprint(row)}, "meetings": {}})
    )

    now = datetime(2026, 12, 21, 8, 0, tzinfo=runner.EASTERN)
    report = runner.inspect_queues(root=pilot, data_root=tmp_path / "data", now=now)
    assert report["has_work"] is True
    assert report["counts"] == {
        "council_drafts": 1,
        "council_reviews": 1,
        "recaps": 1,
        "midweek": 1,
    }
    assert report["queues"]["council_drafts"][0]["attempt"] == 2
    review_item = report["queues"]["council_reviews"][0]
    assert review_item["drafter_independent"] is True
    assert review_item["token"] == panel.token(panel.subject(doc))
    assert report["queues"]["recaps"][0]["kind"] == "overview"
    assert report["queues"]["midweek"][0]["id"] == "1097448"


def test_combine_ballots_validates_models_tokens_and_writes_file(tmp_path):
    tok = "deadbeef" * 8
    files = []
    for model in panel.MODELS:
        path = tmp_path / f"{model}.json"
        path.write_text(json.dumps({model: _ballot(tok)}))
        files.append(path)

    out = tmp_path / "combined.json"
    code = runner.main(
        ["combine-ballots", "--token", tok, "--out", str(out), *(str(p) for p in files)]
    )
    assert code == 0
    merged = json.loads(out.read_text())
    assert set(merged) == set(panel.MODELS)
    assert all(v["token"] == tok for v in merged.values())


@pytest.mark.parametrize(
    ("ballots", "expected_token", "match"),
    [
        ([{"gpt-6.3-astra": _ballot("t")}], "t", "Missing ballots"),
        (
            [{"unknown-model": _ballot("t")}],
            "t",
            "Unknown panel judge",
        ),
        (
            [
                {"gpt-6.3-astra": _ballot("t")},
                {"gpt-6.3-astra": _ballot("t")},
            ],
            "t",
            "Duplicate ballot",
        ),
        (
            [
                {"gpt-6.3-astra": _ballot("t1")},
                {"gemini-4-neon": _ballot("t2")},
                {"claude-fable-5-2": _ballot("t1")},
            ],
            None,
            "different preview tokens",
        ),
        (
            [
                {"gpt-6.3-astra": _ballot("wrong")},
                {"gemini-4-neon": _ballot("wrong")},
                {"claude-fable-5-2": _ballot("wrong")},
            ],
            "expected",
            "Token mismatch",
        ),
        (
            [
                {"gpt-6.3-astra": _ballot("t", scores=[2, 2, 2, 2, 3])},
                {"gemini-4-neon": _ballot("t")},
                {"claude-fable-5-2": _ballot("t")},
            ],
            "t",
            "five integer scores",
        ),
    ],
)
def test_combine_ballots_rejects_invalid_inputs(ballots, expected_token, match):
    with pytest.raises(ValueError, match=match):
        runner.combine_ballots(ballots, expected_token=expected_token)


def test_validate_drafter_enforces_judge_independence(capsys):
    assert runner.validate_drafter("claude-sonnet-5-6") == "claude-sonnet-5-6"
    for judge in panel.MODELS:
        with pytest.raises(ValueError, match="panel judges"):
            runner.validate_drafter(judge)
        with pytest.raises(ValueError, match="panel judges"):
            runner.validate_drafter(f"{judge} (automated)")
    with pytest.raises(ValueError, match="reviewer"):
        runner.validate_drafter("gemini-4-neon", for_recap=True)

    assert runner.main(["panel-plan"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["council_drafter"] not in plan["council_panel"]
    assert plan["recap_drafter"] != plan["recap_reviewer"]


def test_status_reads_live_repo_cleanly():
    report = runner.inspect_queues(root=Path("pilot"), data_root=Path("data"))
    assert isinstance(report["has_work"], bool)
    assert set(report["counts"]) == {
        "council_drafts",
        "council_reviews",
        "recaps",
        "midweek",
    }
