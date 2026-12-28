import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from sca import accuracy

EASTERN = accuracy.EASTERN
MONDAY = datetime(2026, 12, 14, tzinfo=EASTERN)


def at(days, hour=12):
    return (MONDAY + timedelta(days=days, hours=hour)).isoformat()


class Evidence:
    """Four clean weeks, one approval and one live check in each."""

    def __init__(self):
        self.reports = []
        self.log = []
        self.failed = set()  # runs whose live check did not pass
        self.stale = set()  # runs built before the correction was merged
        self.runs = [
            {
                "id": week,
                "created_at": at(week * 7 + 2),
                "html_url": f"https://example.org/{week}",
            }
            for week in range(5)
        ]

    def open_reports(self):
        return self.reports

    def weekly_runs(self):
        return self.runs

    def live_check(self, run):
        return None if run["id"] in self.failed else run["created_at"]

    def corrections(self, run):
        return [] if run["id"] in self.stale else self.log


@pytest.fixture
def evidence(monkeypatch):
    monkeypatch.setattr(accuracy, "approved", lambda r: r["ok"])
    return Evidence()


REVIEWS = [
    {
        "ok": True,
        "meeting_id": str(week),
        "date": at(week * 7 + 3)[:10],
        "reviewed_at": at(week * 7 + 1),
    }
    for week in range(4)
]


def results(evidence, reviews=REVIEWS, days=28, **saved):
    now = datetime.fromisoformat(at(days, 7))
    saved = {
        "reports_since": at(0, 0),
        "inbox_gaps": [],
        "checked": at(days, 0),
        **saved,
    }
    outcome = accuracy.evaluate(reviews, evidence.log, evidence, now, saved)
    return outcome, [w["result"] for w in outcome["weeks"]]


def test_gate_passes_only_after_four_complete_weeks(evidence):
    outcome, weeks = results(evidence, days=27)
    assert weeks == ["clean"] * 3 + ["in progress"]
    assert outcome["passed_on"] is None
    outcome, weeks = results(evidence)
    assert weeks == ["clean"] * 4 + ["in progress"]
    assert outcome["passed_on"] == "2027-01-11"
    assert "4 of 4 clean weeks" in accuracy.report(outcome)


def test_weeks_need_an_approval_in_time_and_a_later_live_check(evidence):
    late = {**REVIEWS[0], "reviewed_at": at(4)}
    rejected = {**REVIEWS[1], "ok": False}
    evidence.failed = {2}
    after_check = {**REVIEWS[3], "reviewed_at": at(3 * 7 + 3)}
    outcome, weeks = results(evidence, [late, rejected, REVIEWS[2], after_check])
    assert weeks[:4] == ["no previews", "no previews", "no live check", "no live check"]
    assert outcome["passed_on"] is None


def test_open_reports_and_corrections_hold_the_gate(evidence):
    evidence.reports = [{"number": 9, "created_at": at(8)}]
    outcome, weeks = results(evidence)
    assert weeks[1] == "open report" and outcome["passed_on"] is None

    # A report from before the first week also blocks, whatever the count.
    evidence.reports = [{"number": 1, "created_at": at(-1)}]
    outcome, weeks = results(evidence)
    assert outcome["clean_weeks"] == 4 and outcome["passed_on"] is None

    evidence.reports = []
    evidence.log = [
        {"meeting_id": "0", "reported_at": at(1), "withdrawn_at": at(1, 15)}
    ]
    outcome, weeks = results(evidence)
    fix = outcome["weeks"][0]["corrections"][0]
    assert weeks[0] == "clean" and fix["hours"] == 24.0 and outcome["passed_on"]
    assert "live after 24.0 h" in accuracy.report(outcome)

    # The first run published a commit without the fix, so the next one counts.
    evidence.stale = {0}
    outcome, weeks = results(evidence)
    assert weeks[0] == "late correction" and outcome["passed_on"] is None
    evidence.stale = set(range(5))
    outcome, weeks = results(evidence)
    assert weeks[0] == "correction not live" and outcome["unresolved"] == 1


def test_weeks_without_a_working_report_form_do_not_count(evidence):
    outcome, weeks = results(evidence, reports_since=at(7, 1))
    assert weeks == ["no report form"] * 2 + ["clean"] * 2 + ["in progress"]
    assert outcome["passed_on"] is None
    assert outcome["reports_since"] == at(7, 1)
    # The first successful check starts the clock.
    outcome, weeks = results(evidence, reports_since=None)
    assert set(weeks) == {"no report form"}
    assert outcome["reports_since"] == outcome["checked"]

    # The inbox failed in the third week and recovered in the fifth.
    outcome, weeks = results(evidence, checked=at(16))
    assert weeks == ["clean"] * 2 + ["no report form"] * 3
    assert outcome["passed_on"] is None
    # Later checks remember the outage, and earlier clean weeks survive it.
    outcome, weeks = results(evidence, inbox_gaps=outcome["inbox_gaps"])
    assert weeks == ["clean"] * 2 + ["no report form"] * 3


def test_reports_come_only_from_a_reachable_private_inbox(monkeypatch):
    calls = []
    answers = {}

    def run(command, **options):
        calls.append((command[2], (options["env"] or {}).get("GH_TOKEN")))
        assert ("/issues?" in command[2]) == ({"--paginate", "--slurp"} <= {*command})
        return SimpleNamespace(stdout=json.dumps(answers[command[2]]))

    monkeypatch.setattr(accuracy.subprocess, "run", run)
    for inbox in ((), ("o/inbox", ""), ("", "token")):
        with pytest.raises(RuntimeError, match="not configured"):
            accuracy.GitHub("o/site", *inbox).open_reports()
    assert not calls

    github = accuracy.GitHub("o/site", "o/inbox", "token")
    issues = "repos/o/inbox/issues?state=open&per_page=100"
    # A report counts even if its label is missing.
    answers[issues] = [
        [{"created_at": at(1), "labels": []}],
        [{"created_at": at(2)}, {"created_at": at(3), "pull_request": {}}],
    ]
    usable = {"private": True, "archived": False, "has_issues": True}
    for broken in ({"private": False}, {"archived": True}, {"has_issues": False}):
        answers["repos/o/inbox"] = {**usable, **broken}
        with pytest.raises(RuntimeError, match="cannot take private reports"):
            github.open_reports()
    answers["repos/o/inbox"] = usable
    assert github.open_reports() == [{"created_at": at(1)}, {"created_at": at(2)}]
    assert {token for _, token in calls} == {"token"}
    # Evidence from this repository never uses the inbox token.
    answers["repos/o/site/actions/runs/1/jobs"] = {"jobs": []}
    github.live_check({"id": 1})
    assert calls[-1][1] is None


def test_switches_need_both_the_setting_and_the_gate(tmp_path):
    on, off = {"content": {"digest": True}}, {"content": {"digest": False}}
    path = tmp_path / "accuracy.json"
    assert not accuracy.enabled(on, "digest", tmp_path)
    path.write_text(json.dumps({"passed_on": None}))
    assert not accuracy.enabled(on, "digest", tmp_path)
    path.write_text(json.dumps({"passed_on": "2027-01-11"}))
    assert accuracy.enabled(on, "digest", tmp_path)
    assert not accuracy.enabled(off, "digest", tmp_path)
    assert not accuracy.enabled(on, "events", tmp_path)
    with pytest.raises(ValueError):
        accuracy.enabled(on, "recap", tmp_path)
