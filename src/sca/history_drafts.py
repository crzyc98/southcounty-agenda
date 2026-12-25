"""Private highlights for the Narragansett council numbered-motion format."""

import json
import re
from collections import defaultdict
from datetime import date

from sca import history_north
from sca.history_queue import audit
from sca.public_history import ROOT

ITEM = re.compile(r"(?m)^([A-Z]\.\d+)\s+A\s*MOTION TO ")
ACTION = {
    "APPROVE": "Approved",
    "DIRECT": "Directed",
    "WAIVE": "Waived and authorized",
    "ACCEPT": "Accepted",
    "AUTHORIZE": "Authorized",
}
RESULT = re.compile(r"^([A-Z ]+) \(Motion [^()]*?Vote: (\d+-\d+)\)$", re.MULTILINE)


def clean(s):
    return " ".join(s.split())


def matches(units, day, kind):
    if not units:
        return False
    header = clean(units[0]["text"][:450]).upper()
    dates = re.findall(
        r"\b(?:JANUARY|FEBRUARY|MARCH|APRIL|MAY|JUNE|JULY|AUGUST|SEPTEMBER|OCTOBER|NOVEMBER|DECEMBER) \d{1,2}, \d{4}",
        header,
    )
    expected = date.fromisoformat(day).strftime("%B %-d, %Y").upper()
    return (
        "NARRAGANSETT TOWN COUNCIL" in header
        and kind.upper() in header
        and bool(dates)
        and dates[0] == expected
    )


def motions(units):
    blocks = defaultdict(list)
    for unit in units:
        if "page" not in unit:
            continue
        text = unit["text"]
        starts = list(ITEM.finditer(text))
        for i, m in enumerate(starts):
            end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
            blocks[m[1]].append((unit, text[m.end() : end]))
    return {k: v[0] for k, v in blocks.items() if len(v) == 1}


def highlights(agenda, minutes):
    decisions = motions(minutes)
    for item, (page, block) in motions(agenda).items():
        lines = []
        for line in block.splitlines():
            if re.match(
                r"^(?:[A-Z] *\.|Narragansett Town Hall|NEW BUSINESS|OLD BUSINESS|ADJOURNMENT)",
                line,
            ):
                break
            lines.append(line)
        proposal = clean(" ".join(lines))
        verb, _, subject = proposal.partition(" ")
        if (
            verb not in ACTION
            or not proposal.endswith(".")
            or not 20 < len(subject) < 380
        ):
            continue
        if verb == "WAIVE" and " and AUTHORIZE " not in subject:
            continue
        yield {
            "item": item,
            "page": page["page"],
            "text": f"Proposed to {verb.lower()} {subject}",
            "kind": "agenda",
            "ocr": page.get("ocr", False),
        }
        if item not in decisions:
            continue
        source, body = decisions[item]
        votes = list(RESULT.finditer(body))
        if len(votes) != 1 or votes[0][1] != ACTION[verb].upper():
            continue
        vote = votes[0]
        before = clean(body[: vote.start()])
        if not (before + " ").startswith(proposal + " ") or re.search(
            r"\b(?:amend\w*|motion|substitute|withdraw\w*)\b",
            before[len(proposal) :],
            re.IGNORECASE,
        ):
            continue
        if verb == "WAIVE":
            subject = subject.replace(" and AUTHORIZE ", " and authorized ", 1)
            action = "Waived"
        else:
            action = ACTION[verb]
        yield {
            "item": item,
            "page": source["page"],
            "text": f"{action} {subject}",
            "vote": vote[2],
            "kind": "minutes",
            "ocr": source.get("ocr", False),
        }


def drafts(root=ROOT):
    records = json.loads((root / "records.json").read_text())
    groups = defaultdict(dict)
    for job in audit(root, records=records)["jobs"]:
        fid = job["filing"]
        record = records.get(fid, {})
        if (
            str(record.get("entity")) not in ("2104", "2296")
            or record.get(job["kind"], {}).get("sha256") != job["sha256"]
        ):
            continue
        path = root / "summary-text-v1" / (job["sha256"] + ".json")
        if path.exists():
            doc = json.loads(path.read_text())
            check = history_north.matches if job["entity"] == "2296" else matches
            if doc.get("sha256") == job["sha256"] and check(
                doc.get("units"), record["date"], job["kind"]
            ):
                groups[fid][job["kind"]] = (job, doc["units"])
    for fid, pair in groups.items():
        if "agenda" not in pair:
            continue
        parser = (
            history_north.highlights
            if pair["agenda"][0]["entity"] == "2296"
            else highlights
        )
        for claim in parser(pair["agenda"][1], pair.get("minutes", (None, []))[1]):
            job = pair[claim["kind"]][0]
            yield {
                **claim,
                **({"entity": "2296"} if job["entity"] == "2296" else {}),
                "filing": fid,
                "date": records[fid]["date"],
                "source": job["key"],
                "agenda": pair["agenda"][0]["key"],
                "draft_minutes": job["draft"],
            }


if __name__ == "__main__":
    print(json.dumps(list(drafts()), indent=2))
