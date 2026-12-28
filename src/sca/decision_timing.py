"""Private #312 case timing from active evidence and independently checked links.

An agenda posting date is never an application filing date. A scheduled
hearing does not establish attendance, a deferral, or a decision. Only
version-specific links in the supplied identity catalog qualify. Do not
derive this catalog from names, addresses, or dates. Links that give one
case different identity URLs are ambiguous and excluded from every rate.
"""

from collections import defaultdict
from datetime import date

from sca.developments import normalize_id

FINAL = {"approval", "denial", "withdrawal"}


def measure(register, links, *, start: date, end: date):
    """Inclusive calendar dates. Count a case once per meeting with a
    verified deferral or final disposition. A case deferred and disposed
    at the same meeting counts once in each of numerator and denominator.
    """
    if start > end:
        raise ValueError("Invalid reporting window")
    groups = defaultdict(list)
    unlinked = 0
    for version in sorted(set(register["current"].values())):
        row = register["versions"][version]
        day = date.fromisoformat(row["meeting_date"])
        if day > end:
            continue
        link = links.get(version, {})
        code = normalize_id(row.get("application_id"))
        if (
            not code
            or link.get("application_id") != code
            or not link.get("issuer")
            or link.get("verified") is not True
            or not link.get("identity_url")
        ):
            unlinked += day >= start
            continue
        key = (row["town"], link["issuer"], code)
        groups[key].append((day, version, row, link))

    deferred, eligible = 0, 0
    cases, ambiguous = [], []
    for (town, issuer, code), entries in sorted(groups.items()):
        entries.sort()
        first = entries[0][0]
        filings = {
            date.fromisoformat(link["application_filed_on"])
            for _, _, _, link in entries
            if link.get("application_filed_on") and link.get("filing_url")
        }
        actions = [
            (day, row)
            for day, _, row, link in entries
            if row["source"] == "minutes"
            and row.get("decision_date") == day.isoformat()
            and (
                row["action"] == "deferral"
                or (row["action"] in FINAL and link.get("final") is True)
            )
        ]
        finals = {
            (day, row["meeting_id"], row["action"])
            for day, row in actions
            if row["action"] in FINAL
        }
        identity = {"town": town, "issuer": issuer, "application_id": code}
        if (
            len({link["identity_url"] for _, _, _, link in entries}) > 1
            or len(filings) > 1
            or any(d > first for d in filings)
            or len(finals) > 1
            or any(day < entries[-1][0] for day, _, _ in finals)
        ):
            ambiguous.append(identity)
            continue
        filed = next(iter(filings), None)
        last, _, outcome = next(iter(finals), (None, None, None))
        if last and last < start:
            continue
        meetings = {r["meeting_id"] for d, r in actions if d >= start}
        delays = {
            r["meeting_id"]
            for d, r in actions
            if d >= start and r["action"] == "deferral"
        }
        hearings = {
            r["meeting_id"]
            for d, _, r, _ in entries
            if d >= start
            and r["source"] == "agenda"
            and r["action"] == "scheduled_hearing"
        }
        deferred += len(delays)
        eligible += len(meetings)
        cases.append(
            {
                **identity,
                "first_observed": first.isoformat(),
                "application_filed_on": filed.isoformat() if filed else None,
                "underway_at_start": (filed or first) < start,
                "status": outcome or "no_verified_disposition",
                "disposition_date": last.isoformat() if last else None,
                "days_from_filing": (last - filed).days if last and filed else None,
                "days_from_first_observation": (last - first).days if last else None,
                "deferral_meetings": len(delays),
                "repeat_scheduled_hearings": max(0, len(hearings) - 1),
                "evidence_versions": [v for _, v, _, _ in entries],
            }
        )
    return {
        "cases": cases,
        "ambiguous": ambiguous,
        "unlinked_rows": unlinked,
        "deferred_case_meetings": deferred,
        "eligible_case_meetings": eligible,
        "deferral_rate": deferred / eligible if eligible else None,
    }
