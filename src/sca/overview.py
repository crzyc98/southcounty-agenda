"""Early recaps from a town's own meeting overview, until minutes are posted.

North Kingstown posts a written "Meeting Overview" after most council meetings.
It is the town's account, not the official record, so a page shows it under that
name and drops it once the minutes recap is verified.
"""

import argparse
import json
import re
from datetime import date, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from statistics import median
from urllib.parse import urljoin, urlsplit

import httpx
import pdfplumber
from bs4 import BeautifulSoup

from sca import recaps
from sca.build.site import filing_id
from sca.daily import independent, load, save
from sca.editorial import BOARD_IDENTIFIER, MARKUP, OUTCOME, sensitive_item
from sca.pilot_http import AGENT, Fetcher

ROOT = Path("pilot")
WINDOW = 45  # days back, as for minutes
PAGES = {
    "North Kingstown Town Council": "https://www.northkingstownri.gov/457/Town-Council"
}
MEETING_DATE = re.compile(r"^Meeting Date: \w+, (\w+ \d{1,2}, \d{4})$")
FOOTER = re.compile(r"^(?:.*Town Council Meeting Overview\b.*)?\bPage \d+ of \d+$")
FOOTNOTE = re.compile(r"^\d+ Correction:")
# Notices around the account of the meeting.
ASIDE = re.compile(
    r"^(?:Recording:|Note:|Videos and agendas|Detailed meeting minutes|The next (?:[\w ]+ )?meeting)",
    re.IGNORECASE,
)
# An outcome label needs matching words in the cited paragraph.
SUPPORT = {
    "approval": re.compile(
        r"\b(?:approv\w+|adopt\w+|pass(?:ed|age)|authoriz\w+|renewed|accept\w+)\b",
        re.IGNORECASE,
    ),
    "first_reading": re.compile(r"\bfirst read(?:ing)?\b", re.IGNORECASE),
    "deferral": re.compile(
        r"\b(?:continued|postponed|tabled|deferred)\b", re.IGNORECASE
    ),
    "discussion": re.compile(""),
}


def paragraphs(data, day):
    """Read one overview as paragraphs. Raises unless it is for that meeting."""
    if not data.startswith(b"%PDF-"):
        raise ValueError("Expected a PDF")
    with pdfplumber.open(BytesIO(data)) as document:
        pages = [
            page.extract_text_lines(x_tolerance=1, y_tolerance=2)
            for page in document.pages
        ]
    spacing = [[b["top"] - a["top"] for a, b in pairwise(lines)] for lines in pages]
    wide = 1.4 * median([gap for gaps in spacing for gap in gaps] or [0])
    found, dated = [], False
    for lines, gaps in zip(pages, spacing, strict=True):
        # A paragraph can run on from the page before.
        joined = bool(found) and not re.search(r"[.!?:”\"]$", found[-1])
        for gap, line in zip([wide + 1, *gaps], lines, strict=False):
            text = " ".join(line["text"].split())
            if FOOTNOTE.match(text):
                break  # Footnotes end a page.
            if FOOTER.match(text):
                continue
            if match := MEETING_DATE.match(text):
                if datetime.strptime(match[1], "%B %d, %Y").date() != day:
                    raise ValueError("Overview is for another meeting")
                dated = True
                continue
            if not dated:
                continue
            if ASIDE.match(text) or not found or (gap > wide and not joined):
                found.append(text)
            else:
                found[-1] += f" {text}"
            joined = False
    if not dated:
        raise ValueError("No meeting date in the overview")
    found = [p for p in found if not ASIDE.match(p)]
    if len(found) < 3:
        raise ValueError("Too little text in the overview")
    return found


def links(page, day):
    """Overview links whose label is this month and day. The page omits the year."""
    label = f"{day:%B} {day.day}"
    return list(
        dict.fromkeys(
            a["href"]
            for a in page.select('a[href*="/DocumentCenter/View/"]')
            if " ".join(a.get_text(" ").split()) == label
        )
    )


def find(page, base, day, get):
    """The overview for this date as (url, data, paragraphs), if one is posted."""
    for href in links(page, day)[:2]:
        url = urljoin(base, href)
        data = get(url)
        try:
            return url, data, paragraphs(data, day)
        except ValueError as exc:
            if "another meeting" not in str(exc):
                raise
    return None


def support(body, entry):
    """What a minutes recap may cite from a saved overview: its link and text."""
    source = (entry or {}).get("source") or {}
    if source.get("body") != body or not source.get("passages"):
        return None
    return {"url": source["url"], "passages": source["passages"]}


def attach(filing, get, root=ROOT):
    """Add the town's overview to saved minutes, so the recap is queued again.

    The published recap stays up until the new one is verified.
    """
    path = root / "minutes" / f"{filing}.json"
    saved = load(path, {})
    source = saved["source"]
    body, day = source["body"], source["date"]
    if body not in PAGES:
        raise ValueError(f"{body} posts no overviews")
    documents = load(root / "state.json", {"documents": {}})["documents"]
    sessions = {
        filing_id((doc.get("state") or {}).get("source"))
        for doc in documents.values()
        if doc["body"] == body and doc["date"] == day
    }
    if sessions != {filing}:
        raise ValueError("The overview cannot be matched to one session")
    page = BeautifulSoup(get(PAGES[body]), "html.parser")
    found = find(page, PAGES[body], date.fromisoformat(day), get)
    if not found:
        raise ValueError("No overview is posted for this meeting")
    url, _, passages = found
    public = [p for p in passages if not sensitive_item(body, p)]
    source["overview"] = {"url": url, "passages": public}
    save(path, saved)
    queued = root / "recap-queue.json"
    rows = [r for r in load(queued, []) if r["filing"] != filing]
    rows.append(
        {
            "filing": filing,
            "body": body,
            "date": day,
            "input": f"{root.name}/minutes/{filing}.json",
            "output": f"{root.name}/recap-drafts/{filing}.json",
        }
    )
    save(queued, rows)


def collect(documents, records, get, now, root=ROOT):
    """Save new overviews and withdraw early recaps that no longer apply."""
    path = root / "overviews.json"
    saved, kept, checked, problems = load(path, {}), {}, set(), []
    for body, base in PAGES.items():
        meetings = {}
        for doc in documents.values():
            filing = filing_id((doc.get("state") or {}).get("source"))
            if doc["body"] == body and filing:
                meetings.setdefault(doc["date"], {})[filing] = doc
        page = None
        for day, sessions in sorted(meetings.items()):
            when = date.fromisoformat(day)
            if not now.date() - timedelta(days=WINDOW) <= when < now.date():
                continue
            checked.update(sessions)
            if len(sessions) > 1:
                continue  # The overview cannot tell two sessions on one date apart.
            ((filing, doc),) = sessions.items()
            if records.get(filing, {}).get("status") == "posted":
                continue
            try:
                page = page or BeautifulSoup(get(base), "html.parser")
                found = find(page, base, when, get)
            except Exception as exc:  # noqa: BLE001
                # Early recaps are optional. Keep the last good copy.
                problems.append(f"{body} overview {day}: {exc or type(exc).__name__}")
                if filing in saved:
                    kept[filing] = saved[filing]
                continue
            if not found:
                continue
            url, data, passages = found
            public = [p for p in passages if not sensitive_item(body, p)]
            kept[filing] = {
                "sha256": sha256(data).hexdigest(),
                "source": {
                    "body": body,
                    "date": day,
                    "time": doc["state"].get("time") or doc.get("time"),
                    "meeting_id": filing,
                    "url": url,
                    "passages": public,
                },
            }
    for filing, record in records.items():
        early = record.get("early")
        # Removed or rewritten by the town, or replaced by the minutes recap.
        if early and (
            record.get("status") == "posted"
            or (
                filing in checked
                and early["source"] != kept.get(filing, {}).get("source")
            )
        ):
            del record["early"]
    save(path, kept)
    return problems


def queue(records, root=ROOT):
    """Overviews without a published early recap of that exact version."""
    return [
        {
            "filing": filing,
            "kind": "overview",
            "body": entry["source"]["body"],
            "date": entry["source"]["date"],
            "input": f"{root.name}/overviews.json",
            "output": f"{root.name}/recap-drafts/{filing}-overview.json",
        }
        for filing, entry in sorted(load(root / "overviews.json", {}).items())
        if records.get(filing, {}).get("early", {}).get("source") != entry["source"]
    ]


def claims(source, draft):
    """Every line and outcome label a reader would see. Raises on a bad draft."""
    if set(draft) != {"drafter", "items"} or not str(draft["drafter"]).strip():
        raise ValueError("Missing drafter or unexpected draft fields")
    if not isinstance(draft["items"], list) or not draft["items"]:
        raise ValueError("No claims")
    body, result, seen = source["body"], [], set()
    for item in draft["items"]:
        if set(item) != {"passage", "action", "summary"}:
            raise ValueError("Each item needs a passage, action and summary only")
        index, action, summary = item["passage"], item["action"], item["summary"]
        if type(index) is not int or not 0 <= index < len(source["passages"]):
            raise ValueError("Invalid citation")
        passage = source["passages"][index]
        if action not in SUPPORT or not SUPPORT[action].search(passage):
            raise ValueError("Unsupported outcome")
        if not isinstance(summary, str) or not summary.strip() or summary in seen:
            raise ValueError("Missing or repeated summary")
        seen.add(summary)
        if (
            len(summary) > recaps.RECAP_LIMIT
            or summary != " ".join(summary.split())
            or MARKUP.search(summary)
            or recaps.CAPTION_VOTE.search(summary)
            or (action != "approval" and OUTCOME.search(summary))
            or sensitive_item(body, summary)
            or BOARD_IDENTIFIER.search(summary)
        ):
            raise ValueError(f"Invalid recap summary: {summary}")
        if recaps.OPENING.search(summary):
            raise ValueError("Start a summary with its subject, not the council")
        if term := recaps.JARGON.search(summary):
            raise ValueError(f"Use a plain word instead of: {term.group()}")
        numbers = re.findall(r"\d[\d,.]*\d|\d", passage)
        for number in re.findall(r"\d[\d,.]*\d|\d", summary):
            if number not in numbers:
                raise ValueError(f"Number not in the cited paragraph: {number}")
        result += [
            {"passage": index, "field": "action", "value": action},
            {"passage": index, "field": "summary", "value": summary},
        ]
    return result


def packet(source, draft):
    facts = claims(source, draft)
    return {
        "id": recaps.digest([source, draft, facts]),
        "source": source,
        "drafter": draft["drafter"],
        "claims": facts,
    }


def verified(early):
    """True only when an independent model confirmed every claim, in order."""
    try:
        expected = packet(early["source"], early["draft"])
        review = early["review"]
        return (
            review["id"] == expected["id"]
            and independent(expected["drafter"], review["reviewer"])
            and review["checks"]
            == [dict(fact, confirmed=True) for fact in expected["claims"]]
            and all(check["confirmed"] is True for check in review["checks"])
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def public(doc, record, meeting_id):
    """The early recap block for a page, or None."""
    early = record.get("early") if isinstance(record, dict) else None
    if not early or doc["body"] not in PAGES or not verified(early):
        return None
    source = early["source"]
    host = urlsplit(PAGES[doc["body"]]).netloc
    if not recaps.matches_session(doc, source, meeting_id) or not recaps.trusted_url(
        source["url"], {host}
    ):
        return None
    items = [
        {
            "action": item["action"],
            "action_label": recaps.ACTION_LABELS[item["action"]],
            "summary": item["summary"],
            "vote": None,
        }
        for item in early["draft"]["items"]
    ]
    groups = recaps.grouped(items)
    for group in groups:
        if group["key"] == "talk":
            group["title"] = "Discussed"  # An overview can leave out a vote.
    return {"url": source["url"], "items": items, "groups": groups}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("packet").add_argument("filing")
    commands.add_parser("attach").add_argument("filing")
    publish = commands.add_parser("publish")
    publish.add_argument("filing")
    publish.add_argument("--review", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "attach":
        with httpx.Client(timeout=40, headers={"User-Agent": AGENT}) as client:
            attach(args.filing, Fetcher(client, ROOT / "raw", ttl=3 * 3600))
        print("Overview attached and recap queued")
        return
    source = load(ROOT / "overviews.json", {})[args.filing]["source"]
    draft = load(ROOT / "recap-drafts" / f"{args.filing}-overview.json", {})
    if args.command == "packet":
        print(json.dumps(packet(source, draft), ensure_ascii=False, indent=2))
        return
    early = {
        "source": source,
        "draft": draft,
        "review": json.loads(args.review.read_text()),
    }
    if not verified(early):
        raise SystemExit("Not published. The reviewer did not confirm every claim.")
    records = load(ROOT / "recaps.json", {})
    record = records.setdefault(args.filing, {"check": {"ok": False}})
    if record.get("status") == "posted":
        raise SystemExit("Not published. The minutes recap is already live.")
    record["early"] = early
    save(ROOT / "recaps.json", records)
    path = ROOT / "recap-queue.json"
    save(path, [r for r in load(path, []) if r["filing"] != args.filing])
    print("Early recap verified and staged")


if __name__ == "__main__":
    main()
