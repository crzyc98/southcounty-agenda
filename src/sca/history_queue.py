"""Audit private historical sources without publishing document metadata."""

import json
from collections import Counter, defaultdict

from sca.public_history import ROOT, export


def audit(root=ROOT, *, records=None):
    # Use the same snapshot for link verification and job identities.
    if records is None:
        records = json.loads((root / "records.json").read_text())
    history = export(root, records=records)
    groups = defaultdict(Counter)
    jobs = []
    gaps = []
    for day, _, entity, fid, status, agenda, minutes in history["rows"]:
        counts = groups[entity, day[:4]]
        counts["filings"] += 1
        if status in ("Canceled", "Annual calendar"):
            counts[status] += 1
            continue
        for kind, link in (("agenda", agenda), ("minutes", minutes)):
            if not link:
                counts[f"unverified_{kind}"] += 1
                gaps.append({"filing": fid, "kind": kind})
                continue
            digest = records[fid][kind]["sha256"]
            draft = kind == "minutes" and status == "Draft minutes"
            counts["draft_minutes" if draft else kind] += 1
            jobs.append(
                {
                    "key": f"{fid}:{kind}:{digest}",
                    "filing": fid,
                    "entity": entity,
                    "kind": kind,
                    "sha256": digest,
                    "draft": draft,
                }
            )
    coverage = [
        {
            "entity": entity,
            "body": history["bodies"][entity][0],
            "year": year,
            "counts": counts,
        }
        for (entity, year), counts in sorted(groups.items())
    ]
    return {"coverage": coverage, "jobs": jobs, "gaps": gaps}


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))
