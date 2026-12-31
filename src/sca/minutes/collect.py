"""Find posted council minutes on the state portal and queue recaps.

Reads each council's list of recently filed minutes, keeps the newest final
version and splits it into decisions. Makes no model calls and publishes nothing
beyond a "minutes not yet posted" note. Until final minutes are filed, a draft
is used and marked as one, so its recap is labelled and redone when they are.
"""

import re
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import yaml
from bs4 import BeautifulSoup

from sca import overview, recaps
from sca.build.site import filing_id
from sca.daily import EASTERN, load, save
from sca.extraction import _parse_tesseract_tsv, _run_tesseract
from sca.minutes import IMAGE
from sca.pilot_http import AGENT, Fetcher
from sca.sources import pdf, ri

ROOT = Path("pilot")
WINDOW = 45  # days back
# Procedure and public comment. Residents speak there as private people.
SKIP = re.compile(
    r"^\d+\.\W*(?:call to order|notice of meeting|salute to|public comment"
    r"|approval of minutes|correspondence|letters? of resignation"
    r"|administration of oath of office|adjournment)",
    re.IGNORECASE,
)
EMPTY_PUBLIC_COMMENT = re.compile(r"\bno\s+public\s+comment\b", re.IGNORECASE)
MIN_IMAGE_CONFIDENCE = 80.0


def read_images(page, text):
    """OCR a page that carries slides or charts. Returns marked lines, or nothing.

    Only lines missing from the text layer are kept, each marked as image text.
    A parser may use them to describe a report, never for decisions or numbers.
    """
    buffer = BytesIO()
    try:
        page.to_image(resolution=300).original.save(buffer, format="PNG")
        found, confidence = _parse_tesseract_tsv(
            _run_tesseract(buffer.getvalue(), timeout=90)
        )
    except Exception:  # noqa: BLE001
        # Rendering and OCR fail in many ways. The text layer still stands.
        return ""
    if not confidence or sum(confidence) / len(confidence) < MIN_IMAGE_CONFIDENCE:
        return ""
    layer = re.sub(r"\W", "", text).lower()
    lines = [
        " ".join(line.split())
        for line in found.splitlines()
        if len(re.sub(r"\W", "", line)) > 3
        and re.sub(r"\W", "", line).lower() not in layer
    ]
    return "".join(f"\n{IMAGE}{line}" for line in lines)


def kept(parser, item):
    if parser_public(parser) and recaps.PUBLIC_COMMENT.match(item):
        return not EMPTY_PUBLIC_COMMENT.search(item)
    return not SKIP.match(item)


def parser_public(parser):
    return getattr(parser, "PUBLIC_COMMENT", False)


def version_of(parser, data):
    """Saved minutes are split again when the file or its parser changes."""
    return sha256(data + Path(parser.__file__).read_bytes()).hexdigest()


def soup(get, url):
    return BeautifulSoup(get(url), "html.parser", from_encoding="utf-8")


def dashboard(entity):
    return (
        f"{ri.BASE}/OpenMeetingsPublic/OpenMeetingDashboard"
        f"?subtopmenuId=201&EntityID={entity}"
    )


def rows(page, table, day):
    """Yield (filing, date, time) from one dashboard table."""
    for row in page.select(f"#{table} tbody tr"):
        stamp = row.select_one(f"#{day}")
        link = re.search(r"ViewMeetingDetails\((\d+)\)", str(row))
        clock = re.search(r"\b(\d{2}:\d{2}[AP]M)\b", row.get_text(" "))
        if stamp and link and clock:
            yield (
                link[1],
                datetime.strptime(stamp.get_text(strip=True)[:8], "%Y%m%d").date(),
                f"{datetime.strptime(clock[1], '%I:%M%p'):%H:%M}",
            )


DRAFT = re.compile(r"\bdraft\b", re.IGNORECASE)


def minutes_link(page):
    """The newest final minutes as (label, url), or else the newest draft.

    Filings are listed newest first.
    """
    found = list(minutes_links(page))
    final = [link for link in found if not DRAFT.search(link[0])]
    return (final or found or [None])[0]


def minutes_links(page):
    for link in page.select("a[onclick]"):
        label = " ".join(link.get_text(" ").split())
        path = re.fullmatch(r"DownloadMeetingFiles\('([^']+)'\)", link["onclick"])
        # Presentations and other attachments are filed under minutes too.
        name = label.partition("Minutes filed on")[0]
        if (
            "Minutes filed on" in label
            and path
            and (
                not name.strip()
                or re.search(r"\b(?:minutes|draft)\b", name, re.IGNORECASE)
            )
        ):
            query = urlencode({"FilePath": path[1].replace("\\\\", "\\")})
            yield label, f"{ri.BASE}/Common/DownloadMeetingFiles?{query}"


def decisions(body, text):
    """Recognized passages, plus a count of the other items of business."""
    parser = recaps.FORMATS[body][1]
    items = [item for item in parser.split(text) if kept(parser, item)]
    known = [item for item in items if parser.classify(item) in recaps.ACTIONS]
    # A few unusual motions are normal. Many mean that the layout changed.
    # Short organizational or special meetings may have only two decisions.
    short_decision = len(items) == len(known) == 2 and any(
        parser.classify(item) != "discussion" for item in known
    )
    if not short_decision and (len(known) < 3 or len(known) < 0.7 * len(items)):
        raise ValueError(f"Recognized {len(known)} of {len(items)} items")
    public = [item for item in known if not recaps.sensitive_passage(body, item)]
    return public, len(items) - len(public)


def entity(body, documents):
    for doc in documents.values():
        source = (doc.get("state") or {}).get("source")
        if doc["body"] == body and source:
            return parse_qs(urlsplit(source).query)["EntityID"][0]
    index = recaps.MINUTES_INDEX[body.removesuffix(" Town Council")]
    if found := parse_qs(urlsplit(index).query).get("EntityID"):
        return found[0]
    raise ValueError("No state filing seen for this body yet")


def collect_body(body, documents, records, get, now, root):
    town = body.removesuffix(" Town Council")
    source_id = entity(body, documents)
    page = soup(get, dashboard(source_id))
    start = now.date() - timedelta(days=WINDOW)
    past = list(rows(page, "YesterDayEntitiesSummary", "hdnDateSeq"))
    if not past:
        raise ValueError("No past meetings listed")
    problems = []
    by_filing = {
        filing_id((d.get("state") or {}).get("source")) for d in documents.values()
    }
    for filing, day, clock in past:
        if not start <= day < now.date():
            continue
        detail = soup(
            get,
            f"{ri.BASE}/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID={filing}",
        )
        if detail.select_one('#HdnCancelMeetingFlag[value="1"]'):
            continue
        if filing not in by_filing:
            agenda = ri.agenda_url(detail)
            if not agenda:
                continue
            key = f"{dashboard(source_id)}&MeetingID={filing}"
            documents[key] = {
                "town": town,
                "body": body,
                "first_seen": now.isoformat(),
                "versions": [],
                "backfill": True,
                "date": day.isoformat(),
                "time": clock,
                "url": agenda,
                "state": {"source": key, "time": clock},
                "status": "source_only",
                "reason": "Meeting held before previews began",
            }
        session = {
            "body": body,
            "date": day.isoformat(),
            "time": clock,
            "meeting_id": filing,
        }
        link = minutes_link(detail)
        saved = root / "minutes" / f"{filing}.json"
        if link is None:
            records[filing] = {"status": "pending", "check": {"ok": True, **session}}
            continue
        label, url = link
        data = get(url)
        parser = recaps.FORMATS[body][1]
        pdf_hash = sha256(data).hexdigest()
        version = version_of(parser, data)
        prior = load(saved, {})
        if prior.get("sha256") == version:
            if prior.get("pdf_sha256") != pdf_hash:
                save(saved, {**prior, "pdf_sha256": pdf_hash})
            continue
        pdf_changed = prior.get("pdf_sha256") != pdf_hash
        try:
            text = pdf.extract(
                data,
                session,
                tables=True,
                read_images=read_images
                if getattr(parser, "OCR_IMAGES", False)
                else None,
            )
            passages, others = decisions(body, text)
        except ValueError as exc:
            # Keep the minutes link. Older meetings can still be read.
            records[filing] = {"check": {"ok": False}}
            saved.unlink(missing_ok=True)
            problems.append(f"{body} minutes {day}: {exc}")
            continue
        # The town's overview, when one was saved, can explain a decision that the
        # minutes record only by title.
        account = overview.support(
            body, load(root / "overviews.json", {}).get(filing)
        ) or prior.get("source", {}).get("overview")
        source = {
            **session,
            "url": url,
            "passages": passages,
            "others": others,
            # Not yet approved by the council. Final minutes replace it.
            **({"draft": True} if DRAFT.search(label) else {}),
            **({"overview": account} if account else {}),
        }
        save(
            saved,
            {
                "sha256": version,
                "pdf_sha256": pdf_hash,
                "source": source,
            },
        )
        if pdf_changed or records.get(filing, {}).get("source") != source:
            records[filing] = {"check": {"ok": False}}
    return problems


def queue(records, root):
    """Saved minutes without a published recap of that exact version."""
    waiting = []
    for path in sorted((root / "minutes").glob("*.json")):
        source = load(path, {})["source"]
        if records.get(path.stem, {}).get("source") != source:
            waiting.append(
                {
                    "filing": path.stem,
                    "body": source["body"],
                    "date": source["date"],
                    "input": f"{root.name}/minutes/{path.name}",
                    "output": f"{root.name}/recap-drafts/{path.name}",
                }
            )
    return waiting


def collect(settings, get, now, root=ROOT):
    state = load(root / "state.json", {"documents": {}, "towns": {}})
    records = load(root / "recaps.json", {})
    problems = []
    early = {key: row["early"] for key, row in records.items() if "early" in row}
    for body, (_, parser) in recaps.FORMATS.items():
        town = settings["towns"].get(body.removesuffix(" Town Council"), {})
        if not hasattr(parser, "split") or not town.get("enabled"):
            continue
        try:
            problems += collect_body(body, state["documents"], records, get, now, root)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            problems.append(f"{body} minutes: {exc or type(exc).__name__}")
    for filing, entry in early.items():
        records[filing].setdefault("early", entry)  # survives a fresh minutes check
    enabled = {
        key: doc
        for key, doc in state["documents"].items()
        if settings["towns"].get(doc.get("town"), {}).get("enabled")
    }
    problems += overview.collect(enabled, records, get, now, root)
    waiting = queue(records, root)
    minutes = {row["filing"] for row in waiting}
    waiting += [r for r in overview.queue(records, root) if r["filing"] not in minutes]
    save(root / "state.json", state)
    save(root / "recaps.json", records)
    save(root / "recap-queue.json", waiting)
    return waiting, problems


def main():
    now = datetime.now(EASTERN).replace(microsecond=0)
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    if not settings.get("content", {}).get("recap"):
        print("Recaps disabled")
        return
    with httpx.Client(timeout=40, headers={"User-Agent": AGENT}) as client:
        waiting, problems = collect(
            settings, Fetcher(client, ROOT / "raw", ttl=3 * 3600), now
        )
    for row in waiting:
        kind = "Early recap" if row.get("kind") == "overview" else "Recap"
        print(f"{kind} needed: {row['body']} {row['date']} ({row['filing']})")
    for problem in problems:
        print(f"::warning::{problem}")


if __name__ == "__main__":
    main()
