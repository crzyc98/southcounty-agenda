import json

from sca import weekly
from sca.build.site import build_site
from sca.midweek import pending
from sca.summaries import build, fingerprint


def test_refresh_and_subscription_drafts(tmp_path, monkeypatch):
    folder = tmp_path / "data/2026-12-14"
    folder.mkdir(parents=True)
    site = tmp_path / "site"
    now = "2026-12-14T12:00"

    def row(key, text, time="18:00"):
        return {
            "town": "Westerly",
            "body": "Westerly Town Council",
            "date": folder.name,
            "time": time,
            "source": f"https://example.org/?MeetingID={key}",
            "agenda_url": f"https://example.org/{key}.pdf",
            "agenda_text": text,
            "location": None,
        }

    def draft(item):
        return {
            "fingerprint": fingerprint(item),
            "flags": [] if item["time"] == "12:00" else ["budget"],
            "bullets": [item["agenda_text"]],
            "evidence": [item["agenda_text"]],
        }

    started = row(1, "The utilities budget is on the agenda.", "12:00")
    old = row(2, "The old budget is on the agenda.")
    revised = row(2, "The revised budget is on the agenda.")
    new = row(3, "The school budget is on the agenda.")
    meetings = folder / "meetings.json"
    meetings.write_text(json.dumps([started, old]))
    build(folder, draft)
    (folder / "agendas.json").write_text(json.dumps([dict(started, errors=[])]))
    (folder / "failures.json").write_text("[]")
    rows = [
        started,
        revised,
        new,
        dict(row(4, None), cancelled=True),
        row(5, None),
        row(6, "Late posting.", "11:59"),
    ]

    def collect(*args):
        meetings.write_text(json.dumps(rows))
        return len(rows), 0

    def enrich(folder, client, kept):
        assert list(kept) == [started["source"]]

    monkeypatch.setattr(weekly, "collect", collect)
    monkeypatch.setattr(weekly, "enrich", enrich)
    monkeypatch.setattr(weekly, "save_upcoming", lambda *_: [])
    weekly.refresh(folder, None, now)
    assert [x["id"] for x in pending(folder, now)] == ["2", "3"]
    assert not list(pending(folder, "2026-12-14T18:00"))
    build(
        folder,
        now=now,
        drafts={"2": draft(old), "3": dict(draft(new), evidence=["invented"])},
    )
    assert [x["id"] for x in pending(folder, now)] == ["2"]

    def check_pages(ready):
        build_site(folder.parent, site, "https://example.org/")
        for file in ["index.html", "towns/westerly/feed.xml", "feed.xml"]:
            text = (site / file).read_text()
            assert old["agenda_text"] not in text
            assert new["agenda_text"] not in text
            assert (revised["agenda_text"] in text) == ready
        page = (site / "index.html").read_text()
        assert started["agenda_text"] in page
        assert new["agenda_url"] in page and revised["agenda_url"] in page
        assert new["source"] in (site / "towns/westerly/feed.xml").read_text()

    check_pages(False)
    weekly.refresh(folder, None, now)
    assert [x["id"] for x in pending(folder, now)] == ["2"]
    build(folder, now=now, drafts={"2": draft(revised)})
    weekly.refresh(folder, None, now)
    assert not list(pending(folder, now))
    check_pages(True)
