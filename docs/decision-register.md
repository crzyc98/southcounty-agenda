# Private decision evidence register (#308)

From the project root, run `uv run python -m sca.decision_register`.
The command uses the current complete pilot snapshot and writes
`~/South County Agenda Archive/analytics/decision-register.json` by atomic
replacement. Use `--root` and `--output` for isolated replays. Never point
a partial replay at the live register. Missing entries in a full snapshot
withdraw previous evidence.

The collector reuses the council build in a temporary directory. Only
reviewed agenda summaries and independently verified final minutes that
match the saved minutes source exactly qualify. A filing with an ambiguous
ID is skipped. The register stores no raw text, summaries or names.
The official URL can change in place. Use the document hash to identify
the observed version. The zero-based passage points into the agenda text
items or the saved minutes source passages. It is not a permanent project
ID and does not link a proposal to an outcome.

Each row records the meeting date and scheduled local time separately
from source posting, retrieval and decision fields. Unknown timestamps
remain null. Agenda retrieval uses the observed version timestamp. A
decision date is the meeting date for an approval, deferral or no-objection
action. The actual clock time of a vote is unknown. Discussion and first
readings are retained separately. Agenda headings are conservative hints.
An advertised hearing does not prove it occurred. Applicant withdrawals and denials are distinct from evidence withdrawal.
Only explicit final-minute actions or identical unambiguous statements
in a verified summary and its entire source passage qualify. The existing
recap gate limits which claims can reach the register. Never infer a
disposition from a removal. Printed IDs are candidates only. Multiple IDs
leave the field empty, and issuer and identity checks remain necessary.

Read only `current` IDs through `versions` for metrics. Each change lists
activated and invalidated IDs. Recompute any measure using an invalidated
ID. The register rebuilds its own counts every time evidence changes.
A revised document changes the evidence ID even when the wording remains
unchanged. Withdrawal leaves the old evidence in the private history.
A repeated identical snapshot leaves the file untouched.

The Mac Studio archive audit (#306) covers many unreviewed downloads.
This register covers a much smaller reviewed subset. Absence from this
file cannot establish inactivity. Do not calculate town rates from these
counts without reconciling eligible sessions and gaps against the audit.
No email, upload, public release or scheduled job is enabled here.
