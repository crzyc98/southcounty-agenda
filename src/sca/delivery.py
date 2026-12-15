"""Automated Buttondown Sunday digest delivery with duplicate-send protection (#35).

Reader email addresses stay with Buttondown; nothing stores subscriber addresses
in this repository. Credentials live only in encrypted scheduler secrets.
"""

import argparse
import json
import os
import subprocess
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

import httpx
import yaml

from sca import accuracy

EASTERN = ZoneInfo("America/New_York")
API_BASE = "https://api.buttondown.com/v1"
PROVIDER = "buttondown"
SUBSCRIBE_URL = "https://buttondown.com/southcountyagenda"
UNSUBSCRIBE_URL = "https://buttondown.com/southcountyagenda/unsubscribe"
MONTHLY_BUDGET_USD = 30.0
MAX_EDITION_AGE = timedelta(hours=24)
LEDGER_PATH = Path("pilot/digest/sends.json")

# Buttondown public pricing tiers (max active subscribers, monthly USD).
# Custom sending domain and full API access are included on all tiers.
BUTTONDOWN_TIERS = (
    (100, 0.0),
    (1000, 9.0),
    (5000, 29.0),
)


def monthly_cost_usd(subscribers):
    """Return estimated monthly USD for Buttondown, or None above supported tiers."""
    if (
        not isinstance(subscribers, int)
        or isinstance(subscribers, bool)
        or subscribers < 0
    ):
        raise ValueError("Subscriber count must be a non-negative integer")
    for cap, price in BUTTONDOWN_TIERS:
        if subscribers <= cap:
            return price
    return None


def within_budget(subscribers, max_monthly_usd=MONTHLY_BUDGET_USD):
    cost = monthly_cost_usd(subscribers)
    return cost is not None and cost <= max_monthly_usd


def is_stale(edition, now, *, max_age=MAX_EDITION_AGE):
    """Return True if an edition is not for today's Sunday or is older than max_age."""
    current = now.astimezone(EASTERN)
    try:
        edition_day = date.fromisoformat(str(edition["date"]))
    except (KeyError, TypeError, ValueError):
        return True
    if edition_day.weekday() != 6 or edition_day != current.date():
        return True
    built_raw = edition.get("built_at")
    if built_raw:
        try:
            built = datetime.fromisoformat(str(built_raw))
        except ValueError:
            return True
        if built.tzinfo is None:
            return True
        age = current - built.astimezone(EASTERN)
        if age < timedelta(0) or age > max_age:
            return True
    return False


def validate_subscribe_urls(subscribe_url, unsubscribe_url):
    """Ensure signup and unsubscribe links point to the HTTPS provider host."""
    for label, url in (("subscribe", subscribe_url), ("unsubscribe", unsubscribe_url)):
        parsed = urlsplit(str(url or ""))
        if (
            parsed.scheme != "https"
            or parsed.hostname != "buttondown.com"
            or not parsed.path.strip("/")
        ):
            raise ValueError(f"Invalid {label} URL")
    return subscribe_url, unsubscribe_url


def load_ledger(path):
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise TypeError("Send ledger must be a JSON object")
    return data


def save_ledger(path, ledger):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
    temp.replace(path)


def claim_send(edition_date):
    """Create one Git tag per edition, which GitHub allows only once.

    The ledger reaches main after the send, so a failed commit would otherwise
    leave the next run free to send again.
    """
    result = subprocess.run(
        [
            "gh",
            "api",
            f"repos/{os.environ['GITHUB_REPOSITORY']}/git/refs",
            "-f",
            f"ref=refs/tags/sunday-digest-{edition_date}",
            "-f",
            f"sha={os.environ['GITHUB_SHA']}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return True
    if "Reference already exists" in result.stdout + result.stderr:
        return False
    raise RuntimeError("Could not claim the Sunday send")


def _headers(api_key, *, idempotency_key=None):
    headers = {
        "Authorization": f"Token {api_key}",
        "Accept": "application/json",
    }
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def subscriber_count(client, api_key):
    """Read active subscriber count from Buttondown without retaining any addresses."""
    response = client.get(
        f"{API_BASE}/subscribers",
        params={"type": "regular"},
        headers=_headers(api_key),
    )
    response.raise_for_status()
    payload = response.json()
    count = payload.get("count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise ValueError("Missing subscriber count from provider")
    return count


def subscribe(client, api_key, email_address):
    """Delegate subscriber signup to Buttondown (never stored locally)."""
    response = client.post(
        f"{API_BASE}/subscribers",
        headers=_headers(api_key),
        json={"email_address": email_address},
    )
    response.raise_for_status()
    data = response.json()
    return {"id": data.get("id"), "type": data.get("type")}


def unsubscribe(client, api_key, email_address):
    """Delegate unsubscribe to Buttondown so the address is suppressed at the provider."""
    encoded = quote(email_address, safe="")
    response = client.patch(
        f"{API_BASE}/subscribers/{encoded}",
        headers=_headers(api_key),
        json={"type": "unsubscribed"},
    )
    response.raise_for_status()
    data = response.json()
    return {"id": data.get("id"), "type": data.get("type")}


def deliver(
    edition,
    email_html,
    *,
    ledger_path=LEDGER_PATH,
    api_key=None,
    client=None,
    now=None,
    max_monthly_usd=MONTHLY_BUDGET_USD,
    enabled=False,
    simulate=False,
    claim=None,
):
    """Send one Sunday edition via Buttondown with staleness, budget and resend guards.

    Never retries an edition marked attempting or uncertain in the ledger.
    `claim` must return True before anything is sent. Nothing releases a claim.
    """
    current = (now or datetime.now(EASTERN)).astimezone(EASTERN)
    if not enabled and not simulate:
        return {"status": "skipped_disabled"}

    if is_stale(edition, current):
        return {"status": "skipped_stale", "date": edition.get("date")}

    subject = " ".join(str(edition.get("subject") or "").split())
    if not subject or not isinstance(email_html, str) or not email_html.strip():
        raise ValueError("Edition requires non-empty subject and HTML body")

    edition_date = edition["date"]
    content_hash = sha256(f"{subject}\n{email_html}".encode()).hexdigest()
    idempotency_key = f"sunday-digest-{edition_date}-{content_hash[:12]}"

    ledger = load_ledger(ledger_path)
    existing = ledger.get(edition_date)
    if isinstance(existing, dict):
        if existing.get("status") == "sent":
            return {
                "status": "skipped_already_sent",
                "date": edition_date,
                "email_id": existing.get("email_id"),
            }
        if existing.get("status") in {"attempting", "uncertain"}:
            return {
                "status": "skipped_uncertain",
                "date": edition_date,
                "idempotency_key": existing.get("idempotency_key"),
            }

    if simulate:
        return {
            "status": "simulated",
            "date": edition_date,
            "subject": subject,
            "idempotency_key": idempotency_key,
            "provider": PROVIDER,
        }

    if not api_key or not str(api_key).strip():
        return {"status": "skipped_missing_credentials", "date": edition_date}

    owns_client = client is None
    http = client or httpx.Client(timeout=30)
    try:
        try:
            count = subscriber_count(http, api_key)
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            return {
                "status": "skipped_budget_check_failed",
                "date": edition_date,
                "error": type(exc).__name__,
            }

        cost = monthly_cost_usd(count)
        if not within_budget(count, max_monthly_usd):
            return {
                "status": "skipped_over_budget",
                "date": edition_date,
                "subscribers": count,
                "estimated_monthly_usd": cost,
                "max_monthly_usd": max_monthly_usd,
            }

        if claim and not claim(edition_date):
            return {"status": "skipped_uncertain", "date": edition_date}

        # Persist attempting state BEFORE issuing the send call so crashes never duplicate.
        ledger[edition_date] = {
            "status": "attempting",
            "provider": PROVIDER,
            "idempotency_key": idempotency_key,
            "attempted_at": current.isoformat(),
            "subscribers": count,
            "estimated_monthly_usd": cost,
        }
        save_ledger(ledger_path, ledger)

        try:
            response = http.post(
                f"{API_BASE}/emails",
                headers=_headers(api_key, idempotency_key=idempotency_key),
                json={
                    "subject": subject,
                    "body": email_html,
                    "status": "about_to_send",
                },
            )
        except (httpx.HTTPError, OSError) as exc:
            # Delivery outcome is unknown; lock this date so no rerun can double-send.
            ledger[edition_date].update(
                status="uncertain",
                error=type(exc).__name__,
            )
            save_ledger(ledger_path, ledger)
            return {
                "status": "uncertain",
                "date": edition_date,
                "idempotency_key": idempotency_key,
                "error": type(exc).__name__,
            }

        if response.status_code in {200, 201}:
            try:
                body = response.json()
                email_id = body["id"]
            except (ValueError, KeyError, TypeError):
                ledger[edition_date].update(
                    status="uncertain",
                    http_status=response.status_code,
                    error="UnparseableProviderResponse",
                )
                save_ledger(ledger_path, ledger)
                return {
                    "status": "uncertain",
                    "date": edition_date,
                    "idempotency_key": idempotency_key,
                }
            ledger[edition_date].update(
                status="sent",
                email_id=str(email_id),
                sent_at=current.isoformat(),
            )
            save_ledger(ledger_path, ledger)
            return {
                "status": "sent",
                "date": edition_date,
                "email_id": str(email_id),
                "subscribers": count,
                "estimated_monthly_usd": cost,
            }

        if response.status_code in {400, 401, 403, 422}:
            ledger[edition_date].update(
                status="rejected",
                http_status=response.status_code,
            )
            save_ledger(ledger_path, ledger)
            return {
                "status": "rejected",
                "date": edition_date,
                "http_status": response.status_code,
            }

        # 5xx or unexpected status: provider may have accepted the send. Never resend.
        ledger[edition_date].update(
            status="uncertain",
            http_status=response.status_code,
        )
        save_ledger(ledger_path, ledger)
        return {
            "status": "uncertain",
            "date": edition_date,
            "http_status": response.status_code,
            "idempotency_key": idempotency_key,
        }
    finally:
        if owns_client:
            http.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edition-dir", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, default=LEDGER_PATH)
    parser.add_argument("--config", type=Path, default=Path("config/pilot.yaml"))
    parser.add_argument("--simulate", action="store_true")
    args = parser.parse_args()

    settings = yaml.safe_load(args.config.read_text())
    email_cfg = settings.get("email", {})
    validate_subscribe_urls(
        email_cfg.get("subscribe_url", SUBSCRIBE_URL),
        email_cfg.get("unsubscribe_url", UNSUBSCRIBE_URL),
    )
    edition = json.loads((args.edition_dir / "edition.json").read_text())
    email_html = (args.edition_dir / "email.html").read_text()
    result = deliver(
        edition,
        email_html,
        ledger_path=args.ledger,
        api_key=os.environ.get("BUTTONDOWN_API_KEY"),
        max_monthly_usd=float(email_cfg.get("max_monthly_usd", MONTHLY_BUDGET_USD)),
        enabled=accuracy.enabled(settings, "digest"),
        simulate=args.simulate,
        claim=claim_send,
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
