import json
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from sca import midweek, panel, runner
from sca.summaries import fingerprint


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


def _queued():
    draft = {"output": "pilot/drafts/a.json", "body": "Council", "date": "2099-01-05"}
    recap = {"output": "pilot/recap-drafts/1.json", "body": "Council", "date": None}
    review = {"token": panel.token({"sha256": "c"}), "body": "Board", "date": None}
    queues = {
        "council_drafts": [draft, {**draft, "output": "pilot/drafts/b.json"}],
        "council_reviews": [review, {**review, "token": "other"}],
        "recaps": [recap],
        "midweek": [],
    }
    counts = {name: len(items) for name, items in queues.items()}
    return {"has_work": True, "counts": counts, "queues": queues}


def _github(prs, *, reviews=(), paths=()):
    def run(cmd, **kwargs):
        if cmd[:3] == ["gh", "pr", "list"]:
            out = json.dumps(prs)
        elif "--paginate" in cmd:
            out = "\n".join(paths)
        else:
            assert cmd[2].endswith("pilot/reviews.json?ref=head")
            out = json.dumps(list(reviews))
        return subprocess.CompletedProcess(cmd, 0, out, "")

    return run


def _pr(*paths, fork=False, changed=None):
    return {
        "number": 9,
        "url": "https://github.com/owner/agenda/pull/9",
        "headRefOid": "head",
        "isCrossRepository": fork,
        "changedFiles": changed or len(paths),
        "files": [{"path": path} for path in paths],
    }


def test_skip_covered_leaves_only_work_no_open_pr_holds():
    pr = _pr("pilot/drafts/a.json", "pilot/recap-drafts/1.json", "pilot/reviews.json")
    before = _queued()
    report = runner.skip_covered(before, run=_github([pr], reviews=[{"sha256": "c"}]))
    assert report["counts"] == {
        "council_drafts": 1,
        "council_reviews": 1,
        "recaps": 0,
        "midweek": 0,
    }
    assert report["queues"]["council_drafts"][0]["output"] == "pilot/drafts/b.json"
    assert report["queues"]["council_reviews"][0]["token"] == "other"
    assert [item["queue"] for item in report["covered"]] == [
        "council_drafts",
        "council_reviews",
        "recaps",
    ]
    assert {item["pr"] for item in report["covered"]} == {pr["url"]}
    assert report["has_work"] is True
    assert before == _queued()


def test_skip_covered_is_idle_when_a_pr_holds_everything():
    report = _queued()
    report["queues"].update(council_drafts=report["queues"]["council_drafts"][:1])
    report["queues"].update(council_reviews=[], recaps=[])
    # Files past the first 100 are missing from the PR list.
    run = _github([_pr("x", changed=101)], paths=["x", "pilot/drafts/a.json"])
    assert runner.skip_covered(report, run=run)["has_work"] is False


def test_skip_covered_ignores_forks_and_shared_state_files():
    prs = [_pr("pilot/drafts/a.json", fork=True), _pr("pilot/state.json")]
    report = runner.skip_covered(_queued(), run=_github(prs))
    assert report["covered"] == []
    assert report["counts"] == _queued()["counts"]


def test_status_stops_when_open_prs_are_unknown(tmp_path, monkeypatch, capsys):
    entry = {"sha256": "a" * 64, "output": "pilot/drafts/a.json"}
    (tmp_path / "queue.json").write_text(json.dumps([entry]))

    def offline(*args):
        raise ValueError("offline")

    monkeypatch.setattr(runner, "_open_prs", offline)
    args = ["status", "--json", "--root", str(tmp_path), "--data", str(tmp_path)]
    assert runner.main(args) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "do not start work" in captured.err
    assert runner.main([*args, "--offline"]) == 0
    assert json.loads(capsys.readouterr().out)["counts"]["council_drafts"] == 1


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


WEEK = "2099-12-21"  # Far enough ahead that every meeting is upcoming.
WEEK_FILE = f"data/{WEEK}/summaries.json"


def _meeting(key, text="The school budget is on the agenda.", **extra):
    return {
        "town": "Westerly",
        "body": "Westerly Town Council",
        "date": WEEK,
        "time": "18:00",
        "source": f"https://example.org/?MeetingID={key}",
        "agenda_url": f"https://example.org/{key}.pdf",
        "agenda_text": f"{text} Item {key}.",
        **extra,
    }


def _draft(row, **extra):
    return {
        "fingerprint": fingerprint(row),
        "bullets": ["The council may vote on the school budget."],
        "evidence": ["school budget"],
        "flags": ["budget"],
        **extra,
    }


def _save_week(root, rows):
    week = root / "data" / WEEK
    week.mkdir(parents=True)
    (week / "meetings.json").write_text(json.dumps(rows))
    queue = {str(i): fingerprint(row) for i, row in enumerate(rows, 1)}
    (week / "summaries.json").write_text(json.dumps({"midweek": queue, "meetings": {}}))
    return week


def _validate(tmp_path, drafts, *flags):
    path = tmp_path / "drafts.json"
    path.write_text(json.dumps(drafts))
    data = str(tmp_path / "data")
    return runner.main(["validate-midweek", str(path), "--data", data, *flags])


def test_validate_midweek_reports_each_kind_of_problem(tmp_path, capsys):
    rows = [_meeting(n) for n in range(1, 6)]
    week = _save_week(tmp_path, rows)
    before = (week / "summaries.json").read_text()
    drafts = {
        "1": _draft(rows[0]),
        "2": _draft(rows[1], evidence=["invented"]),
        "3": _draft(rows[2], fingerprint="old"),
        "4": "not a draft",
        "99": _draft(rows[0]),
    }
    assert _validate(tmp_path, drafts, "--json", "--apply") == 1
    report = json.loads(capsys.readouterr().out)
    assert report["valid"] == ["1"]
    assert report["invalid"] == [
        {"id": "2", "error": "Excerpt missing from agenda"},
        {"id": "4", "error": "Expected a draft object"},
    ]
    assert report["stale"] == [
        {"id": "3", "expected": fingerprint(rows[2]), "found": "old"}
    ]
    assert report["unknown"] == ["99"]
    assert report["undrafted"] == ["5"]
    assert report["ok"] is report["applied"] is False
    # One bad draft keeps the good ones from being saved too.
    assert (week / "summaries.json").read_text() == before

    assert _validate(tmp_path, drafts) == 1
    text = capsys.readouterr().out
    assert "invalid: 2: Excerpt missing from agenda" in text
    assert "stale: 3" in text and "unknown: 99" in text


@pytest.mark.parametrize("change", ["stale", "unknown", "invalid"])
def test_validate_midweek_fails_on_any_single_problem(tmp_path, change):
    row = _meeting(1)
    _save_week(tmp_path, [row])
    drafts = {
        "stale": {"1": _draft(row, fingerprint="old")},
        "unknown": {"1": _draft(row), "2": _draft(row)},
        "invalid": {"1": _draft(row, bullets=[], evidence=[])},
    }[change]
    assert _validate(tmp_path, drafts, "--apply") == 1


def test_validate_midweek_strict_and_apply(tmp_path, capsys):
    rows = [_meeting(1), _meeting(2)]
    week = _save_week(tmp_path, rows)
    partial = {"1": _draft(rows[0])}
    before = (week / "summaries.json").read_text()
    assert _validate(tmp_path, partial) == 0
    assert _validate(tmp_path, partial, "--strict", "--apply") == 1
    assert (week / "summaries.json").read_text() == before
    capsys.readouterr()

    assert _validate(tmp_path, partial, "--apply", "--json") == 0
    assert json.loads(capsys.readouterr().out)["applied"] is True
    saved = json.loads((week / "summaries.json").read_text())
    assert saved["meetings"]["1"]["status"] == "ready"
    now = f"{WEEK}T08:00"
    assert [item["id"] for item in midweek.pending(week, now)] == ["2"]


def test_validate_midweek_rejects_unreadable_input(tmp_path, capsys):
    assert _validate(tmp_path, {}) == 1
    assert "No saved week" in capsys.readouterr().err
    _save_week(tmp_path, [_meeting(1)])
    assert _validate(tmp_path, []) == 1
    assert "Expected a mapping" in capsys.readouterr().err
    (tmp_path / "drafts.json").write_text("{")
    args = ["validate-midweek", str(tmp_path / "drafts.json")]
    assert runner.main([*args, "--data", str(tmp_path / "data")]) == 1


def _git(root, *args):
    proc = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=True
    )
    return proc.stdout.strip()


class Repo:
    """A real throwaway clone and origin. Only uv, gh and the origin URL are faked."""

    def __init__(self, tmp_path):
        self.root = tmp_path / "clone"
        self.origin = tmp_path / "origin.git"
        self.calls = []
        self.fail = {}
        self.hook = lambda cmd: None
        _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(self.origin))
        _git(tmp_path, "init", "-q", "-b", "main", str(self.root))
        for key, value in {
            "user.name": "Test",
            "user.email": "test@example.org",
            "commit.gpgsign": "false",
        }.items():
            _git(self.root, "config", key, value)
        for path in (
            "data/2099-12-14/summaries.json",
            WEEK_FILE,
            f"data/{WEEK}/meetings.json",
            "pilot/state.json",
            "pilot/reviews.json",
            "pilot/status.json",
            "pilot/drafts/a.json",
            "src/code.py",
        ):
            self.write(path, "[]\n")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "Start")
        _git(self.root, "remote", "add", "origin", str(self.origin))
        _git(self.root, "push", "-q", "origin", "main")
        self.start = _git(self.root, "rev-parse", "HEAD")

    def write(self, path, text="[1]\n"):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def run(self, cmd, *, check, **kwargs):
        self.calls.append(cmd)
        self.hook(cmd)
        line = " ".join(cmd)
        for start, message in self.fail.items():
            if line.startswith(start):
                return subprocess.CompletedProcess(cmd, 1, message, "")
        if cmd[0] == "uv":
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd[:2] == ["gh", "api"]:
            return subprocess.CompletedProcess(cmd, 0, '{"login":"tester","id":42}', "")
        if cmd[0] == "gh":
            url = "https://github.com/owner/agenda/pull/9\n"
            return subprocess.CompletedProcess(cmd, 0, url, "")
        if cmd[:3] == ["git", "remote", "get-url"]:
            url = "https://user:secret@github.com/owner/agenda.git\n"
            return subprocess.CompletedProcess(cmd, 0, url, "")
        return subprocess.run(cmd, check=check, **kwargs)

    def submit(self, **kwargs):
        now = datetime(2099, 12, 21, 7, 25, tzinfo=runner.EASTERN)
        return runner.submit_pr(root=self.root, now=now, run=self.run, **kwargs)

    def branches(self):
        out = _git(self.origin, "for-each-ref", "--format=%(refname:short)")
        return out.splitlines()

    def assert_untouched(self):
        assert self.branches() == ["main"]
        assert _git(self.origin, "rev-parse", "main") == self.start
        assert _git(self.root, "rev-parse", "HEAD") == self.start
        assert _git(self.root, "branch", "--show-current") == "main"
        assert _git(self.root, "diff", "--cached", "--name-only") == ""
        assert not [c for c in self.calls if c[0] == "gh" or c[1] == "push"]


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def test_submit_pr_opens_a_clean_midweek_pr(repo):
    repo.write(WEEK_FILE)
    plan = repo.submit()
    branch = plan["branch"]
    assert branch.startswith("mac-studio/midweek-")
    assert plan["scope"] == "midweek" and plan["branch"] == branch
    assert plan["url"] == "https://github.com/owner/agenda/pull/9"
    assert repo.branches() == [branch, "main"]
    assert _git(repo.origin, "rev-parse", "main") == repo.start
    assert _git(repo.origin, "rev-parse", branch) == plan["commit"]
    assert _git(repo.origin, "rev-parse", f"{branch}^") == repo.start
    assert _git(repo.root, "diff", "--name-only", "HEAD^", "HEAD") == WEEK_FILE
    assert _git(repo.root, "status", "--porcelain") == ""

    lines = [" ".join(c) for c in repo.calls]
    push = next(i for i, line in enumerate(lines) if line.startswith("git push"))
    for check in runner.CHECKS:
        assert lines.index(" ".join(check)) < push
    assert not any("force" in c or c == "-f" for cmd in repo.calls for c in cmd)
    create = repo.calls[-1]
    assert create[:3] == ["gh", "pr", "create"]
    assert create[create.index("--base") + 1] == "main"
    assert create[create.index("--head") + 1] == branch
    body = create[create.index("--body") + 1]
    link = f"https://github.com/owner/agenda/blob/{plan['commit']}/{WEEK_FILE}"
    assert link in body and "#231, #221" in body
    assert "secret" not in json.dumps(plan)


def test_submit_pr_without_git_identity(repo):
    repo.write(WEEK_FILE)
    repo.fail["git var"] = "Author identity unknown"
    repo.submit()
    assert (
        _git(repo.root, "log", "-1", "--format=%ae")
        == "42+tester@users.noreply.github.com"
    )
    assert _git(repo.root, "config", "user.email") == "test@example.org"


def test_submit_pr_commits_only_council_files(repo):
    files = [
        "pilot/drafts/b.json",
        "pilot/recap-drafts/1.json",
        "pilot/recap-gate.json",
        "pilot/state.json",
        "pilot/status.json",
    ]
    for path in files:
        repo.write(path)
    _git(repo.root, "add", files[0])  # Already staged work is accepted too.
    plan = repo.submit(scope="council", branch="reviews/dec-21", issues=(40,))
    assert plan["files"] == files and plan["branch"] == "reviews/dec-21"
    changed = _git(repo.root, "diff", "--name-only", "HEAD^", "HEAD")
    assert changed.splitlines() == files
    assert "Refs #40" in plan["body"] and "#231" not in plan["body"]


def test_submit_pr_dry_run_checks_everything_and_changes_nothing(repo):
    repo.write(WEEK_FILE)
    plan = repo.submit(dry_run=True)
    assert plan["dry_run"] and "url" not in plan and "commit" not in plan
    assert WEEK_FILE in plan["body"] and "midweek" in plan["title"]
    assert [tuple(c) for c in repo.calls if c[0] == "uv"] == list(runner.CHECKS)
    repo.assert_untouched()


@pytest.mark.parametrize(
    ("paths", "scope", "match"),
    [
        ([], "auto", "No changed files"),
        (["src/code.py"], "auto", "outside the allowlist: src/code.py"),
        (["notes.txt", WEEK_FILE], "midweek", "outside the allowlist: notes.txt"),
        (["pilot/accuracy.json"], "council", "outside the allowlist"),
        (["pilot/drafts/deep/a.json"], "council", "outside the allowlist"),
        (["pilot/drafts/a.py"], "council", "outside the allowlist"),
        (["other/pilot/drafts/a.json"], "council", "outside the allowlist"),
        (["data/2099-12-14/summaries.json"], "midweek", "outside the allowlist"),
        ([f"data/{WEEK}/meetings.json"], "midweek", "outside the allowlist"),
        ([WEEK_FILE, "pilot/reviews.json"], "auto", "Mixed"),
        ([WEEK_FILE], "council", "Expected council"),
        (["pilot/reviews.json"], "midweek", "Expected midweek"),
        # A new week belongs to the Saturday build.
        (["data/2100-01-04/summaries.json"], "midweek", "Unexpected change type"),
    ],
)
def test_submit_pr_refuses_changes_outside_one_scope(repo, paths, scope, match):
    for path in paths:
        repo.write(path)
    with pytest.raises(ValueError, match=match):
        repo.submit(scope=scope)
    assert not [c for c in repo.calls if c[0] == "uv"]
    repo.assert_untouched()


def test_submit_pr_refuses_moves_deletions_and_symlinks(repo):
    (repo.root / "pilot/reviews.json").unlink()
    with pytest.raises(ValueError, match="Unexpected change type"):
        repo.submit()
    repo.write("pilot/reviews.json", "[]\n")
    (repo.root / "pilot/drafts/b.json").symlink_to("/etc/hosts")
    with pytest.raises(ValueError, match="Unexpected change type"):
        repo.submit()
    (repo.root / "pilot/drafts/b.json").unlink()
    _git(repo.root, "mv", "src/code.py", "pilot/drafts/code.json")
    assert set(runner.changed_files(repo.root)) == {
        "src/code.py",
        "pilot/drafts/code.json",
    }
    with pytest.raises(ValueError, match="outside the allowlist: src/code.py"):
        repo.submit()


@pytest.mark.parametrize(
    "branch", ["main", "Main", "HEAD", "refs/heads/main", "+x", "HEAD:main", "a..b"]
)
def test_submit_pr_refuses_unsafe_branches(repo, branch):
    repo.write(WEEK_FILE)
    with pytest.raises(ValueError, match="Refusing|check-ref-format"):
        repo.submit(branch=branch, skip_base_check=True)
    repo.assert_untouched()


def test_submit_pr_requires_the_current_main(repo):
    repo.write("src/code.py", "extra = 1\n")
    _git(repo.root, "commit", "-qam", "Local only")
    repo.write(WEEK_FILE)
    with pytest.raises(ValueError, match="does not match origin/main"):
        repo.submit(dry_run=True)
    assert repo.submit(dry_run=True, skip_base_check=True)["scope"] == "midweek"
    assert repo.branches() == ["main"]


def test_submit_pr_refuses_an_existing_remote_branch(repo):
    _git(repo.root, "push", "-q", "origin", "main:taken")
    repo.write(WEEK_FILE)
    with pytest.raises(ValueError, match="already exists"):
        repo.submit(branch="taken")
    assert _git(repo.origin, "rev-parse", "taken") == repo.start


@pytest.mark.parametrize("check", runner.CHECKS)
def test_submit_pr_stops_when_a_check_fails(repo, check):
    repo.write(WEEK_FILE)
    repo.fail[" ".join(check)] = "1 problem found"
    with pytest.raises(ValueError, match="1 problem found"):
        repo.submit()
    repo.assert_untouched()


def test_submit_pr_stops_when_something_moves_during_the_checks(repo):
    repo.write(WEEK_FILE)
    repo.hook = lambda cmd: cmd[-1] == "-q" and repo.write("pilot/state.json")
    with pytest.raises(ValueError, match="working tree changed"):
        repo.submit()
    repo.assert_untouched()


def test_submit_pr_rejects_edits_to_an_already_modified_preview(repo):
    repo.write(WEEK_FILE)
    repo.hook = lambda cmd: cmd[-1] == "-q" and repo.write(WEEK_FILE, "[2]\n")
    with pytest.raises(ValueError, match="working tree changed"):
        repo.submit()
    repo.assert_untouched()


def test_submit_pr_checks_committed_preview_before_push(repo):
    repo.write(WEEK_FILE)
    repo.hook = lambda cmd: cmd[:2] == ["git", "add"] and repo.write(WEEK_FILE, "[2]\n")
    with pytest.raises(ValueError, match="Committed files differ"):
        repo.submit()
    assert not any(cmd[:2] == ["git", "push"] for cmd in repo.calls)


def test_submit_pr_reports_a_pushed_branch_without_a_pr(repo):
    repo.write(WEEK_FILE)
    repo.fail["gh pr create"] = "not logged in"
    with pytest.raises(ValueError, match="(?s)Pushed topic at .* no PR.*not logged in"):
        repo.submit(branch="topic")


def test_submit_pr_command_line(monkeypatch, capsys):
    seen = {}

    def submit(**kwargs):
        seen.update(kwargs)
        if kwargs["scope"] == "council":
            raise ValueError("No changed files to submit")
        return {
            "scope": "midweek",
            "files": [WEEK_FILE],
            "branch": "topic",
            "title": "Title",
            "commit_message": "Message",
            "body": "Body",
            "dry_run": True,
        }

    monkeypatch.setattr(runner, "submit_pr", submit)
    args = ["submit-pr", "--dry-run", "--issue", "7", "--branch", "topic"]
    assert runner.main(args) == 0
    assert seen == {
        "scope": "auto",
        "branch": "topic",
        "issues": (7,),
        "dry_run": True,
        "skip_base_check": False,
    }
    out = capsys.readouterr().out
    assert "Planned midweek PR" in out and WEEK_FILE in out and "Body" in out
    assert runner.main([*args, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["branch"] == "topic"
    assert runner.main(["submit-pr", "--scope", "council"]) == 1
    assert seen["issues"] == (231, 221) and seen["dry_run"] is False
    assert "Not submitted: No changed files" in capsys.readouterr().err


def test_restart_after_pr_outage_does_not_resubmit(repo):
    repo.write(WEEK_FILE)
    repo.fail["gh pr create"] = "offline"
    with pytest.raises(ValueError, match="but opened no PR"):
        repo.submit()
    _git(repo.root, "switch", "main")
    repo.write(WEEK_FILE)
    with pytest.raises(ValueError, match="already exists"):
        runner.submit_pr(root=repo.root, run=repo.run)
    assert sum(tuple(cmd[:2]) == ("git", "push") for cmd in repo.calls) == 1
