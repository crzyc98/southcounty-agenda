"""Run the Saturday pipeline and report partial failures to Actions."""

import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from sca.__main__ import collect
from sca.agendas import enrich
from sca.build import council
from sca.build.site import build_site
from sca.summaries import build


def council_gate_passed(root=Path("pilot")):
    """Council pages publish themselves once the automated review gate passes."""
    status = root / "status.json"
    return status.exists() and json.loads(status.read_text())["gate"]["passed"]


def next_monday(today: date) -> date:
    return today + timedelta(days=7 - today.weekday())


def read(folder, filename):
    return json.loads((folder / filename).read_text())


def warnings(folder):
    problems = []
    for failure in read(folder, "failures.json"):
        problems.append(f"{failure.get('body', 'State listing')}: {failure['error']}")
    reported = set()
    for entry in read(folder, "agendas.json"):
        for failure in entry["errors"]:
            # ClerkBase may list two sessions on one date. Rejecting one while
            # finding the correct session is expected.
            if entry["platform"] == "ClerkBase" and failure["error"].startswith(
                "agenda does not start at"
            ):
                continue
            reported.add(entry["source"])
            problems.append(f"{entry['body']}: {failure['error']}")
    for item in read(folder, "summaries.json")["meetings"].values():
        if item["status"] == "review" or (
            item["status"] == "unavailable" and item["source"] not in reported
        ):
            problems.append(f"{item['body']}: {item['error']}")
    return problems


def refresh(folder, client):
    monday = date.fromisoformat(folder.name)
    count, _ = collect(monday, folder, client)
    if not count:
        raise RuntimeError(
            "No meetings collected. Check the state portal before publishing."
        )
    enrich(folder, client)
    build(folder)
    return warnings(folder)


def main():
    mode = os.environ["MODE"]
    data = Path("data")
    if mode == "weekly":
        monday = next_monday(datetime.now(ZoneInfo("America/New_York")).date())
        folder = data / monday.isoformat()
        with httpx.Client(follow_redirects=True, timeout=25) as client:
            problems = refresh(folder, client)
    elif mode in {"test", "publish_saved"}:
        folder = max(data.glob("????-??-??/summaries.json")).parent
        problems = warnings(folder)
    else:
        raise ValueError("Unknown workflow mode")
    if folder != max(data.glob("????-??-??/summaries.json")).parent:
        raise RuntimeError(
            "A newer digest exists. Refusing to publish a different week."
        )
    public = Path(os.environ["PUBLISH_DIR"])
    councils = council_gate_passed()
    build_site(data, public, os.environ["SITE_URL"], councils)
    if councils:
        council.build(output=public / "council", digest=True)
    report = f"## Week of {folder.name}\n\n{len(problems)} source or review warnings\n"
    for problem in problems:
        report += "    " + " ".join(problem.split())[:400] + "\n"
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write(report)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        print(f"week={folder.name}", file=output)
        print(f"warnings={len(problems)}", file=output)


if __name__ == "__main__":
    main()
