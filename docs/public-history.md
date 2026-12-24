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
