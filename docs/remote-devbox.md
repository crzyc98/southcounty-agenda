# Remote parallel dev box on Mac Studio

With `t3 service install` running on the 18-core M5 Max Mac Studio, you can kick off multi-worktree development, parallel CI/fuzzing sweeps, and overnight PR runs from your phone or laptop over **T3 Connect** or **Tailscale**.

## Multi-worktree conventions

- Launch each independent issue in an isolated worktree branched from `origin/main` (`isolation: "worktree"` in `delegate_task`), limiting concurrency to `max_parallel=4` per wave so local builds and tests stay fast.
- Pair each implementation worktree with an independent review delegate before opening a PR.
- Inspect clean merged worktrees before pruning:

```bash
uv run python -m sca.devbox merged-worktrees
```

## 18-core parallel CI & parser fuzzing

Run `ruff check`, `ruff format --check`, Node tests, and sharded `pytest` suites concurrently across CPU cores, or run deterministic parser fuzzing over PDF/DOCX/HTML/ICS/splitter edge cases:

```bash
uv run python -m sca.devbox ci --workers 8
uv run python -m sca.devbox fuzz --seed 42 --iterations 200
```

## Remote kickoff & restart resilience

Persist per-task progress (branch, PR URL, CI state, and open blockers) outside git via `devbox.save_run_state` (`~/.cache/southcounty-agenda/devbox/runs/`) and render mobile-friendly summaries via `devbox.format_remote_summary`.
