# Mac Studio local runner

The Mac Studio runs T3 Code as a background service (`t3 service install`) with access to all three independent panel providers (`codex`, `antigravity`, and `claudeAgent`). Scheduled local tasks watch the repository queues so new agendas, recaps, and midweek filings do not wait on delayed external triggers.

## Queue inspection

Check all pending queues offline (zero network or model calls):

```bash
uv run python -m sca.runner status --json
```

Pass `--exit-code` to return exit code `0` when work is queued and `2` when all queues are idle.

## Model independence

`panel.py` requires the drafter to be different from every judge on the review panel (`gpt-6.3-astra`, `gemini-4-neon`, `claude-fable-5-2`), and `docs/recaps.md` requires a recap drafter independent of `gemini-4-neon`.

Inspect the default independent model assignments:

```bash
uv run python -m sca.runner panel-plan
```

| Role | Provider | Model | Effort |
| --- | --- | --- | --- |
| Council / board / recap drafter | Claude (`claudeAgent`) | `claude-sonnet-5-6` | `high` |
| Panel judge 1 (Astra) | Codex (`codex`) | `gpt-6.3-astra` | `high` |
| Panel judge 2 (Neon) | Antigravity (`antigravity`) | `gemini-4-neon` | `high` |
| Panel judge 3 (Fable) | Claude (`claudeAgent`) | `claude-fable-5-2` | `high` |
| Minutes / overview recap reviewer | Antigravity (`antigravity`) | `gemini-4-neon` | `high` |

## Combining ballots

After the three fresh, parallel, read-only judge delegates return their JSON ballots, validate and merge them into one temporary file outside the checkout before recording:

```bash
uv run python -m sca.runner combine-ballots \
  --token <ballot-token> \
  --out /tmp/panel-<sha12>.json \
  /tmp/astra.json /tmp/neon.json /tmp/fable.json
uv run python -m sca.daily review <sha12> --panel /tmp/panel-<sha12>.json
rm -f /tmp/astra.json /tmp/neon.json /tmp/fable.json /tmp/panel-<sha12>.json
```

## Scheduled T3 tasks

1. **Mac Studio council & recap runner** (hourly interval): fetches `origin/main` in a clean worktree, runs `sca.runner status --json`, exits immediately if `council_drafts`, `council_reviews`, and `recaps` are all `0`, and otherwise executes [drafting.md](drafting.md), [reviewing.md](reviewing.md), and [recaps.md](recaps.md), opening a PR against protected `main`.
2. **Mac Studio midweek previews** (Sunday–Friday at 07:25 Eastern): follows [midweek.md](midweek.md) to draft, validate, PR, and publish queued midweek weekly-list previews.

All scheduled tasks keep `main` protected (PRs only, never force-push or bypass checks) and preserve zero-paid-API subscription execution.

## Post-merge local archive refresh

After pipeline merges land on `main`, refresh the out-of-repo hybrid archive index incrementally (see [archive-search.md](archive-search.md)):

```bash
uv run python -m sca.archive_index index
```
