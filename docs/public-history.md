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
and cover metadata, not document contents. A filing is not evidence of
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
