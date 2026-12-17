"""Link beach and shellfishing closures to live state agency status (#44).

Uses only HTTPS government agency status links (.gov). Unavailable, silent,
stale or unrecognized feeds always report status as unknown — never inferring
that a beach or shellfishing area is open from missing notices.
"""

from datetime import datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from sca.build.site import web_url

EASTERN = ZoneInfo("America/New_York")
MAX_AGE_HOURS = 12
CATEGORIES = ("beach", "shellfishing")
CATEGORY_LABELS = {
    "beach": "Beach water quality",
    "shellfishing": "Shellfishing closures",
}
EXPLICIT_STATUS = {
    "closed": "closed",
    "advisory": "closed",
    "open": "open",
}


def agency_url(value):
    """Return `value` only if it is an HTTPS URL on a .gov agency host."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        checked = web_url(value.strip())
    except ValueError:
        return None
    parsed = urlsplit(checked)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or not (host.endswith(".gov") or host == "gov"):
        return None
    return checked


def _parse_stamp(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        stamp = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return stamp.astimezone(EASTERN) if stamp.tzinfo else stamp.replace(tzinfo=EASTERN)


def refresh(sources, get, now):
    """Fetch live agency feeds safely; failures preserve the agency link as unknown."""
    now = now.astimezone(EASTERN)
    results = []
    for spec in sources or []:
        url = agency_url(spec.get("status_url"))
        if not url:
            continue
        feed_url = agency_url(spec.get("feed_url")) if spec.get("feed_url") else None
        entry = {
            "agency": spec.get("agency", ""),
            "category": spec.get("category", ""),
            "status_url": url,
            "checked_at": now.isoformat(),
            "ok": False,
            "areas": [],
        }
        if not feed_url:
            entry["reason"] = "Live status link only — check agency page directly"
            results.append(entry)
            continue
        try:
            payload = get(feed_url)
            if not payload:
                entry["reason"] = "Agency feed returned no data"
            else:
                parser = spec.get("parse")
                areas = parser(payload) if callable(parser) else []
                entry["ok"] = True
                entry["areas"] = list(areas)
        except Exception:  # noqa: BLE001 - isolate agency outages
            entry["reason"] = "Agency feed unavailable"
        results.append(entry)
    return results


def evaluate(sources, *, now, max_age_hours=MAX_AGE_HOURS):
    """Evaluate saved agency checks without ever inferring an area is open."""
    now = now.astimezone(EASTERN)
    cutoff = timedelta(hours=max_age_hours)
    feeds = []
    rejected_non_agency = 0
    unavailable_or_silent = 0

    for raw in sources or []:
        if not isinstance(raw, dict):
            rejected_non_agency += 1
            continue
        url = agency_url(raw.get("status_url"))
        agency = raw.get("agency")
        category = raw.get("category")
        if (
            not url
            or not isinstance(agency, str)
            or not agency.strip()
            or category not in CATEGORIES
        ):
            rejected_non_agency += 1
            continue

        checked = _parse_stamp(raw.get("checked_at"))
        is_ok = bool(raw.get("ok"))
        stale = (
            checked is None
            or (now - checked) > cutoff
            or checked > now + timedelta(minutes=5)
        )
        raw_areas = raw.get("areas") if isinstance(raw.get("areas"), list) else []

        if not is_ok:
            feed_state = "unavailable"
            notice = "Agency feed unavailable. Silence never means open — check the agency status page directly."
            unavailable_or_silent += 1
            areas = [
                {
                    "name": str(a.get("name", "")).strip(),
                    "status": "unknown",
                    "note": "Unavailable — check agency link",
                }
                for a in raw_areas
                if isinstance(a, dict) and str(a.get("name", "")).strip()
            ]
        elif stale:
            feed_state = "stale"
            notice = "Agency status check is stale or undated. Do not assume an area is open — check the agency status page directly."
            unavailable_or_silent += 1
            areas = [
                {
                    "name": str(a.get("name", "")).strip(),
                    "status": "unknown",
                    "note": "Stale — check agency link",
                }
                for a in raw_areas
                if isinstance(a, dict) and str(a.get("name", "")).strip()
            ]
        elif not raw_areas:
            feed_state = "silent"
            notice = "Agency feed reported no area statuses. Silence never means open — check the agency status page directly."
            unavailable_or_silent += 1
            areas = []
        else:
            feed_state = "live"
            notice = ""
            areas = []
            for a in raw_areas:
                if not isinstance(a, dict):
                    continue
                name = str(a.get("name", "")).strip()
                if not name:
                    continue
                raw_status = str(a.get("status", "")).strip().lower()
                # Never infer open from blank or unrecognized status values.
                status = EXPLICIT_STATUS.get(raw_status, "unknown")
                areas.append(
                    {
                        "name": name,
                        "status": status,
                        "note": str(a.get("note", "")).strip(),
                    }
                )
            if not areas:
                feed_state = "silent"
                notice = "Agency feed reported no valid area statuses. Silence never means open — check the agency status page directly."
                unavailable_or_silent += 1

        feeds.append(
            {
                "agency": agency.strip(),
                "category": category,
                "category_label": CATEGORY_LABELS[category],
                "status_url": url,
                "checked": checked.strftime("%Y-%m-%d %H:%M %Z") if checked else None,
                "state": feed_state,
                "notice": notice,
                "areas": areas,
            }
        )

    feeds.sort(key=lambda f: (f["category"], f["agency"]))
    return {
        "feeds": feeds,
        "gaps": {
            "rejected_non_agency": rejected_non_agency,
            "unavailable_or_silent": unavailable_or_silent,
        },
    }
