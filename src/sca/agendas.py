"""Enrich a saved weekly list without replacing the state's filing links."""

import json
from functools import partial
from hashlib import sha256
from pathlib import Path
from xml.etree.ElementTree import ParseError

import httpx
import yaml

from sca import ocr
from sca.download import download
from sca.extraction import ocr_pdf
from sca.sources import civic, clerk, docx, iqm, pdf


def scan_key(meeting, content, text, *, backend=None):
    """Bind the saved transcription to this filing, exact PDF and OCR policy."""
    context = [
        meeting.get(k) for k in ("source", "agenda_url", "town", "body", "date", "time")
    ]
    return sha256(
        json.dumps(
            [
                ocr.policy_version(ocr.resolve_backend(backend)),
                *context,
                sha256(content).hexdigest(),
                text,
            ]
        ).encode()
    ).hexdigest()


def resolve(meeting, config, get, previous=None):
    previous = previous if previous is not None else meeting.copy()
    meeting.pop("ocr_key", None)
    meeting.pop("schedule", None)
    errors = []
    platform = config["platform"]
    provider = {"ClerkBase": clerk, "CivicPlus": civic, "PDF": civic, "IQM2": iqm}[
        platform
    ]
    try:
        urls = provider.candidates(meeting, config, get)
    except (httpx.HTTPError, ValueError, ParseError) as exc:
        # An unavailable index must not prevent trying the state's copy.
        errors.append({"url": config["agenda_url"], "error": str(exc)})
        urls = []
    attempts = [(platform, url) for url in urls]
    if meeting["agenda_url"]:
        attempts.append(("state", meeting["agenda_url"]))
    for source, url in attempts:
        try:
            content = get(url)
            if source == "ClerkBase" and not content.startswith(b"%PDF"):
                text = clerk.extract(content, meeting)
            elif docx.is_docx(content):
                text = docx.extract(content, meeting)
            else:
                try:
                    text = pdf.extract(content, meeting)
                except pdf.ImageOnlyPage as exc:
                    # Only the state's own filing is eligible. A date mismatch
                    # never triggers OCR. ocr_pdf checks confidence and time.
                    if source != "state":
                        raise
                    text = previous.get("agenda_text")
                    if not text or previous.get("ocr_key") != scan_key(
                        meeting, content, text
                    ):
                        text = ocr_pdf(content, meeting, require_all_pages=True)
                    pdf.check_header(text, meeting["date"], required=True)
                    if not meeting.get("time") or not clerk.TIME.search(text[:650]):
                        raise ValueError(
                            "Missing meeting time in scanned notice"
                        ) from exc
                    meeting["ocr_key"] = scan_key(meeting, content, text)
            if not text.strip():
                raise ValueError("No agenda text")
            if source == "state" and pdf.yearly_schedule(text, meeting["date"]):
                meeting["schedule"] = True
            return text, source, url, errors
        except Exception as exc:  # noqa: BLE001
            # PDF parsers can raise several different exceptions on damaged files.
            if (
                source == "state"
                and isinstance(exc, pdf.DateConflict)
                and pdf.yearly_schedule(exc.text, meeting["date"])
            ):
                meeting["schedule"] = True
            errors.append({"url": url, "error": str(exc) or type(exc).__name__})
    if not errors:
        errors.append({"url": meeting["source"], "error": "No agenda link"})
    return None, None, None, errors


def enrich(folder, client, kept=None, previous=None):
    """Read each agenda. `kept` maps a source to its saved report, to leave as is.

    Towns file yearly meeting schedules as if they were meetings, often dated
    January 1. Those rows leave the list. The report keeps them as `schedule`.
    """
    kept = kept or {}
    previous = previous or {}
    towns = yaml.safe_load(Path("config/towns.yaml").read_text())
    path = folder / "meetings.json"
    rows = json.loads(path.read_text())
    raw = folder / "raw"
    raw.mkdir(exist_ok=True)
    get = partial(download, client, raw)
    report = []
    seen = {}
    schedules = set()
    for meeting in rows:
        if meeting["source"] in kept:
            report.append(kept[meeting["source"]])
            if meeting["agenda_text"] and "duplicate_of" not in report[-1]:
                seen[
                    tuple(meeting[k] for k in ("town", "body", "date", "time"))
                    + (meeting["agenda_text"],)
                ] = meeting["source"]
            continue
        if meeting.get("cancelled"):
            meeting.pop("ocr_key", None)
            text, platform, url, errors = None, None, None, []
        else:
            text, platform, url, errors = resolve(
                meeting, towns[meeting["town"]], get, previous.get(meeting["source"])
            )
        meeting["agenda_text"] = text
        # The state's mark decides only when no agenda could be read.
        if meeting.pop("schedule", False) or (
            meeting.get("annual_calendar") and not text
        ):
            schedules.add(meeting["source"])
            report.append(
                {k: meeting[k] for k in ("town", "body", "date", "time", "source")}
                | {"platform": None, "text_url": url, "errors": [], "schedule": True}
            )
            continue
        result = {
            key: meeting[key] for key in ("town", "body", "date", "time", "source")
        }
        result.update(platform=platform, text_url=url, errors=errors)
        if text:
            key = (
                meeting["town"],
                meeting["body"],
                meeting["date"],
                meeting["time"],
                text,
            )
            if key in seen:
                result["duplicate_of"] = seen[key]
            else:
                seen[key] = meeting["source"]
        report.append(result)
    rows = [row for row in rows if row["source"] not in schedules]
    for output, data in [(folder / "agendas.json", report), (path, rows)]:
        temp = output.with_suffix(".tmp")
        temp.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        temp.replace(output)
    return len(rows), sum(row["agenda_text"] is None for row in rows)
