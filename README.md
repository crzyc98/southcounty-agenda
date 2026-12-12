# South County Agenda

An unofficial, independent weekly digest of public meeting agendas for the nine towns of Washington County, Rhode Island: Charlestown, Exeter, Hopkinton, Narragansett, New Shoreham, North Kingstown, Richmond, South Kingstown and Westerly.

Not affiliated with, endorsed by or run by any town, school district or the State of Rhode Island. No state or town seals are used.

## How the weekly build works (plan)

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
- Weekly listings and agenda extraction are available. The site is not published yet.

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
in content order and flags unreadable scans and conflicting header dates
for review. These are heuristics. Check the source links before publishing.
No summaries are generated.
