"""Track development proposals across meetings strictly by stable application ID (#40).

Never merges records by applicant name, project title or street address. Items
missing a stable application identifier, sensitive enforcement/litigation items
and gaps between appearances are surfaced explicitly instead of inferred.
"""

import itertools
import json
import re
from datetime import date

from sca.build.site import web_url
from sca.editorial import BOARD_IDENTIFIER, sensitive_item

# Explicit, structured application/docket identifiers printed on town agendas.
# Requires a board/application prefix and a numeric sequence so ordinary text,
# street numbers and project names are never treated as identifiers.
APP_ID = re.compile(
    r"\b(?:"
    r"(?P<code_prefix>PB|ZBR|ZA|APP|APPL|SUB|DPR|DEV|SP|CUP|VAR)[-\s#]+(?P<code_num>\d{2,4}(?:\s*[-./]\s*\d{1,5})+)"
    r"|(?P<label_kind>Application|Docket|Case|File|Permit)\s*(?:No\.?|Number|#)\s*(?P<label_num>[A-Z]{0,4}(?:\s*-\s*)?\d{2,4}(?:\s*[-./]\s*\d{1,5})*)"
    r")\b",
    re.IGNORECASE,
)

LABEL_PREFIX = {
    "application": "APP",
    "docket": "DOCKET",
    "case": "CASE",
    "file": "FILE",
    "permit": "PERMIT",
}

# Heuristic only for counting omitted development-like items that lack an ID.
DEVELOPMENT_HINT = re.compile(
    r"\b(?:subdivision|major land development|minor land development|"
    r"development plan review|special use permit|dimensional variance|"
    r"comprehensive permit|master plan review|preliminary plan|final plan)\b",
    re.IGNORECASE,
)

STAGES = (
    "pre-application",
    "conceptual",
    "master-plan",
    "preliminary",
    "final",
    "hearing",
    "continued",
    "approved",
    "denied",
    "withdrawn",
    "unknown",
)

STAGE_ORDER = {
    "pre-application": 0,
    "conceptual": 1,
    "master-plan": 2,
    "preliminary": 3,
    "final": 4,
}

LONG_GAP_DAYS = 90


def _format_match(match):
    if match.groupdict().get("code_prefix"):
        prefix = match.group("code_prefix").upper()
        num = re.sub(r"\s*[-./]\s*|\s+", "-", match.group("code_num").upper())
        return f"{prefix}-{num}"
    num = re.sub(r"\s*[-./]\s*|\s+", "-", match.group("label_num").upper())
    if re.match(r"^[A-Z]{2,5}-", num):
        return num
    prefix = LABEL_PREFIX[match.group("label_kind").lower()]
    return f"{prefix}-{num}"


def normalize_id(raw):
    """Canonicalize an explicit application ID, or return None if invalid."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    match = APP_ID.fullmatch(text)
    if not match:
        # Also accept explicit bare code forms like "PB-2026-014" or "ZBR-26-04".
        match = re.fullmatch(
            r"(?P<code_prefix>[A-Z]{2,6})-(?P<code_num>\d{2,4}(?:[-./]\d{1,5})+)",
            text,
            re.IGNORECASE,
        )
    return _format_match(match) if match else None


def extract_id(text):
    """Extract the first stable application ID from agenda item text, or None."""
    if not isinstance(text, str):
        return None
    match = APP_ID.search(text)
    return _format_match(match) if match else None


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


def from_documents(documents, root, settings, meeting_paths=None):
    """Build raw development-appearance records from saved agenda item lists."""
    meeting_paths = meeting_paths or {}
    records = []
    for doc in documents.values():
        town = doc.get("town")
        if not settings.get("towns", {}).get(town, {}).get("enabled"):
            continue
        version = doc.get("sha256")
        if not version:
            continue
        source_path = root / "text" / f"{version}.json"
        if not source_path.exists():
            continue
        try:
            items = json.loads(source_path.read_text()).get("items", [])
        except (OSError, ValueError):
            continue
        for item in items:
            if not isinstance(item, str):
                continue
            app_id = extract_id(item)
            if not app_id and not DEVELOPMENT_HINT.search(item):
                continue
            records.append(
                {
                    "town": town,
                    "body": doc.get("body", ""),
                    "date": doc.get("date"),
                    "url": doc.get("url"),
                    "state_url": (doc.get("state") or {}).get("source"),
                    "meeting_path": meeting_paths.get(doc.get("url")),
                    "application_id": app_id,
                    "item_text": item,
                    "stage": "unknown",
                }
            )
    return records


def collect(records, settings, *, today):
    """Group appearances strictly by (town, stable application ID) and report gaps."""
    grouped = {}
    missing_id = 0
    skipped_sensitive = 0
    skipped_unverified = 0

    for entry in records or []:
        if not isinstance(entry, dict):
            skipped_unverified += 1
            continue
        town = entry.get("town")
        body = entry.get("body") or ""
        if not settings.get("towns", {}).get(town, {}).get("enabled"):
            continue
        raw_item = entry.get("item_text")
        raw_summary = entry.get("summary")
        item_text = raw_item if isinstance(raw_item, str) else ""
        summary_text = raw_summary if isinstance(raw_summary, str) else ""
        if sensitive_item(body, item_text) or sensitive_item(body, summary_text):
            skipped_sensitive += 1
            continue

        day = _valid_date(entry.get("date"))
        url = _safe_url(entry.get("url"))
        if not day or not url or not body:
            skipped_unverified += 1
            continue

        raw_id = entry.get("application_id")
        app_id = (
            normalize_id(raw_id)
            if raw_id
            else extract_id(item_text) or extract_id(summary_text)
        )
        if not app_id:
            missing_id += 1
            continue

        stage = entry.get("stage", "unknown")
        if stage not in STAGES:
            stage = "unknown"

        summary = summary_text.strip()
        if (
            summary
            and not body.endswith(" Town Council")
            and BOARD_IDENTIFIER.search(summary)
        ):
            summary = ""

        recap_url = _safe_url(entry.get("recap_url"))
        state_url = _safe_url(entry.get("state_url"))
        key = (town, app_id)
        grouped.setdefault(key, []).append(
            {
                "town": town,
                "body": body,
                "date": day,
                "url": url,
                "state_url": state_url,
                "meeting_path": entry.get("meeting_path"),
                "stage": stage,
                "recap_url": recap_url,
                "summary": summary,
            }
        )

    today_iso = today.isoformat()
    tracked = []
    for (town, app_id), appearances in sorted(grouped.items()):
        appearances.sort(key=lambda a: (a["date"], a["body"], a["url"]))
        gaps = []

        # Flag past appearances with no verified recap/outcome link.
        past_without_outcome = [
            a["date"]
            for a in appearances
            if a["date"] < today_iso and not a["recap_url"]
        ]
        if past_without_outcome:
            gaps.append(
                f"No verified outcome linked for past meeting(s): {', '.join(past_without_outcome)}"
            )

        # Flag skipped review stages (never infer intermediate approvals).
        ordered_stages = [
            STAGE_ORDER[a["stage"]] for a in appearances if a["stage"] in STAGE_ORDER
        ]
        for prev_rank, next_rank in itertools.pairwise(ordered_stages):
            if next_rank - prev_rank > 1:
                gaps.append("Intermediate review stage not in saved records")
                break
        if all(a["stage"] == "unknown" for a in appearances):
            gaps.append("Stage not recorded in saved agendas")

        # Flag long gaps between consecutive appearances.
        for prev, curr in itertools.pairwise(appearances):
            delta = (
                date.fromisoformat(curr["date"]) - date.fromisoformat(prev["date"])
            ).days
            if delta > LONG_GAP_DAYS:
                gaps.append(
                    f"{delta}-day gap between {prev['date']} and {curr['date']} (interim filings may be missing)"
                )

        tracked.append(
            {
                "town": town,
                "application_id": app_id,
                "appearances": appearances,
                "first_seen": appearances[0]["date"],
                "latest_seen": appearances[-1]["date"],
                "latest_stage": appearances[-1]["stage"],
                "gaps": gaps,
            }
        )

    tracked.sort(
        key=lambda d: (d["latest_seen"], d["town"], d["application_id"]), reverse=True
    )
    return {
        "developments": tracked,
        "gaps": {
            "missing_id": missing_id,
            "skipped_sensitive": skipped_sensitive,
            "skipped_unverified": skipped_unverified,
        },
    }
