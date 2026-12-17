"""Track municipal budgets by dated public version (#41).

Every budget version must carry a dated public source link and an explicit stage
distinguishing proposals from adopted figures. Missing proposals, missing
adopted versions and skipped revision numbers are exposed explicitly.
"""

import re
from datetime import date

from sca.build.site import web_url

FISCAL_YEAR = re.compile(r"^FY20\d{2}$")

PROPOSED_STAGES = ("requested", "proposed", "recommended", "amended")
ADOPTED_STAGES = ("adopted",)
ALL_STAGES = PROPOSED_STAGES + ADOPTED_STAGES

STAGE_RANK = {stage: idx for idx, stage in enumerate(ALL_STAGES)}

STAGE_LABELS = {
    "requested": "Requested (proposal)",
    "proposed": "Proposed",
    "recommended": "Recommended (proposal)",
    "amended": "Amended (proposal)",
    "adopted": "Adopted",
}


def _safe_url(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return web_url(value)
    except ValueError:
        return None


def _valid_date(value):
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def format_usd(amount):
    if amount is None:
        return None
    value = float(amount)
    return f"${value:,.0f}" if value.is_integer() else f"${value:,.2f}"


def collect(records, settings):
    """Validate and group dated budget versions by (town, fiscal_year).

    Rejects undated, unlinked or unrecognized-stage records and tracks them
    under `gaps`. Never treats a proposed figure as adopted.
    """
    enabled_towns = [
        town for town, cfg in settings.get("towns", {}).items() if cfg.get("enabled")
    ]
    grouped = {}
    rejected = 0

    for entry in records or []:
        if not isinstance(entry, dict):
            rejected += 1
            continue
        town = entry.get("town")
        if not settings.get("towns", {}).get(town, {}).get("enabled"):
            continue

        fy = entry.get("fiscal_year")
        stage = entry.get("stage")
        dated = _valid_date(entry.get("dated"))
        source_url = _safe_url(entry.get("source_url"))
        version_id = entry.get("version_id")
        if (
            not isinstance(fy, str)
            or not FISCAL_YEAR.fullmatch(fy)
            or stage not in STAGE_RANK
            or not dated
            or not source_url
            or not isinstance(version_id, str)
            or not version_id.strip()
        ):
            rejected += 1
            continue

        total = entry.get("total_usd")
        if total is not None:
            if (
                isinstance(total, bool)
                or not isinstance(total, int | float)
                or total < 0
            ):
                rejected += 1
                continue
            total = round(float(total), 2)

        revision = entry.get("revision")
        if revision is not None and (
            isinstance(revision, bool) or not isinstance(revision, int) or revision < 1
        ):
            rejected += 1
            continue

        is_adopted = stage in ADOPTED_STAGES
        grouped.setdefault((town, fy), []).append(
            {
                "town": town,
                "fiscal_year": fy,
                "version_id": version_id.strip(),
                "label": (entry.get("label") or STAGE_LABELS[stage]).strip(),
                "stage": stage,
                "stage_label": STAGE_LABELS[stage],
                "is_adopted": is_adopted,
                "figure_status": "adopted" if is_adopted else "proposed",
                "dated": dated,
                "source_url": source_url,
                "total_usd": total,
                "total_display": format_usd(total),
                "revision": revision,
                "sha256": (entry.get("sha256") or "")[:8] or None,
                "notes": (entry.get("notes") or "").strip(),
            }
        )

    cycles = []
    covered_towns = set()
    for (town, fy), versions in sorted(grouped.items()):
        covered_towns.add(town)
        versions.sort(
            key=lambda v: (v["dated"], STAGE_RANK[v["stage"]], v["version_id"])
        )

        proposals = [v for v in versions if not v["is_adopted"]]
        adopted = [v for v in versions if v["is_adopted"]]
        latest_proposal = proposals[-1] if proposals else None
        adopted_version = adopted[-1] if adopted else None

        missing = []
        if not proposals:
            missing.append("No proposed budget version recorded")
        if not adopted:
            missing.append("Adopted budget not recorded yet")

        revisions = sorted(
            {v["revision"] for v in versions if v["revision"] is not None}
        )
        if revisions:
            expected = set(range(1, revisions[-1] + 1))
            skipped = sorted(expected - set(revisions))
            if skipped:
                missing.append(
                    "Missing revision(s): " + ", ".join(str(n) for n in skipped)
                )

        delta_usd = None
        if (
            adopted_version
            and latest_proposal
            and adopted_version["total_usd"] is not None
            and latest_proposal["total_usd"] is not None
        ):
            delta_usd = round(
                adopted_version["total_usd"] - latest_proposal["total_usd"], 2
            )

        cycles.append(
            {
                "town": town,
                "fiscal_year": fy,
                "versions": versions,
                "latest_proposal": latest_proposal,
                "adopted": adopted_version,
                "proposed_total_usd": (
                    latest_proposal["total_usd"] if latest_proposal else None
                ),
                "adopted_total_usd": (
                    adopted_version["total_usd"] if adopted_version else None
                ),
                "delta_usd": delta_usd,
                "missing_versions": missing,
            }
        )

    cycles.sort(key=lambda c: (c["fiscal_year"], c["town"]), reverse=True)
    return {
        "cycles": cycles,
        "gaps": {
            "rejected": rejected,
            "uncovered_enabled_towns": [
                t for t in enabled_towns if t not in covered_towns
            ],
        },
    }
