# North Kingstown application identifier audit

Run `uv run python -m sca.application_audit` after the private backfill and
index. The December 24 snapshot spans September 26 through December 24, 2026.
All eight saved Planning Commission agendas had searchable native text.
Eight of eight (100%) lacked an explicit application number recognized by
the scan. This is an agenda-level missing rate, not a count of applications.
Case, file and application labels yielded no qualified municipal examples.
The sample cannot establish town numbering conventions or reuse across years.

## One verified external reference

The [December 1 agenda, item 3.e](https://www.northkingstownri.gov/AgendaCenter/ViewFile/Agenda/_12012026-2997#page=2)
and [December 15 agenda, item 3.d](https://www.northkingstownri.gov/AgendaCenter/ViewFile/Agenda/_12152026-3005#page=2)
both list an advisory opinion concerning Energy Facility Siting Board docket
SB-2026-02 on page 2. The issuer, year-bearing identifier and full subject
agree, including both applicants and the proposed 208 MW facility in Quonset
Business Park. These are two agenda listings. Neither proves a hearing took
place, a deferral, a vote or a license decision.

The only recognized external format is SB-YYYY-NN under that named board.
Keep the year. Reject duplicate occurrences in one meeting, missing issuer,
or conflicting subjects, including changed names or capacity. The scan
checks current manifest versions only. It cannot rule out reuse outside
the available records. Similar names, street addresses, plat/lot references
and agenda item numbers never authorize a join.

## Decision

Block municipal timeline rollout. Keep the state docket example private.
The [town's application guide](https://northkingstownri.gov/191/Applications)
directs planning applicants to item attachments in the
[meeting archive](https://www.northkingstownri.gov/505/Live-Streaming-and-Meeting-Archives).
No separate packets or minutes were linked in the Agenda Center sample.
The attachments remain unaudited. Require an issuing authority, stable
identifier and repeatable version matching there before expanding coverage.
