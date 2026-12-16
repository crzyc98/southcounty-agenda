"""Replay town council documents from the weekly cache into isolated review JSON."""

import argparse
import json
import re
from datetime import date
from hashlib import sha256
from pathlib import Path

import yaml

from sca.sources import civic, clerk, iqm, pdf
from sca.summaries import fingerprint, meeting_id, validate

PROVIDERS = {"IQM2": iqm, "CivicPlus": civic, "ClerkBase": clerk}
OUTCOME = re.compile(
    r"\b(passed|failed|approved|adopted|rejected|denied|voted|enacted|unanimously)\b",
    re.IGNORECASE,
)
SENSITIVE = re.compile(
    r"\b(personnel(?!\s+administration\b)|litigation|executive session|closed session|minors?|candidates?)\b",
    re.IGNORECASE,
)


def check(draft, text, version):
    if draft["sha256"] != version:
        raise ValueError("Document changed. Review a new draft.")
    generated = date.fromisoformat(draft["generated_on"])
    if generated > date.today():
        raise ValueError("Future generation date")
    content = validate(draft, text)
    for line, excerpt in zip(content["bullets"], content["evidence"], strict=True):
        if len(line) > 220 or OUTCOME.search(line) or any(c in line for c in '"“”'):
            raise ValueError("Unsafe preview language or length")
        if SENSITIVE.search(line) or SENSITIVE.search(excerpt):
            raise ValueError("Requires title-only review")
        # Conservative screening only. A name present in the agenda can still be private.
        for word in re.findall(r"\b[A-Z][A-Za-z]+\b|\$?\d(?:[\d,.]*\d)?", line):
            if word.lower() not in {
                "a",
                "the",
                "members",
                "it",
                "at",
                "two",
                "council",
            } and not re.search(
                r"(?<!\w)" + re.escape(word) + r"(?!\w)", text, re.IGNORECASE
            ):
                raise ValueError(f"Unmatched source term: {word}")
    return {
        **content,
        "generated_on": generated.isoformat(),
        "source_version": version,
        "label": "AI-generated preview. May contain errors.",
        "prompt": "prompt-v1",
    }


def inspect_document(row, config, get, old):
    provider = PROVIDERS[config["platform"]]
    matches = []
    for url in provider.candidates(row, config, get):
        data = get(url)
        version = sha256(data).hexdigest()
        if (
            old.get("document") == url
            and old.get("sha256") == version
            and old.get("verified_extraction") == fingerprint(row)
        ):
            text = row["agenda_text"]
        elif provider is clerk:
            try:
                text = clerk.extract(data, row)
            except ValueError:
                continue
        else:
            text = pdf.extract(data, row)
        matches.append((url, version, text))
    if len(matches) != 1:
        raise ValueError("Expected one matching town agenda")
    return matches[0]


def replay(folder, output, settings, get):
    config = yaml.safe_load(Path("config/towns.yaml").read_text())
    rows = json.loads((folder / "meetings.json").read_text())
    drafts_path = output / "drafts.json"
    drafts = json.loads(drafts_path.read_text()) if drafts_path.exists() else {}
    path = output / "review.json"
    previous = json.loads(path.read_text()) if path.exists() else {}
    records = {}
    for row in rows:
        town = row["town"]
        if (
            town not in settings["towns"]
            or row["body"] != town + " Town Council"
            or config[town]["platform"] not in PROVIDERS
        ):
            continue
        key = meeting_id(row["source"])
        record = {
            k: row[k] for k in ("town", "body", "date", "time", "source", "agenda_url")
        }
        records[key] = record
        old = previous.get(key, {})
        history = list(old.get("versions", []))
        record["versions"] = history
        record["status"] = "source_only"
        try:
            url, version, text = inspect_document(row, config[town], get, old)
            if not history or history[-1] != version:
                history.append(version)
            record.update(document=url, sha256=version, revised=len(history) > 1)
            if text != row["agenda_text"]:
                raise ValueError("Town document differs from weekly extraction")
            record["verified_extraction"] = fingerprint(row)
            if (
                not settings["content"]["preview"]
                or not settings["towns"][town]["enabled"]
            ):
                record["reason"] = "Summaries disabled"
            elif key not in drafts:
                record["reason"] = "Awaiting draft"
            else:
                record["preview"] = check(drafts[key], text, version)
                record["status"] = "awaiting_manual_review"
        except Exception as exc:  # noqa: BLE001 - isolate malformed third-party documents
            record["reason"] = str(exc)
    output.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n")
    return records


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--week", required=True, type=date.fromisoformat)
    week = parser.parse_args().week.isoformat()
    folder = Path("data") / week

    if not (folder / "raw").is_dir():
        parser.error("Replay needs the saved raw cache from collection and extraction")

    def get(url):
        raw = folder / "raw" / sha256(url.encode()).hexdigest()
        if not raw.is_file():
            raise ValueError(f"Uncached document: {url}")
        return raw.read_bytes()

    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    records = replay(folder, Path("pilot") / week, settings, get)
    print(
        f"{len(records)} council filings, {sum('preview' in r for r in records.values())} drafts for review"
    )


if __name__ == "__main__":
    main()
