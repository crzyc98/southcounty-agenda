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

## Validating midweek drafts

Check a draft file (see [midweek.md](midweek.md)) against the current queue and each agenda:

```bash
uv run python -m sca.runner validate-midweek "$DRAFTS" --json
```

The report lists valid, invalid (with the reason), stale, unknown and undrafted meetings. Any invalid, stale or unknown entry exits `1`. `--strict` also fails when a queued meeting has no draft. `--apply` saves the drafts, but only when the check passes.

## Submitting a PR

After saving midweek previews or recording council work, run this from a checkout of the current `origin/main`:

```bash
uv run python -m sca.runner submit-pr --dry-run
uv run python -m sca.runner submit-pr
```

`--scope auto` (the default) picks the scope from the changed files. One file outside the list, or a mix of scopes, refuses the whole submission.

| Scope | Files |
| --- | --- |
| `midweek` | The latest week's `data/YYYY-MM-DD/summaries.json` |
| `council` | `pilot/drafts/*.json`, `pilot/recap-drafts/*.json`, and in `pilot/`: `state.json`, `queue.json`, `reviews.json`, `REVIEW.md`, `recaps.json`, `recap-queue.json`, `corrections.json` |

`pilot/status.json` (rewritten by `sca.daily review` and `screen`) and `pilot/recap-gate.json` (rewritten by `sca.recaps publish`) are not on the list, so a run that changed either one is refused.

The command then compares `HEAD` with `origin/main`, runs `ruff check`, `ruff format --check` and `pytest`, commits only those files to `mac-studio/<scope>-<time>` (or `--branch`), pushes without force and opens a PR against `main`. The PR links each file at its commit and references #231 and #221, or each `--issue`. Any failure stops it. `--dry-run` runs the same checks and prints the plan without changing git or GitHub.

Merging the PR publishes it: `weekly.yml` runs in `publish_saved` mode when `main` receives a change to `data/*/summaries.json`, `pilot/reviews.json`, `pilot/recaps.json` or `pilot/corrections.json`.

## Scheduled T3 tasks

1. **Mac Studio council & recap runner** (hourly interval): fetches `origin/main` in a clean worktree, runs `sca.runner status --json`, exits immediately if `council_drafts`, `council_reviews`, and `recaps` are all `0`, and otherwise executes [drafting.md](drafting.md), [reviewing.md](reviewing.md), and [recaps.md](recaps.md), opening a PR against protected `main`.
2. **Mac Studio midweek previews** (Sunday–Friday at 07:25 Eastern): follows [midweek.md](midweek.md) to draft, validate, PR, and publish queued midweek weekly-list previews.

All scheduled tasks keep `main` protected (PRs only, never force-push or bypass checks) and preserve zero-paid-API subscription execution.

## Post-merge local archive refresh

After pipeline merges land on `main`, refresh the out-of-repo hybrid archive index incrementally (see [archive-search.md](archive-search.md)):

```bash
uv run python -m sca.archive_index index
```
