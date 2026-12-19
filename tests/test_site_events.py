import json

from bs4 import BeautifulSoup

from sca.build.public import CONFLICT
from sca.build.site import build_site


def test_events_match_visible_listings(tmp_path):
    build_site(output=tmp_path)
    cases = [
        ("index.html", "meetings.json", None),
        ("archive/2026-12-14/index.html", "archive/2026-12-14/meetings.json", None),
        ("towns/narragansett/index.html", "meetings.json", "Narragansett"),
    ]
    for path, source, town in cases:
        records = json.loads((tmp_path / source).read_text())["meetings"]
        page = BeautifulSoup((tmp_path / path).read_text(), "html.parser")
        events = json.loads(
            page.select_one('script[type="application/ld+json"]').string
        )["@graph"]
        expected = [r for r in records if town is None or r["town"] == town]
        assert len(events) == len(page.select(".row")) == len(expected)
        assert len({e["@id"] for e in events}) == len(events)
        for e, r in zip(events, expected, strict=True):
            assert (e["@id"], e["startDate"], e.get("description")) == (
                r["source"],
                r["start"],
                CONFLICT if r["date_conflict"] else r["lead"],
            )
            assert ("eventStatus" in e) != r["date_conflict"]


def test_event_escaping_and_missing_location(tmp_path):
    from pathlib import Path

    folder = tmp_path / "data/2026-07-06"
    folder.mkdir(parents=True)
    row = json.loads(Path("data/2026-12-14/meetings.json").read_text())[0]
    row.update(
        date=folder.name,
        cancelled=True,
        body="Board </script><script>bad()",
        location=None,
    )
    (folder / "meetings.json").write_text(json.dumps([row]))
    from sca.summaries import meeting_id

    digest = {
        "week": folder.name,
        "worth_watching": [],
        "meetings": {meeting_id(row["source"]): {"status": "unavailable"}},
    }
    (folder / "summaries.json").write_text(json.dumps(digest))
    build_site(data=folder.parent, output=tmp_path)
    page = BeautifulSoup((tmp_path / "index.html").read_text(), "html.parser")
    [event] = json.loads(page.select_one('script[type="application/ld+json"]').string)[
        "@graph"
    ]
    assert "</script>" in event["name"]
    assert event["startDate"].endswith("-04:00")
    assert event["eventStatus"].endswith("EventCancelled")
    assert "location" not in event and "description" not in event
