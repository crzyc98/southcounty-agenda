import json

import pytest

from sca import history_check as hc
from sca import history_review as hr
from sca import recaps
from sca.build.site import HIGHLIGHT_BODIES, archive_recaps
from sca.history_text import priority
from sca.public_history import TARGET


def answers(outcome, source=(), claimed=(), vague=False, vote_wrong=False):
    """Stand in for the local model. The evidence is asked about first."""
    turns = iter([source, claimed])

    def ask(system, text, shape):
        if system == hc.FACTS:
            return {"outcome": outcome, "conditions": list(next(turns))}
        if system == hc.VOTE:
            return {"vote_wrong": vote_wrong}
        return {"wrong": [], "missing": [], "too_vague": vague}

    return ask


JOB = {
    "filing": "42",
    "date": "2025-04-07",
    "time": "19:00",
    "sha256": "a" * 64,
    "url": "https://opengov.sos.ri.gov/example",
    "page": 2,
    "vote_page": 2,
    "text": "3. Budget\nVOTED: To approve the school budget.",
    "action": "approval",
}


def reply(task, summary, **changes):
    return {"id": task["id"], "writer": hr.WRITER, "summary": summary} | changes


def lines(released):
    return [item["summary"] for items in released.values() for item in items]


def test_gate_requires_a_written_summary_and_a_matching_check(tmp_path):
    (task,), check, released = hr.process([JOB], tmp_path)
    assert not check and not released
    summary = "School budget: the budget was approved."
    for invalid in [
        reply(task, summary, writer=hr.CHECKER),
        reply(task, summary, id="other"),
        reply(task, " "),
    ]:
        with pytest.raises(ValueError):
            hr.accept([task], [invalid], tmp_path)
    hr.accept([task], [reply(task, summary)], tmp_path)
    write, (req,), released = hr.process([JOB], tmp_path)
    assert not write and not released
    hr.save(
        tmp_path / "reviews" / (req["id"] + ".json"),
        dict(hc.verdict(req, []), reviewer=f"{hr.WRITER} (automated)"),
    )
    assert not hr.process([JOB], tmp_path)[2]
    hr.save(tmp_path / "reviews" / (req["id"] + ".json"), hc.verdict(req, []))
    assert hr.process([JOB], tmp_path) == (
        [],
        [],
        {"42": [{"summary": summary, "page": 2, "action": "Approved"}]},
    )
    assert not hr.process([dict(JOB, sha256="b" * 64)], tmp_path)[2]


def test_a_refused_summary_gets_one_rewrite_then_stays_private(tmp_path):
    (task,), *_ = hr.process([JOB], tmp_path)
    # The publishing checks refuse an opening that is not the subject.
    hr.accept([task], [reply(task, "The council approved the budget.")], tmp_path)
    (task,), check, _ = hr.process([JOB], tmp_path)
    assert not check and "subject" in task["problems"][0]
    hr.accept([task], [reply(task, "Budget: it was approved.")], tmp_path)
    _, (req,), _ = hr.process([JOB], tmp_path)
    hr.save(tmp_path / "reviews" / (req["id"] + ".json"), hc.verdict(req, ["Vague"]))
    assert hr.process([JOB], tmp_path) == ([], [], {})


def test_a_number_pair_read_as_a_vote_is_named_for_the_rewrite():
    assert "30 to 40" in hr.refusal(JOB, "Permits: a rise from 30 to 40 was adopted.")


def test_an_unusable_check_refuses_only_that_summary(tmp_path):
    (task,), *_ = hr.process([JOB], tmp_path)
    summary = "School budget: the budget was approved."
    hr.accept([task], [reply(task, summary)], tmp_path)

    def broken(*_):
        raise ValueError("Incomplete reply: length")

    assert hc.check(hr.process([JOB], tmp_path)[1], broken, tmp_path) == [False]
    assert len(hr.process([JOB], tmp_path)[0]) == 1


def test_an_earlier_highlight_stays_until_its_replacement_is_checked(tmp_path):
    old = "Budget: the budget was approved."
    state = json.loads(recaps.STATE.read_text())
    req, _ = recaps.evaluate(state, *hr.packet(JOB, old, hr.OLD_WRITER))
    hr.save(tmp_path / "drafts" / (hr.old_key(JOB) + ".json"), old)
    hr.save(
        tmp_path / "reviews" / (req["id"] + ".json"),
        dict(hc.verdict(req, []), reviewer=hr.OLD_CHECKER),
    )
    write, check, released = hr.process([JOB], tmp_path)
    assert not write and not check and lines(released) == [old]

    calls = []

    def ask(system, text, shape):
        calls.append(system)
        return answers("approved", vague=True)(system, text, shape)

    total, left, report = hc.recheck([JOB], ask, 5, tmp_path)
    assert (total, left, len(report)) == (1, 0, 1)
    seen = len(calls)
    hc.recheck([JOB], ask, 5, tmp_path)
    assert len(calls) == seen
    assert not hr.process([JOB], tmp_path)[0]

    hr.save(tmp_path / "rewrite.json", [report[0]["id"]])
    (task,), _, released = hr.process([JOB], tmp_path)
    assert lines(released) == [old]
    new = "School budget: the budget was approved."
    hr.accept([task], [reply(task, new)], tmp_path)
    _, waiting, released = hr.process([JOB], tmp_path)
    assert lines(released) == [old]
    assert hc.check(waiting, answers("approved"), tmp_path) == [True]
    assert lines(hr.process([JOB], tmp_path)[2]) == [new]

    # Withdrawing the replacement never brings the earlier summary back.
    hr.save(tmp_path / "withdrawn.json", [[JOB["filing"], new]])
    assert hr.process([JOB], tmp_path) == ([], [], {})


def test_every_reviewed_council_reaches_the_site():
    assert set(HIGHLIGHT_BODIES) == set(hr.TOWNS)
    history = json.loads(TARGET.read_text())
    assert set(archive_recaps(history, {}, [])) == set(history["highlights"])


def test_archive_source_and_draft_guard():
    row = [
        "2025-04-07",
        "19:00",
        "2296",
        "42",
        "Listing",
        None,
        "/Minutes/2/2025/42.pdf",
    ]
    history = {
        "rows": [row],
        "highlights": {
            "42": [{"summary": "Budget adopted.", "action": "Approved", "page": 2}]
        },
    }
    recap = archive_recaps(history, {}, [])["42"]
    assert "PDF p. 2" in recap["lines"][0]
    assert "FilePath=%5CMinutes" in recap["url"]
    row[4] = "Draft minutes"
    assert not archive_recaps(history, {}, [])


def test_prioritize_final_minutes():
    final = {"entity": "2296", "kind": "minutes", "draft": False}
    assert (
        priority(final)
        < priority(dict(final, draft=True))
        < priority({"entity": "2104"})
    )
