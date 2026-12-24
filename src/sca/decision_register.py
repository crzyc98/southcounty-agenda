"""Build the private decision register from a complete, reviewed pilot snapshot."""

import argparse
import json
import re
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from sca import panel, recaps
from sca.build import council
from sca.developments import APP_ID, normalize_id
from sca.editorial import sensitive_item

ARCHIVE = Path.home() / "South County Agenda Archive"


def read(path):
    return json.loads(path.read_text())


def agenda_action(title):
    # Incidental mentions and motions to schedule do not establish a hearing.
    if re.match(
        r"^(?:[A-Z0-9]+[.)]\s*)?PUBLIC HEARING\b", title.strip(), re.IGNORECASE
    ) and not re.search(
        r"\b(schedule|reschedule|postpone|cancel|notice|withdraw|publication)\w*\b",
        title,
        re.IGNORECASE,
    ):
        return "scheduled_hearing"
    if re.search(r"\b(proposal|proposed)\b", title, re.IGNORECASE):
        return "proposal"
    return "agenda_item"


def application_id(text):
    ids = {normalize_id(match[0]) for match in APP_ID.finditer(text)}
    return ids.pop() if len(ids) == 1 else None


def verified_action(item, passage):
    """Refine only an explicit disposition repeated in a verified minutes summary."""
    action = item["action"]
    if action != "discussion":
        return action
    summary = " ".join((item.get("summary") or "").split())
    source = " ".join(passage.split())
    for label, pattern in (
        ("withdrawal", r"The applicant withdrew the application"),
        ("denial", r"The application was denied"),
    ):
        if re.fullmatch(pattern + r"[.]?", summary, re.IGNORECASE) and re.fullmatch(
            pattern + r"[.]?", source, re.IGNORECASE
        ):
            return label
    return action


def evidence(meeting, doc, root, records):
    """Keep source positions, never the underlying private passage text."""
    filing = meeting["id"]
    common = {
        "town": meeting["town"],
        "body": meeting["body"],
        "meeting_id": filing,
        "meeting_date": meeting["date"],
        "meeting_time": meeting["clock"],
        "filing_url": meeting["state_url"],
    }
    preview = meeting.get("preview")
    if preview:
        digest = doc["sha256"]
        titles = read(root / "text" / f"{digest}.json")["items"]
        lines = Counter(preview["summaries"])
        for index, (title, item) in enumerate(
            zip(titles, doc["preview"]["items"], strict=True)
        ):
            if (
                item["kind"] != "summary"
                or not lines[item["line"]]
                or sensitive_item(meeting["body"], title)
            ):
                continue
            lines[item["line"]] -= 1
            yield {
                **common,
                "source": "agenda",
                "document_sha256": digest,
                "url": meeting["url"],
                "passage": index,
                "action": agenda_action(title),
                "application_id": application_id(title),
                "original_posted_at": doc.get("first_posted"),
                "filed_at": doc.get("posted_at"),
                "retrieved_at": doc["versions"][-1]["seen"],
                "decision_date": None,
                "decision_at": None,
            }

    recap = meeting.get("recap") or {}
    if recap.get("status") != "verified" or recap.get("draft_minutes") is not False:
        return
    path = root / "minutes" / f"{filing}.json"
    if not path.is_file():
        return
    saved = read(path)
    record = records.get(filing) or records.get(meeting["url"])
    if (
        not record
        or saved.get("source") != record["source"]
        or not re.fullmatch("[a-f0-9]{64}", saved.get("pdf_sha256") or "")
    ):
        return
    source = record["source"]
    if source.get("draft") or source["url"] != recap["minutes_url"]:
        return
    for item, verified in zip(record["draft"]["items"], recap["items"], strict=True):
        index = item["passage"]
        action = verified["action"]
        if action != item["action"] or recaps.sensitive_passage(
            meeting["body"], source["passages"][index]
        ):
            continue
        passage = source["passages"][index]
        action = verified_action(verified, passage)
        yield {
            **common,
            "source": "minutes",
            "application_id": application_id(passage),
            "document_sha256": saved["pdf_sha256"],
            "url": source["url"],
            "passage": index,
            "action": action,
            "filed_at": source.get("filed_at"),
            "retrieved_at": saved.get("retrieved_at"),
            "decision_date": meeting["date"]
            if action
            in {"approval", "deferral", "no_objection", "withdrawal", "denial"}
            else None,
            "decision_at": None,
        }


def collect(root):
    """Reuse all public preview and recap checks, including ambiguity handling."""
    records = read(root / "recaps.json")
    docs = {}
    for doc in read(root / "state.json")["documents"].values():
        key = panel.subject(doc)["meeting_id"]
        docs[key] = None if key in docs else doc
    collected = {}
    with TemporaryDirectory() as directory:
        council.build(root=root, output=Path(directory), collected=collected)
    for meeting in collected["meetings"]:
        filing = meeting["id"]
        if filing and filing.isdigit() and docs.get(filing):
            yield from evidence(meeting, docs[filing], root, records)


def reconcile(previous, rows):
    """Replace a full snapshot, retaining immutable evidence and invalidations."""
    versions = dict(previous.get("versions", {}))
    current = {}
    for row in rows:
        key = f"{row['meeting_id']}:{row['source']}:{row['passage']}"
        version = sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
        if current.setdefault(key, version) != version:
            raise ValueError(f"Conflicting evidence for {key}")
        versions[version] = row
    old = previous.get("current", {})
    if previous and current == old:
        return previous
    changes = [
        *previous.get("changes", []),
        {
            "invalidated": sorted(set(old.values()) - set(current.values())),
            "activated": sorted(set(current.values()) - set(old.values())),
        },
    ]
    counts = Counter(versions[v]["action"] for v in current.values())
    return {
        "current": current,
        "versions": versions,
        "changes": changes,
        "counts": dict(counts),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("pilot"))
    parser.add_argument(
        "--output", type=Path, default=ARCHIVE / "analytics" / "decision-register.json"
    )
    args = parser.parse_args()
    path = args.output
    previous = read(path) if path.exists() else {}
    result = reconcile(previous, collect(args.root))
    if result != previous:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with TemporaryDirectory(dir=path.parent) as directory:
            tmp = Path(directory) / "register.json"
            tmp.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
            tmp.chmod(0o600)
            tmp.replace(path)
    print(
        json.dumps(
            {
                "active": len(result["current"]),
                "counts": result["counts"],
                "generation": len(result["changes"]),
            }
        )
    )


if __name__ == "__main__":
    main()
