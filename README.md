# South County Agenda

An unofficial, independent weekly digest of public meeting agendas for the nine towns of Washington County, Rhode Island: Charlestown, Exeter, Hopkinton, Narragansett, New Shoreham, North Kingstown, Richmond, South Kingstown and Westerly.

Not affiliated with, endorsed by or run by any town, school district or the State of Rhode Island. No state or town seals are used.

## Product direction

Follow the [PRD](South%20County%20Agenda%20PRD.md), [current gates](TASKS.md) and [source audit](docs/sources.md). The site and this repository are both public. The nine-town weekly service and the council pages under `/council/` are both live. Phases 2–4 can be built, tested and merged now. Email and later phases follow the release rules in TASKS.md.

## Existing weekly implementation

1. **List the week's meetings** from the Rhode Island Secretary of State's Open Meetings portal, where every public body must post its notice. Filter to the nine towns and their school, fire and library boards.
2. **Pull each agenda** from the town's own system:
   - ClerkBase (HTML agendas): South Kingstown, Narragansett, Westerly, Richmond, Exeter, New Shoreham
   - CivicPlus Agenda Center (RSS feed): North Kingstown
   - IQM2 meeting portal (RSS feed): Charlestown
   - Town website PDFs: Hopkinton
3. **Summarize** each agenda in plain English, flag the items worth watching, and link every summary to the official agenda.
4. **Publish** the static page and send the Saturday email.

## Status

- `index.html` is the first preview, built by hand from the real agendas for December 14 to 18, 2026.
- Weekly listings, agenda extraction and summaries are available. [Read the latest issue](https://southcountyagenda.org/).

## Run the weekly list

From the repository root with uv and Python 3.12, run `uv sync --locked`
then `uv run python -m sca`. The default is next Monday through Sunday
in Rhode Island. Use `--week 2026-12-14` to select a Monday explicitly.
The state list is for upcoming meetings only. Replaying a past week needs
its saved raw files.

Each folder under `data/` uses the Monday date. Successful HTML responses
are reused from `raw/`. Move that directory aside to refresh the snapshot.
`meetings.json` preserves separate state filings, uses local 24-hour times
and UTC fetch timestamps, and links to the dashboard in `source`.
The date click requests `ViewMeetingDetailByID` using the meeting ID.
The first agenda filing in the returned panel is the newest. Its
`DownloadMeetingFiles` path supplies the agenda link. New rows start with null text.
Inspect `failures.json` on a nonzero exit. A failed detail request leaves
the listing in place. A failed list request preserves any previous list.

Town names and state entity IDs in `config/towns.yaml` control coverage.
Review new village and regional bodies when updating this mapping.
Run `uv run pytest`, `uv run ruff check .` and `uv run ruff format --check .`
locally. Tests use saved portal excerpts and mock HTTP responses.

## Extract agendas

After collecting the list, run `uv run python -m sca --agendas` with the same
optional `--week YYYY-MM-DD`. The command processes an existing week and
writes `agenda_text` in `meetings.json`. The state `agenda_url` is preserved.
`agendas.json` records the actual text source, rejected candidates, failures
and exact duplicate text for the same body and start time. Both state
records survive a duplicate. A nonzero exit means some rows still need review.

ClerkBase council folders are matched by date and start time. Stale folders,
non-council bodies and unmatched town listings fall back to the state PDF.
North Kingstown RSS IDs are matched to dated Agenda Center links. Hopkinton
uses town PDFs and excludes full packets. Charlestown uses the IQM2 calendar.
Agenda downloads are cached under `raw/` by SHA-256 of the URL. Moving the
cache aside will force fresh requests, including for previously failed parses.

PDF extraction uses the embedded text layer. It retries overprinted text
in content order. Image-only pages in state filings trigger local Tesseract
OCR by default (or macOS Apple Vision via `SCA_OCR_BACKEND=vision|auto`;
see [docs/ocr-benchmark.md](docs/ocr-benchmark.md)). Each page must yield
readable text and the header date and time must match the listing. Missing
OCR, low confidence and date conflicts leave the official link in place and
produce a warning.

On refresh, the weekly pipeline reuses a verified transcription only if
the downloaded PDF bytes, filing and agenda URLs, town, body, date, time and
saved text still match its saved OCR key. A changed scan requires another
review even if the extracted words match. Bump the key version in `scan_key`
when changing OCR acceptance rules.
Extraction alone does not generate summaries.

## Build and review summaries

Run `uv run python -m sca --summaries --week 2026-12-14` after extraction.
This works offline. The workflow makes no calls to paid AI services. Draft
new summaries by hand or in your existing coding assistant session using
`PROMPT` in `src/sca/summaries.py` and the saved agenda text.

In `summaries.json`, `meetings` is keyed by the state MeetingID. Edit
`bullets`, `flags` and `evidence` together. Each bullet needs a verbatim
excerpt from the agenda in the same position. A matching excerpt checks
provenance, not the accuracy of every claim. Check drafts against the linked
agenda before publication. To replace a draft, supply a new entry with just the three arrays and rerun
the summary command.

Only `ready` entries are eligible for the digest. Changed agendas retain their
old draft under `review`. A missing text layer or date conflict can leave an
entry `unavailable`. These cases produce a nonzero exit after saving the week.
Identical text for the same town, body, date and time gets one summary and
a separate `duplicate_of` pointer.

Scores add 5 for major projects, 4 for public hearings, 3 each for contracts,
budgets and zoning, and 1 each for money and votes. The first four qualifying
meetings by score (minimum 3, one per town, ties in listing order) supply
`worth_watching`. Each ID links to its lead bullet and agenda. Town intros
default to the top local bullet. Edit intros and the shortlist directly.
The builder preserves these edits while meeting fingerprints, statuses
and scores remain unchanged.

The December 14 sample was drafted from saved text without a live API call.
Spot checks included the Quonset advisory opinion, the distinction between
a hearing and scheduling one in Charlestown, the South Kingstown school
change orders, the two Westerly council sessions and Hopkinton’s zoning request.

## Build the static site

Run `uv run python -m sca --site` from the repository root. Open
`site/index.html` locally. The original root preview stays separate.
The builder uses the newest saved digest for the home page and creates
`site/archive/YYYY-MM-DD/index.html` for every saved issue, including the
newest one. It reads all weeks with a summaries file, regardless of
`--week`. No network requests are needed to generate the files.

The board links to the meeting details, where readers can open the filed
agenda. Unverified notices retain their links without draft text. Duplicate
filings share one listing. A changed agenda with an outdated summary stops
the build so the summary review step can run again.

The RSS feed at `site/feed.xml` contains one entry per week. Canonical URLs
and feed links default to `https://southcountyagenda.org/`.
Use `--site --base-url https://example.org/path/` to build for another
address. This only writes files. Publishing and email signup are separate steps.

## Scheduled run monitoring

GitHub can start scheduled jobs many hours late or skip them. The Scheduled
pipeline monitor runs hourly and after each CI, weekly or council run on main,
so it does not depend on the schedule alone. If no council run, Saturday build
or daily refresh has appeared 30 minutes after its Eastern start time, the next
check starts one. A missed Saturday build can start until Sunday night, and a
missed refresh only that day. It never retries a failed run. Between events, a
check can still be late.

The monitor checks GitHub Actions history on main.
It allows three hours from each Eastern start time for a scheduled run to
finish. It checks the latest due morning, noon and evening council runs, Saturday
build, Sunday–Friday refresh and Sunday email check separately. A late or
manual council run counts because every council run does the same work.
A weekly run counts when its name shows the same mode, however it started.
Manual email dispatches do not count. Any automatic email run that
Sunday counts. The Sunday check permits disabled delivery. When
enabled, it requires a send or an existing send recorded for the edition.

One bot issue tracks missed, stalled, failed or incomplete runs and closes
when all six schedules are healthy. Source warnings remain separate.
The monitor never sends mail or starts an email job. It cannot detect an outage
of GitHub Actions itself or monitor external subscription tasks. Update
scripts/schedule-monitor.cjs when changing cron times or required step names.

## Sunday email

The **Sunday email digest** workflow runs at 8:15 a.m. Eastern and after each
successful Weekly digest run on main. It sends automatically only on Sunday
from 6 a.m. to 8 p.m., so a late schedule cannot send at the wrong time.
`content.digest` is on in `config/pilot.yaml`, so delivery starts by itself once
the [accuracy gate](docs/content-roadmap.md) passes. Until then it stays off. Run
`uv run python -m sca.accuracy enabled digest` to check.

Each Sunday refresh builds the edition from the pages in that site build:
council meetings, hearings, picked meetings and reviewed previews for the
coming week, open bids and comment deadlines, and recaps that no earlier
edition carried. With delivery off, it builds in a temporary folder, simulates
the send and reports the counts in the run summary. With delivery on, it
saves `pilot/digest/<date>/`, publishes `/digest/<date>/` and shows the signup
link. Later site builds keep past editions but drop copy that its linked page
no longer shows. A failed edition adds a warning and never holds back the site.

Delivery checks that the edition's page is live. Before sending, the job creates the Git tag `sunday-digest-<date>`. GitHub
allows that tag once, so later runs skip the edition even if the send ledger
never reached main. Nothing removes a tag automatically, including after a
rejected send. Delete one only after confirming in Buttondown that the
edition was not sent.

## Saturday publishing

The repository runs **Weekly digest** at 8:17 a.m. Rhode Island
time each Saturday. GitHub Actions may start a scheduled job late.
From Actions → Weekly digest → Run workflow on main, choose one mode.

- `test` uses saved data to build a downloadable public-site artifact. It skips
  collection, commits, deployment and issue creation.
- `weekly` fetches the next Monday through Sunday, extracts agendas and checks
  saved summaries. New meetings appear with agenda links pending editorial
  review. The workflow commits only the weekly JSON files and publishes a
  fresh site from the runner's temporary directory.
- `refresh` runs Sunday through Friday at 6:41 a.m. Eastern. It queues
  [midweek previews](docs/midweek.md) for new and revised upcoming filings.
  If the Saturday build failed, the next refresh collects the missing week. On
  Sunday that is the coming week. The state lists only upcoming meetings, so a
  week recovered after it began carries a note that earlier ones may be missing.
  A week under way with no meetings left still publishes, unless the state list
  had errors. A Sunday recovery holds that day's email edition until its first previews merge.
- `publish_saved` rebuilds the latest saved issue and archives without
  fetching or committing data. It also runs by itself when a merge to `main`
  changes `pilot/reviews.json`, `pilot/recaps.json`,
  `pilot/corrections.json` or a week's `summaries.json`, so a reviewed preview
  or recap does not wait for the next scheduled run. Merges made by the workflows themselves do not start it.

The council and weekly workflows each maintain separate bot issues for
workflow failures and source or coverage problems. A repeat updates the open
issue. A successful run clears the failure ticket, and a clean source report
clears the coverage ticket. A failed build cannot clear a source warning.
During refresh, queued midweek drafts appear in the run summary without
triggering an alert. Source and validation errors still count.

Check the run summary and the week's
`failures.json`, `agendas.json` and `summaries.json`. An empty collection
stops the run before deployment. The tracked site is a sample snapshot.
Only newly rendered public files are uploaded to Cloudflare.

Use a Cloudflare Pages Direct Upload project with production branch
`main`. Configure GitHub Actions repository secrets `CLOUDFLARE_ACCOUNT_ID`
and `CLOUDFLARE_API_TOKEN` (Cloudflare Pages Edit for this account only).
The default project is `southcounty-agenda`. For another project or a custom
domain set the Actions variables `CLOUDFLARE_PROJECT` and `SITE_URL` to the
project name and the full public base URL respectively.

### Protected main

Weekly data, council state and the Sunday send ledger use short-lived
`automation/<run>-<attempt>` branches. Each job stages its own files and
squash-merges a PR pinned to the generated commit before continuing.
Unchanged runs skip the PR. Keep the repository Actions setting **Allow
GitHub Actions to create and approve pull requests** enabled. The workflows
never approve reviews. They use the built-in token with contents and pull
request write access. No branch protection bypass is needed.

If merging fails, inspect the PR linked in the run summary before retrying.
For delivery failures, verify Buttondown and reconcile the ledger first.
Do not resend an uncertain edition.

## Council pipeline

There is no launch gate. Each council or board preview publishes once it passes independent scoring by Astra, Neon and Fable. It needs a median of at least 8/10, no score below 7 and no editorial violation found by two or more reviewers. One reviewer's lone objection lowers its score without blocking. A failure affects only that preview.

Run `uv run python -m sca.daily audit` to recompute approvals from
saved ballots and compare them with the saved status. The qualified count
tracks distinct council and board filings that have ever passed, including
backfills. At build time,
each preview also needs matching approval for its current filing, time,
source version, drafter and exact text. A correction leaves other pages up.

The council pipeline writes JSON under `pilot/`. The weekly workflow builds
the site from it, including `/council/`. To publish saved data by hand, run
that workflow on `main` with `publish_saved`.

`uv run python -m sca.daily run` runs at 7:13, 12:13 and 19:13 Eastern in GitHub
Actions. For Charlestown, North Kingstown and Westerly it reads the town's
own agenda index for the next 21 days, downloads each council document with
robots checks, rate limits and conditional requests, hashes the bytes, and
requires exactly one matching state filing. A new hash is extracted once to
`pilot/text/<sha256>.json`, with OCR for scans, and split into agenda items.
An unchanged hash is skipped. A changed hash marks the document revised and
drops its preview. A filing titled as a yearly meeting schedule is not kept, even
when the state does not mark it as one.

School, planning and zoning previews in North Kingstown, Narragansett
and South Kingstown use the same pipeline. See [board sources](docs/sources.md)
and the per-town `coverage` switches in `config/pilot.yaml`.

Drafts are never written by a paid API. Documents that need one are listed
in `pilot/queue.json`. A scheduled agent on an existing subscription follows
[docs/drafting.md](docs/drafting.md) (and [docs/mac-studio-runner.md](docs/mac-studio-runner.md)
when running locally via `uv run python -m sca.runner`) and saves `pilot/drafts/<sha256>.json`.
`uv run python -m sca.daily screen` then checks each draft against its exact
document version, with no requests. A rejected draft is retried up to three
times, then the document stays source only. `config/pilot.yaml` holds the
local names, allowed tags and the per-town and per-content switches.

`pilot/status.json` records each run: town health, alerts, warnings, counts,
latency, review time and the approved count. A failed source, a failed state
listing or a town with no new council document for 14 days opens an
issue. `pilot/REVIEW.md` lists previews awaiting review. The owner reviews
nothing. The [review panel](docs/reviewing.md) returns independent ballots.
`pilot/reviews.json` keeps the scores and findings for each completed round.
Incomplete rounds stay pending. Rejected versions return to the drafter.

`sca.pilot` and `pilot/2026-12-14/` are the earlier one-week replay, kept
as regression fixtures. They do not count toward the gate.

The screening rules are conservative heuristics. They cannot establish
whether a named person is a private resident, or whether an excerpt supports
the whole sentence. The panel checks both. Readers can report errors on meeting pages.
See TASKS.md.

### Public weekly meeting data

`/meetings.json` mirrors the latest edition. Each Monday's edition also has
`/archive/YYYY-MM-DD/meetings.json`. The object contains `week` (Monday)
and `meetings` in listing order. Each row includes the state filing `id`,
`town`, `body`, Eastern ISO 8601 `start` with offset, `location`, `status`
(scheduled or cancelled, as the state notice gives it), `date_conflict`,
`annual_calendar`, `caution`, published `lead`, state `source`, `agenda`,
public `url`, and `verified_at` (last successful notice check). Unknown values
are null. Joint sessions list additional IDs, bodies and sources in
`joint_filings`.

Towns also file yearly meeting schedules as if they were meetings, often dated
January 1. The weekly list, calendars, preview queue and 30-day list leave out a
filing whose document is titled as a yearly schedule and does not open with the
listed date. They also leave out one the state marks as an annual calendar when
no agenda could be read. `agendas.json` keeps these with `schedule: true`, and the
weekly page gives their number. Weeks collected before this rule are unchanged.

`date_conflict` is true when the posted document shows a different date than
the state notice. `annual_calendar` repeats the state's own mark for a yearly
list of regular meetings, which the state says is not a 48-hour meeting
posting (R.I. Gen. Laws § 42-46-6(a)). `caution` is the sentence shown to
readers, or null. It is set for a date conflict, and for an annual calendar
whose document could not be read as an agenda for the listed date. A row with
a caution keeps the notice's date and `status`, and `agenda` still links the
posted document, whatever it is. Pages call that document a "posted schedule"
or "posted document" instead of an agenda, calendars mark the meeting
tentative and structured data gives it no event status. Filings in the 30-day
list get the same date check. Annual calendars beyond the current week are
left out of that list.
Consult the state notice before attending.
