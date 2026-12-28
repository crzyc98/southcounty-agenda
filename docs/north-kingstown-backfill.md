# North Kingstown historical backfill

Run from the persistent Mac Studio checkout with current pilot queues, away from
the regular publication window. The command is suitable for a nightly 02:15
Eastern task. It does not install a schedule or publish any files.

```sh
uv run --locked python -m sca.backfill
```

The default window is 90 calendar days ending today in Rhode Island. Pass
`--end 2026-12-24` to replay the first window or `--requests 0` to allow
fresh cache hits only. A scheduled retry resumes using the same directory.
The file lock prevents overlapping backfills in this checkout.

The [town Agenda Center](https://www.northkingstownri.gov/AgendaCenter)
lists Town Council (16) and Planning Commission (4). Match the date and
meeting ID from each row to agenda, minutes and packet links. A missing link
means only that the index did not supply that file. It says nothing about
whether the meeting happened, whether a packet was embedded in the agenda,
or whether the clerk filed minutes elsewhere. The inventory covers only
listed meetings. Do not infer a complete calendar or a decision from it.

## Private output

All files stay under the ignored `pilot/raw/history/` directory.

- `manifest.json` lists each board, date, meeting ID, official index, document
  type, URL and retrieval status. Only consume `saved` entries. A partial run
  may leave `pending` or `unrefreshed` entries. A run without an inventory
  preserves the previous manifest.
- `versions.json` records observed content changes per URL, including the local
  observation timestamp, size and SHA-256. The version number is the position
  in that history, starting at one. Pre-pilot revisions are outside this history.
  Original PDFs and DOCX files are in `objects/<sha256>`.
- `last-run.json` reports requests, object and total storage, gaps, document
  counts and pause reason. Source failures exit nonzero. A pause is resumable.

The council HTTP client enforces robots rules, retry delays, conditional
requests and a six-hour cache. Each invocation allows 32 requests by default,
including robots, redirects and retries. A queued live job stops the next
request. A 429, or any error that carries a Retry-After header, pauses the
whole run once the client stops retrying. Later runs make no requests until
the time saved in `backoff.json` passes. The runner reserves 1 GB of free disk space and budgets 1 GB for
the archive including HTTP cache. Keep this pilot to 90 days while evaluating
missing sources and storage.

## First measurement

September 26 through December 24, 2026 yielded six council and eight planning
rows. All 14 agendas were saved (13 PDFs and one DOCX). None of those rows
linked separate minutes or packets, leaving 28 explicit gaps. A second
cache-only pass needed zero requests and added no document versions.

The originals totaled 2,575,666 bytes. Total working storage including cache
and metadata was about 5.7 MB. At the same rate, 730 days would use roughly
21 MB for agendas alone. Measure minutes, packets, historical revisions and
OCR output separately before widening the window.
