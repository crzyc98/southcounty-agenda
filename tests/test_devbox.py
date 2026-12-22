import json
import subprocess

import pytest

from sca import devbox


def test_build_worktree_plan_waves_and_validation():
    issues = [
        {"number": 250, "title": "Configure multi-worktree templates"},
        {"number": 251, "title": "Add parallel CI and fuzzing"},
        {"number": 252, "title": "Add remote kickoff summary"},
    ]
    plan = devbox.build_worktree_plan(issues, max_parallel=2)
    assert plan["total_issues"] == 3
    assert len(plan["waves"]) == 2
    assert len(plan["waves"][0]) == 2 and len(plan["waves"][1]) == 1
    assert plan["waves"][0][0]["isolation"] == "worktree"
    assert plan["waves"][0][0]["branch"].startswith("issue-250-")

    with pytest.raises(ValueError, match="max_parallel"):
        devbox.build_worktree_plan(issues, max_parallel=0)
    with pytest.raises(ValueError, match="Duplicate"):
        devbox.build_worktree_plan([issues[0], issues[0]])


def test_list_merged_worktrees_only_flags_clean_merged_secondary_checkouts(tmp_path):
    porcelain = (
        f"worktree {tmp_path}\nHEAD aaa\nbranch refs/heads/main\n\n"
        f"worktree {tmp_path}/wt-clean\nHEAD bbb\nbranch refs/heads/feat-done\n\n"
        f"worktree {tmp_path}/wt-dirty\nHEAD ccc\nbranch refs/heads/feat-dirty\n\n"
        f"worktree {tmp_path}/wt-open\nHEAD ddd\nbranch refs/heads/feat-open\n"
    )

    def fake_run(cmd, *, cwd=None, **kwargs):
        if cmd[:2] == ["git", "worktree"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=porcelain, stderr="")
        if cmd[:2] == ["git", "branch"]:
            return subprocess.CompletedProcess(
                cmd, 0, stdout="main\nfeat-done\nfeat-dirty\n", stderr=""
            )
        if cmd[:2] == ["git", "status"]:
            dirty = "M file.py\n" if str(cwd).endswith("wt-dirty") else ""
            return subprocess.CompletedProcess(cmd, 0, stdout=dirty, stderr="")
        raise AssertionError(cmd)

    found = devbox.list_merged_worktrees(tmp_path, runner=fake_run)
    assert len(found) == 2
    by_branch = {item["branch"]: item for item in found}
    assert by_branch["feat-done"]["clean"] is True
    assert by_branch["feat-dirty"]["clean"] is False
    assert "feat-open" not in by_branch


def test_fuzz_parsers_handles_corrupted_inputs_without_unhandled_crashes():
    res = devbox.fuzz_parsers(seed=7, iterations=40)
    assert res["ok"] is True, res["crashes"]
    assert res["checks"] == 45 * 6


def test_compare_baseline_and_remote_run_state(tmp_path):
    baseline = tmp_path / "baseline.json"
    first = devbox.compare_baseline(
        {"qa": 200.0, "index": 120.0}, baseline_path=baseline
    )
    assert first["ok"] is True and baseline.is_file()

    regressed = devbox.compare_baseline(
        {"qa": 310.0, "index": 125.0}, baseline_path=baseline, max_regression_pct=25.0
    )
    assert regressed["ok"] is False
    assert any("qa:" in r for r in regressed["regressions"])

    tasks = [
        {
            "title": "Epic #225",
            "branch": "nightly-local-qa",
            "pr_url": "https://github.com/crzyc98/southcounty-agenda/pull/257",
            "checks": "passed",
            "status": "merged",
        },
        {
            "title": "Epic #228",
            "branch": "remote-parallel-devbox",
            "pr_url": None,
            "checks": "pending",
            "status": "blocked",
            "blocker": "Awaiting billing amounts",
        },
    ]
    saved = devbox.save_run_state("overnight-1", tasks, state_dir=tmp_path)
    payload = json.loads(saved.read_text())
    assert "1/2 done" in payload["summary_md"]
    assert "1 blocked" in payload["summary_md"]
    assert "Awaiting billing amounts" in payload["summary_md"]
