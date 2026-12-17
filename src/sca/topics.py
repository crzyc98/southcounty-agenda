"""Build topic index and per-topic views from consistent agenda tags (#39).

Topic pages stay disabled until explicitly switched on after Phase 5 and reader
demand, and they require at least `MIN_MONTHS` distinct calendar months of
consistently tagged, reviewed records before publishing. Every entry links to
its dated meeting record and any coverage gaps are reported explicitly.
"""

from datetime import date

from sca import panel
from sca.build.site import web_url
from sca.editorial import BOARD_IDENTIFIER, sensitive_item

MIN_MONTHS = 3

LABELS = {
    "appointments": "Appointments",
    "budget": "Budget",
    "coastal": "Coastal",
    "environment": "Environment",
    "hearing": "Public hearings",
    "housing": "Housing",
    "licenses": "Licenses",
    "public-safety": "Public safety",
    "roads": "Roads",
    "schools": "Schools",
    "taxes": "Taxes",
    "utilities": "Utilities",
    "zoning": "Zoning",
}


def label(tag):
    return LABELS.get(tag, tag.replace("-", " ").capitalize())


def _month_range(first_ym, last_ym):
    """All YYYY-MM strings from first_ym to last_ym inclusive."""
    fy, fm = map(int, first_ym.split("-"))
    ly, lm = map(int, last_ym.split("-"))
    months = []
    y, m = fy, fm
    while (y, m) <= (ly, lm):
        months.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m = 1
            y += 1
    return months


def _safe_url(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return web_url(value.strip())
    except ValueError:
        return None


def _safe_overview(body, preview):
    lines = preview.get("overview") or []
    if not lines or not isinstance(lines[0], str):
        return ""
    line = lines[0].strip()
    if not line:
        return ""
    if sensitive_item(body, line) or (
        not body.endswith(" Town Council") and BOARD_IDENTIFIER.search(line)
    ):
        return ""
    return line


def _valid_date(value):
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def collect(
    documents,
    reviews,
    settings,
    meeting_paths=None,
    *,
    min_months=MIN_MONTHS,
):
    """Aggregate reviewed, consistently tagged records by topic with explicit gaps.

    `meeting_paths` maps document URL -> relative council page path (e.g.
    `westerly/2026-12-14-1800/`). Entries without a valid dated source URL are
    excluded and counted as gaps.
    """
    vocab = list(settings.get("tags", []))
    allowed = set(vocab)
    enabled_towns = [
        town for town, cfg in settings.get("towns", {}).items() if cfg.get("enabled")
    ]
    disabled_towns = [
        town
        for town, cfg in settings.get("towns", {}).items()
        if not cfg.get("enabled")
    ]
    meeting_paths = meeting_paths or {}

    by_topic = {tag: [] for tag in vocab}
    months = set()
    covered_towns = set()
    untagged_reviewed = 0
    inconsistent_tags = set()
    skipped_unverified = 0
    dates = []

    for doc in documents.values():
        town = doc.get("town")
        if not settings.get("towns", {}).get(town, {}).get("enabled"):
            continue
        preview = doc.get("preview")
        versions = doc.get("versions")
        if (
            doc.get("status") != "reviewed"
            or not preview
            or not versions
            or not doc.get("sha256")
            or preview.get("source_version") != doc["sha256"]
            or versions[-1].get("sha256") != doc["sha256"]
            or not panel.matches(doc, reviews)
        ):
            continue

        day = _valid_date(doc.get("date"))
        source_url = _safe_url(doc.get("url"))
        state_url = _safe_url((doc.get("state") or {}).get("source"))
        if not day or not source_url:
            skipped_unverified += 1
            continue

        raw_tags = preview.get("tags")
        if not isinstance(raw_tags, list):
            untagged_reviewed += 1
            continue

        valid_tags = []
        for tag in raw_tags:
            if not isinstance(tag, str) or tag not in allowed:
                inconsistent_tags.add(str(tag))
            elif tag not in valid_tags:
                valid_tags.append(tag)

        if not valid_tags:
            untagged_reviewed += 1
            continue

        months.add(day[:7])
        dates.append(day)
        covered_towns.add(town)
        body = doc["body"]
        entry = {
            "town": town,
            "body": body,
            "date": day,
            "url": source_url,
            "state_url": state_url,
            "path": meeting_paths.get(doc.get("url")),
            "overview": _safe_overview(body, preview),
            "generated_on": _valid_date(preview.get("generated_on")),
            "version": doc["sha256"][:8],
        }
        for tag in valid_tags:
            by_topic[tag].append(entry)

    months_sorted = sorted(months)
    missing_months = (
        [
            ym
            for ym in _month_range(months_sorted[0], months_sorted[-1])
            if ym not in months
        ]
        if len(months_sorted) >= 2
        else []
    )
    uncovered_enabled_towns = [t for t in enabled_towns if t not in covered_towns]

    topics = []
    for tag in vocab:
        entries = sorted(
            by_topic[tag], key=lambda e: (e["date"], e["town"], e["body"]), reverse=True
        )
        topics.append(
            {
                "slug": tag,
                "label": label(tag),
                "count": len(entries),
                "entries": entries,
                "latest": entries[0]["date"] if entries else None,
                "earliest": entries[-1]["date"] if entries else None,
                "towns": sorted({e["town"] for e in entries}),
            }
        )

    ready = len(months_sorted) >= min_months and not inconsistent_tags
    return {
        "ready": ready,
        "min_months": min_months,
        "months_covered": months_sorted,
        "missing_months": missing_months,
        "coverage_start": min(dates) if dates else None,
        "coverage_end": max(dates) if dates else None,
        "topics": topics,
        "gaps": {
            "insufficient_history": len(months_sorted) < min_months,
            "missing_months": missing_months,
            "untagged_reviewed": untagged_reviewed,
            "inconsistent_tags": sorted(inconsistent_tags),
            "skipped_unverified": skipped_unverified,
            "uncovered_enabled_towns": uncovered_enabled_towns,
            "disabled_towns": disabled_towns,
        },
    }
