import os
import subprocess
from pathlib import Path

import pytest
import yaml

SCRIPT = Path("scripts/publish-state.sh").resolve()


@pytest.mark.parametrize("merged", ["true", "false"])
def test_only_generated_commit_can_merge(tmp_path, merged):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "-b", "main")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.org")
    git("commit", "--allow-empty", "-m", "initial")
    git("init", "--bare", "remote.git")
    git("remote", "add", "origin", str(tmp_path / "remote.git"))
    initial = git("rev-parse", "HEAD")
    gh = tmp_path / "gh"
    gh.write_text("""#!/bin/bash
echo "$*" >> requests
case "$*" in
  *pulls/12/merge*) echo "$MERGED" ;;
  *pulls*) echo 12 ;;
  *) exit 1 ;;
esac
""")
    gh.chmod(0o755)
    env = dict(
        os.environ,
        PATH=f"{tmp_path}:{os.environ['PATH']}",
        GITHUB_SHA=initial,
        GITHUB_REF="refs/heads/main",
        GITHUB_RUN_ID="42",
        GITHUB_RUN_ATTEMPT="2",
        GITHUB_REPOSITORY="owner/project",
        GITHUB_SERVER_URL="https://github.com",
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
        MERGED=merged,
    )

    def publish():
        return subprocess.run(
            ["bash", SCRIPT, "Scheduled update"], check=False, cwd=tmp_path, env=env
        ).returncode

    assert publish() == 0
    assert not (tmp_path / "requests").exists()
    (tmp_path / "state").write_text("updated")
    git("add", "state")
    assert (publish() == 0) == (merged == "true")
    assert git("diff", "--name-only", initial, "HEAD") == "state"
    create, merge = (tmp_path / "requests").read_text().splitlines()
    assert "base=main" in create and "head=automation/42-2" in create
    assert "sha=" + git("rev-parse", "HEAD") in merge
    assert "merge_method=squash" in merge
    # The marker stops an empty failed run and never reaches main.
    assert "[skip ci]" in git("log", "-1", "--format=%B")
    assert "commit_title=Scheduled update (#12)" in merge
    assert "commit_message=Generated files from" in merge
    assert "skip ci" not in merge
    refs = git("ls-remote", "--heads", "origin")
    assert "refs/heads/main" not in refs
    assert ("automation/42-2" in refs) == (merged == "false")


@pytest.mark.parametrize(
    "workflow,job",
    [("weekly", "digest"), ("pilot", "pipeline"), ("sunday-digest", "deliver")],
)
def test_scheduled_writers_use_pr(workflow, job):
    config = yaml.safe_load(Path(f".github/workflows/{workflow}.yml").read_text())
    writer = config["jobs"][job]
    assert writer["permissions"]["pull-requests"] == "write"
    # Further conditions may narrow the main-only guard, never widen it.
    assert writer["if"].split(" && ")[0] == "github.ref == 'refs/heads/main'"
    assert "||" not in writer["if"]
    [step] = [
        s
        for s in writer["steps"]
        if "bash scripts/publish-state.sh" in s.get("run", "")
    ]
    assert "git add --" in step["run"]
    assert step["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert "git push" not in str(writer)


@pytest.mark.parametrize("workflow,job", [("weekly", "digest"), ("pilot", "pipeline")])
def test_generated_files_are_tested_before_merging(workflow, job):
    config = yaml.safe_load(Path(f".github/workflows/{workflow}.yml").read_text())
    runs = [s.get("run", "") for s in config["jobs"][job]["steps"]]
    [publish] = [i for i, r in enumerate(runs) if "scripts/publish-state.sh" in r]
    assert runs[publish - 1] == "uv run pytest -q"


def test_sent_email_is_always_recorded():
    # A failed test must not lose the record of a send, or it could repeat.
    config = yaml.safe_load(Path(".github/workflows/sunday-digest.yml").read_text())
    steps = config["jobs"]["deliver"]["steps"]
    [publish] = [
        i for i, s in enumerate(steps) if "publish-state.sh" in s.get("run", "")
    ]
    assert "sca.delivery" in steps[publish - 1]["run"]
