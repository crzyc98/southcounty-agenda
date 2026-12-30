# Public meeting history

The Studio runs `uv run python -m sca.public_history` from an up-to-date
main checkout. This reads the state-history archive and writes only
`data/history.json`. The compact rows contain listing date, time, entity
and filing IDs, status and official document paths. Board metadata maps
shared schools to their member towns. State listings can precede download
verification. Original documents, raw pages, text, corrections, feedback
and private reports must never be staged.

Only publish the generated file after tests pass and the filing count
has not regressed unexpectedly. A data-only pull request merged into main
triggers the saved weekly build. The homepage, town, archive and weekly
search pages link to the static /history/ page. Its filters run locally
and cover metadata and independently checked recap text. A filing is not evidence of
attendance, a decision or complete coverage.

## Private summary queue

Run `uv run python -m sca.history_queue` on the Studio. Redirect stdout
to a private file outside the checkout. The report groups filings by body
and year. Each eligible filing has two slots, agenda and minutes. A gap
means no verified link yet. It does not prove the document is unavailable.
Annual calendars and canceled notices have no slots. Rebuild after source
updates and discard obsolete keys. Check the draft flag on every run,
even if the bytes are unchanged. Jobs still require text extraction and
claim verification before publication.

## Private text extraction

Run `uv run python -m sca.history_text --limit 20` to process up to 20
new verified objects. Each run reads the current queue. The private
`state-history/summary-text-v1` directory holds one JSON file per SHA-256.
Use only entries matching a current job. Multiple filings may share bytes.
Keep draft status and filing identity from the current queue.

PDF citations use one-based page numbers. Sparse pages use local Tesseract
with confidence checks. DOCX citations count body paragraphs in XML order,
including blank paragraphs. Headers and embedded images are outside this
pass. A hold replaces the entire extraction if any page fails. Use
`--retry` to include holds after resolving parser or OCR problems.
Extraction alone does not verify meeting identity or authorize publication.

## Private motion highlights

Run `uv run python -m sca.history_drafts` with output redirected outside
the checkout. This pilot handles selected Narragansett Town Council PDF
motions only. It requires matching header dates and pairs same-page motion
text with an explicit result and vote. Missing outcomes imply no conclusion.
Rebuild from current jobs after any source change. These provisional extracts
still need independent verification, privacy review and editorial checks.

## Local rewrite pilot

Rewrites use the Mac's shared model server, described in
[local triage](local-mlx-triage.md), and its default model. Requests stay on
this Mac. A failed or cut-off reply stops the run, and drafts already
cached are kept.

From the checkout, pass a private JSON array produced by
`python -m sca.history_drafts` to
`uv run python scripts/local_history_ai.py INPUT --limit 50`.
Redirect JSON lines to a new private file outside Git with umask 077.
Each line retains the original text, evidence keys, page, vote and OCR
status. Only the item text and kind go to the model. Flags identify
some numerical and action discrepancies. An empty flag list does not
establish factual accuracy. Never feed this output directly to publishing.

### Nightly private processing on the Studio

The user LaunchAgent `org.southcountyagenda.private-drafts` runs
`.venv/bin/python scripts/history_nightly.py` at 03:10 local time while
logged in. Keep this checkout and its virtual environment available.
Each run processes up to 120 new documents across the archive with three extraction workers, checks up to 160 written council highlights and drafts 160 new
Narragansett motion rewrites. A nonblocking lock prevents overlapping runs.
Extraction, motion matching and generation time out after 30, 5 and 15
minutes respectively. Logs are under ~/.sca/local-ai/nightly*.log.

The private archive's nightly/review.jsonl is the last successful snapshot.
Check the log for failures before relying on it. Only current matches are
included when rebuilding. Cache keys include the full cited row, prompt
and model revision, so changing `REVISION` in `scripts/local_history_ai.py`
redoes every draft over the next runs and keeps the old ones in the cache.
Flags are recalculated on reuse. Display review_text for internal review,
which falls back to the source when flagged.
No record is cleared for public release. Stop the schedule with
`launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/org.southcountyagenda.private-drafts.plist`.
Move the plist outside LaunchAgents to keep it disabled after login.

North Kingstown Town Council (entity 2296) also participates in nightly
drafting. Its PDFs use tighter word spacing. Agenda topics are separate
from recorded actions. Only uniquely located typed minutes passages with
explicit votes qualify. Consent decisions retain a separate vote page.
The history page links by filing ID to council coverage included in the
same build. Private drafts never supply these links or their content.

### Incremental publication

Saved weekly builds project verified council recaps into the archive by
filing ID, body and date. Choose Reviewed recap or search for words in
the public summaries. The original minutes label and source link travel
with each recap. Rebuilding removes a recap when its public checks fail.
The Studio review files are never inputs to the public build.

## Historical North Kingstown reviews

At 03:10 the Studio prioritizes final North Kingstown minutes. A failed
full-document OCR pass can still supply complete typed passages. OCR pages
cannot support a decision or consent vote. The existing minutes parser checks
the format. Up to six eligible items per meeting qualify. These are selected
highlights. Some meetings have no eligible typed action.

Gemini writes each summary from the minutes and the local model checks it, so
no model checks its own work. These roles apply only to archive highlights.
Current recaps keep the reviewer named in docs/recaps.md. The private
nightly/north directory holds everything below. Keep all of it private.

At 04:20 the Studio writing task repeats these steps:

1. `python -m sca.history_review` saves the queue to `pending.json` and the
   writing rules to `rules.txt`. Stop if the queue is empty.
2. Give up to 40 tasks and the rules to one read-only `gemini-4-neon` delegate.
   It writes each summary from that task's `evidence` alone. A task with
   `previous` and `problems` is a refused summary. The delegate rewrites it and
   ignores any problem the evidence does not support.
3. Pass its exact array to `python -m sca.history_review --accept` via stdin.
   Each entry is `{"id": "<task id>", "writer": "gemini-4-neon", "summary": "..."}`.
   One wrong entry refuses the whole batch.
4. `python -m sca.history_check` checks new summaries with the shared model
   server on this Mac.

Never write or edit a summary or verdict by hand, and never substitute a
model. If either model is unavailable the queue remains pending. The 03:10 run
also checks anything left over.

The checker lists the outcome and conditions in the minutes and in the summary
separately, and code compares them. The model then compares the two directly,
along with the recorded vote. Any problem refuses the summary. It gets one
rewrite, then stays private. In trials the checker caught every planted error
but missed some vague or incomplete summaries, so a pass is not proof of
accuracy. Changed evidence, source hashes, parser qualification or summaries
require a new check.

Highlights from the earlier process, which a local model drafted and Gemini
reviewed, stay published until a checked replacement exists.
`python -m sca.history_check --published --limit 2000` checks them and saves
the problems it finds to `recheck.json`. It resumes where it stopped and
changes nothing public. `python -m sca.history_check --rewrite` then queues the
highlights in that report for the writing task.

At 05:10 the historical export recomputes eligibility. The optional
`highlights` object in data/history.json contains only filing IDs mapped to
lists of checked summaries, action labels and PDF page numbers. An existing
council recap takes precedence. Never commit packets or model caches.
To pause writing, disable the 04:20 schedule. To withdraw an item, add its
filing ID and exact summary to `withdrawn.json` in the private directory, a
list such as `[["12345", "Budget: it was approved."]]`, and regenerate the
export before publishing the corrected snapshot. Removing a verdict is not
enough, because the next check would replace it.

### Historical Narragansett reviews

Narragansett Town Council (entity 2104) shares the same queue, private
directory and steps. Its archived minutes use three layouts, so
`sca.minutes.narragansett_history` reads them apart from the live parser.
Changing one never requalifies the other. The archive layout has its own
controls and its own entry in pilot/recap-gate.json. After changing that
parser, run `python -m sca.recaps qualify "Historical Narragansett Town
Council"`. This discards every earlier review of its highlights.

An item is used only when it has one motion and one readable result. Amended,
withdrawn, failed and denied motions are left out, as are minutes approvals
and routine tax waivers. A consent item needs a count that matches the motion.
Work sessions and scanned pages usually yield nothing.

### Historical South Kingstown reviews

South Kingstown Town Council (entity 3354) uses the same queue and
steps. `sca.minutes.south_kingstown_history` reads the clerk's "VOTED:" lines
one item at a time. After changing it, run `python -m sca.recaps qualify
"Historical South Kingstown Town Council"`, which discards earlier reviews of
its highlights.

An item needs one decision. A vote that is not unanimous needs every dissent
named. Joint meetings with the School Committee are held, because the minutes
do not always say which body acted. Licenses, appointments, abatements, legal
claims, hearing notices and proclamations are left out.
