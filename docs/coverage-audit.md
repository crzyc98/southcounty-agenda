# Private archive coverage audit (#306)

Run `uv run python -m sca.coverage_audit` on the Studio to rebuild
`~/South County Agenda Archive/coverage.json` offline. This reads the two
state plans, the saved filing records, snapshots and original objects.
It neither updates the public site nor changes the collection queues.

The collection window starts December 24, 2021 and ends December 24, 2026.
Both boundary years are partial. Each state entity is counted once per year.
Shared school committees retain their member towns. Filing IDs deduplicate
overlapping searches. Conflicting dates or entity IDs stop the audit.

- A null observed group has no listing evidence. Processing means some
  filings are still queued. Processed means a record exists for each filing,
  including records with source errors. None proves complete coverage.
- Observed session slots group noncancelled notices by entity, date and
  local time. Two filings at the same time might be separate sessions.
  No slot proves the meeting took place. Calendars and unknown types are
  excluded. Cancellations may also be notices.
- Document counts cover current readable files whose hashes match. Revisions
  count distinct additional document hashes observed per filing and kind.
  Earlier versions that were never downloaded remain unknown. Missing
  minutes means no saved link for an active notice, not a failure to file.
- The dashboard limit flag identifies council lists that hit 100 rows before
  date-range discovery. The expected session count stays unknown.
- North Kingstown Agenda Center and state dates are compared per board and
  saved window. Differences are leads for reconciliation. Multiple sessions,
  cancellations and calendars may share a date. Never add the two counts.

Use the report to assess evidence availability. Do not score towns from
these counts or assume empty coverage implies inactivity.

The report includes unmatched board searches even when there is no state
entity to group. Multiple notices at one entity, date and time count as
one observed slot and are flagged for ambiguity. The dashboard cap flag
records potential truncation in the initial source even if later searches
recovered additional filings.
