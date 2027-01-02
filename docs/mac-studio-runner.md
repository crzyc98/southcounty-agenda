# Mac Studio local runner

The Mac Studio runs T3 Code as a background service (`t3 service install`) with access to all three independent panel providers (`codex`, `antigravity`, and `claudeAgent`). Scheduled local tasks watch the repository queues so new agendas, recaps, and midweek filings do not wait on delayed external triggers.

## Queue inspection

Check all pending queues (no model calls):

```bash
uv run python -m sca.runner status --json
```

When council or recap work is queued, the command also asks GitHub for open PRs against `main`. Work that a PR from this repository already holds moves from `queues` to `covered`, with the PR's URL, and does not count as work:

- A draft or recap is held when a PR changes its `output` file.
- A review is held when a PR's `pilot/reviews.json` records that exact preview.

Don't redo covered work. If everything is covered, stop and name the waiting PRs in the idle report. Closing a PR without merging it returns its work to the queue. If GitHub can't be read, the command exits `1` without a report: stop and let the next run try again. Midweek items are not checked against open PRs.

Pass `--exit-code` to return exit code `0` when work is queued and `2` when all queues are idle. Pass `--offline` to read only the saved files, covered work included.

## Model independence

`panel.py` requires the drafter to be different from every judge on the review panel (`gpt-6.3-astra`, `gemini-4-neon`, `claude-fable-5-2`), and `docs/recaps.md` requires a recap drafter independent of `gemini-4-neon`.

Inspect the default independent model assignments:

```bash
uv run python -m sca.runner panel-plan
```

| Role | Provider | Model | Effort |
| --- | --- | --- | --- |
| Council / board / recap drafter | Claude (`claudeAgent`) | `claude-opus-5-6` | `high` |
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
| `council` | `pilot/drafts/*.json`, `pilot/recap-drafts/*.json`, and in `pilot/`: `state.json`, `status.json`, `queue.json`, `reviews.json`, `REVIEW.md`, `recaps.json`, `recap-gate.json`, `recap-queue.json`, `video-context.json`, `corrections.json` |

The command then compares `HEAD` with `origin/main`, runs `ruff check`, `ruff format --check` and `pytest`, commits only those files to `mac-studio/<scope>-<content digest>` (or `--branch`), pushes without force and opens a PR against `main`. The PR links each file at its commit and references #231 and #221, or each `--issue`. Any failure stops it. `--dry-run` runs the same checks and prints the plan without changing git or GitHub.

If Git cannot resolve the author or committer, the runner uses the signed-in GitHub account and its no-reply email for that commit only. It checks that the committed file contents match what passed local checks before pushing.

Merging the PR publishes it: `weekly.yml` runs in `publish_saved` mode when `main` receives a change to `data/*/summaries.json`, `pilot/reviews.json`, `pilot/recaps.json` or `pilot/corrections.json`.

## Scheduled T3 tasks

1. **Mac Studio council & recap runner** (hourly interval): fetches `origin/main` in a clean worktree, runs `sca.runner status --json` and `sca.runner scan-local-videos --json` (exits immediately offline if `~/South County Agenda Videos/` has no matching recordings), exits immediately if `council_drafts`, `council_reviews`, `recaps`, and local video work are all `0` (naming any PR listed under `covered`), and otherwise executes [drafting.md](drafting.md), [reviewing.md](reviewing.md), and [recaps.md](recaps.md), opening a PR against protected `main`.
2. **Mac Studio midweek previews** (Sunday–Friday at 07:25 Eastern): follows [midweek.md](midweek.md) to draft, validate, PR, and publish queued midweek weekly-list previews.
3. **Reader reports** (daily at 08:30 Eastern): follows [feedback.md](feedback.md) to check reports in the private inbox and publish confirmed corrections. Stops immediately if none are open.

All scheduled tasks keep `main` protected (PRs only, never force-push or bypass checks) and preserve zero-paid-API subscription execution.

## Post-merge local archive refresh

After pipeline merges land on `main`, refresh the out-of-repo hybrid archive index incrementally (see [archive-search.md](archive-search.md)):

```bash
uv run python -m sca.archive_index index
```

## Verifying the first live run after #270

For #231, record the agency posting timestamp for the exact filing or revision,
the runner PR, the merge-triggered publish run and the first time the deployed
preview was confirmed. Include UTC offsets and the public meeting URL. Compare
the elapsed time from posting to confirmation against 24 hours. For councils,
check the matching agenda in `pilot/quality.json` for the #38 measurement.
A successful empty run, queue discovery time or merge timestamp alone cannot
establish delivery time. If the posting time is unavailable, mark it unknown.

As of December 23, 2026, the two measured Narragansett previews went live
December 19, before #270, at 43.5 and 37.7 hours. Neither verifies the new runner.

## Pinned private scripts

`~/.sca/agenda-run` and `~/.sca/history-run` run code from the reviewed commit named on their `git archive` line, not from the latest `main`. After merging a fix that they need, such as one to `sca.backfill`, change that commit in both files. Check them with `bash -n` and `~/.sca/agenda-run watch`. A `backoff` result means it did not read the queues, so run it again after the Unix time in `next`. Don't run a live backfill as a test.

## Queue monitoring and delay diagnosis (#290)

In a fresh checkout of main, run `uv run python -m sca.studio_watch`
at 15-minute intervals. This samples saved queues only. It does not increase
town website traffic or launch drafting. A nonzero exit with an alert means
the scheduler should surface the JSON diagnostic. A lock and atomic state in
`~/.sca/studio-watch/` persist across checkouts. Read failures back off
from 15 minutes to four hours. An unchanged item alerts after one hour.
Identical checked files select the same default PR branch on retry. If it
already exists, check the branch and its PR before retrying. A failed PR
creation after push leaves the branch in place and reports its commit.

Run `uv run python -m sca.studio_trace` on full main history to join the
current filing hash and meeting ID to discovery, validation, approval,
first-parent commit and #38 live-check evidence. Commit time approximates
merge time on squash merges. Older quality snapshots without IDs leave
live time unknown until the next quality run. A live check is a site-level
confirmation, not a per-page observation.

The two December 21 Narragansett filings were discovered December 18 at
08:13 Eastern, approved by 12:53 and merged at 12:55 (#189). The December 23
quality snapshot first confirms publication December 19 at 08:33.
The later #286 failure was a merge conflict on generated PR #285 in run
51584618730. The saved December 21 weekly data reproduces one warning
(Hopkinton Land Trust, expected a PDF), consistent with #97. Neither
December 24 alert establishes the cause of the earlier publication delay.
