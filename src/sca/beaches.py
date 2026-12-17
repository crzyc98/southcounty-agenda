"""Pilot seasonal beach passes and parking from a structured town source (#43).

Shows published eligibility, fees, season dates and purchase link for one pilot
town. Strictly rejects entries missing an end date (or any required field) and
retires ended seasons automatically at build time and in cached pages.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sca.build.site import web_url

EASTERN = ZoneInfo("America/New_York")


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
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _format_fee(amount):
    value = float(amount)
    return f"${value:,.0f}" if value.is_integer() else f"${value:,.2f}"


def _expires_iso(end_day):
    """Eastern midnight starting the day after `end_day`."""
    next_day = end_day + timedelta(days=1)
    return datetime.combine(next_day, time.min, EASTERN).isoformat()


def collect(records, settings, *, today, pilot_town=None):
    """Validate structured seasonal pass entries and retire ended seasons.

    If `pilot_town` is specified, only entries for that single pilot town are
    included (the rest are ignored). Any entry missing an `end_date` is
    rejected explicitly.
    """
    active = []
    retired = 0
    rejected_missing_end_date = 0
    rejected_invalid = 0
    seen_towns = set()

    for entry in records or []:
        if not isinstance(entry, dict):
            rejected_invalid += 1
            continue
        town = entry.get("town")
        if not settings.get("towns", {}).get(town, {}).get("enabled"):
            continue
        if pilot_town and town != pilot_town:
            continue

        end_day = _valid_date(entry.get("end_date"))
        if end_day is None:
            rejected_missing_end_date += 1
            continue

        start_day = _valid_date(entry.get("start_date"))
        name = entry.get("name")
        facility = entry.get("facility")
        eligibility = entry.get("eligibility")
        fee = entry.get("fee_usd")
        purchase_url = _safe_url(entry.get("purchase_url"))
        source_url = _safe_url(entry.get("source_url") or entry.get("purchase_url"))
        if (
            start_day is None
            or end_day < start_day
            or not isinstance(name, str)
            or not name.strip()
            or not isinstance(facility, str)
            or not facility.strip()
            or not isinstance(eligibility, str)
            or not eligibility.strip()
            or isinstance(fee, bool)
            or not isinstance(fee, int | float)
            or fee < 0
            or not purchase_url
            or not source_url
        ):
            rejected_invalid += 1
            continue

        seen_towns.add(town)
        if today > end_day:
            retired += 1
            continue

        active.append(
            {
                "town": town,
                "facility": facility.strip(),
                "name": name.strip(),
                "eligibility": eligibility.strip(),
                "fee_usd": round(float(fee), 2),
                "fee_display": _format_fee(fee),
                "start_date": start_day.isoformat(),
                "end_date": end_day.isoformat(),
                "expires": _expires_iso(end_day),
                "purchase_url": purchase_url,
                "source_url": source_url,
                "notes": (entry.get("notes") or "").strip(),
            }
        )

    active.sort(key=lambda r: (r["town"], r["facility"], r["name"], r["fee_usd"]))
    return {
        "pilot_town": pilot_town
        or (next(iter(seen_towns)) if len(seen_towns) == 1 else None),
        "passes": active,
        "retired": retired,
        "gaps": {
            "rejected_missing_end_date": rejected_missing_end_date,
            "rejected_invalid": rejected_invalid,
        },
    }
