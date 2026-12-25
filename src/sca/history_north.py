"""Cited North Kingstown council agenda topics and explicit recorded actions."""

import re
from datetime import date

from sca.minutes import CONSENT
from sca.minutes import north_kingstown as nk


def matches(units, day, kind):
    if not units or "page" not in units[0]:
        return False
    header = "".join(units[0]["text"][:500].upper().split())
    expected = date.fromisoformat(day).strftime("%B%-d,%Y").upper()
    return (
        "TOWNOFNORTHKINGSTOWN" in header
        and "TOWNCOUNCIL" in header
        and (
            expected in header.split("AGENDA")[0] and "AGENDA" in header
            if kind == "agenda"
            else header.startswith(
                (expected + "BOOK", expected + "ATTHEREGULARMEETING")
            )
        )
    )


def topics(units):
    for u in units:
        lines = u["text"].splitlines()
        for i, line in enumerate(lines):
            m = re.match(
                r"^(\d{1,3})\.? +((?:Approval|Award|Resolution|First Reading|Supplemental Appropriation|Adoption|Election|Request for approval|Tax Abatement|Receipt of Donations)\b.*)",
                line,
                re.IGNORECASE,
            )
            if not m:
                continue
            parts = [m[2]]
            for following in lines[i + 1 :]:
                if re.match(r"^(?:\d+\.? |[IVX]+\.|DOCKET|\*)", following):
                    topic = " ".join(parts).strip().rstrip(".")
                    if len(topic) <= 350:
                        yield {
                            "item": m[1],
                            "kind": "agenda",
                            "page": u["page"],
                            "ocr": u.get("ocr", False),
                            "text": f"Agenda topic: {topic}.",
                        }
                    break
                parts.append(following)


def locate(units, excerpt):
    text = " ".join(excerpt.split())
    pages = [u["page"] for u in units if text in " ".join(u["text"].split())]
    return pages[0] if len(pages) == 1 else None


def highlights(agenda, minutes):
    yield from topics(agenda)
    minutes = [u for u in minutes if not u.get("ocr")]
    if not minutes:
        return
    for passage in nk.split("\n".join(u["text"] for u in minutes)):
        own, _, consent = passage.partition(CONSENT)
        vote = nk.extract_vote(passage)
        action = nk.classify(passage)
        if (
            not vote
            or action not in ("approval", "deferral")
            or own.count("VOTED:") != 1
        ):
            continue
        motion = own.split("VOTED:")[1].strip()
        if re.search(
            r"Roll Call|\b(?:Street|Road|Avenue|Lane|Drive)\b", motion, re.IGNORECASE
        ):
            continue
        if (
            not motion.startswith("To ")
            or not motion.endswith(".")
            or len(motion) > 420
        ):
            continue
        page = locate(minutes, own)
        vote_page = locate(minutes, consent) if consent.strip() else page
        if not page or not vote_page:
            continue
        yield {
            "item": own.split(".")[0],
            "page": page,
            "vote_page": vote_page,
            "kind": "minutes",
            "ocr": False,
            "vote": vote["tally"],
            "consent": bool(vote.get("consent")),
            "action": action,
            "text": "Voted to " + " ".join(motion[3:].split()),
        }
