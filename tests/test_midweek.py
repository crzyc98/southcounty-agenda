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

    def enrich(folder, client, kept, previous):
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


def test_refresh_recovers_a_week_with_no_saved_files(tmp_path, monkeypatch):
    row = {
        "town": "Westerly",
        "body": "Westerly Town Council",
        "time": "18:00",
        "agenda_url": "https://example.org/1.pdf",
        "agenda_text": "The utilities budget is on the agenda.",
        "location": None,
    }

    def recover(week, now):
        folder = tmp_path / week / "data" / week
        rows = [dict(row, date=week, source="https://example.org/?MeetingID=1")]

        def collect(*args):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "meetings.json").write_text(json.dumps(rows))
            (folder / "failures.json").write_text("[]")
            return 1, 0

        def enrich(folder, client, kept, previous):
            (folder / "agendas.json").write_text("[]")

        monkeypatch.setattr(weekly, "collect", collect)
        monkeypatch.setattr(weekly, "enrich", enrich)
        monkeypatch.setattr(weekly, "save_upcoming", lambda *_: [])
        weekly.refresh(folder, None, now)
        # New filings reach the drafter the same day.
        assert [x["id"] for x in pending(folder, now)] == ["1"]
        # Drafting and a later refresh keep the first collection time.
        text = row["agenda_text"]
        draft = {"flags": [], "bullets": [text], "evidence": [text]}
        build(
            folder, now=now, drafts={"1": draft | {"fingerprint": fingerprint(rows[0])}}
        )
        assert not list(pending(folder, now))
        weekly.refresh(folder, None, f"{week}T12:00")
        site = tmp_path / week / "site"
        build_site(folder.parent, site, "https://example.org/")
        saved = json.loads((folder / "summaries.json").read_text())
        pages = [
            (site / name).read_text()
            for name in (
                "index.html",
                f"archive/{week}/index.html",
                "towns/index.html",
                "towns/exeter/index.html",
            )
        ]
        return saved.get("listed_from"), pages

    started, pages = recover("2026-12-14", "2026-12-14T06:41")
    assert started == "2026-12-14T06:41"
    note = "first collected Monday, December 14 at 6:41 AM Eastern"
    assert all(note in page for page in pages)
    # Recovered on the Sunday before, the list is complete and needs no note.
    started, pages = recover("2026-12-21", "2026-12-20T06:41")
    assert started is None
    assert not any("first collected" in page for page in pages)


def test_recovery_queues_drafts_after_a_partial_collection(tmp_path, monkeypatch):
    folder = tmp_path / "2026-12-21"
    folder.mkdir()
    row = {
        "town": "Westerly",
        "body": "Westerly Town Council",
        "date": folder.name,
        "time": "18:00",
        "source": "https://example.org/?MeetingID=1",
        "agenda_url": "https://example.org/1.pdf",
        "agenda_text": "The utilities budget is on the agenda.",
    }
    # An earlier attempt saved the meetings and stopped before the summaries.
    for name, saved in (("meetings", [row]), ("agendas", []), ("failures", [])):
        (folder / f"{name}.json").write_text(json.dumps(saved))
    monkeypatch.setattr(weekly, "collect", lambda *_: (1, 0))
    monkeypatch.setattr(weekly, "enrich", lambda *_: None)
    monkeypatch.setattr(weekly, "save_upcoming", lambda *_: [])
    now = "2026-12-21T06:41"
    weekly.refresh(folder, None, now)
    assert [x["id"] for x in pending(folder, now)] == ["1"]


def test_refresh_reuses_only_verified_identical_scans(tmp_path, monkeypatch):
    from pathlib import Path

    from sca import agendas

    folder = tmp_path / "2026-12-14"
    folder.mkdir()
    now = "2026-12-14T12:00"
    pdf = Path("tests/fixtures/sk_boards/zoning.pdf").read_bytes()
    source = Path(__file__).parent / "fixtures/site/2026-12-14"
    original = next(
        row
        for row in weekly.read(source, "meetings.json")
        if row["source"].endswith("=1096915")
    )
    original["agenda_text"] = Path(
        "tests/fixtures/sk_boards/zoning-ocr.txt"
    ).read_text()
    original["ocr_key"] = agendas.scan_key(original, pdf, original["agenda_text"])
    summary = {
        "bullets": ["The board will continue a zoning appeal."],
        "evidence": ["Continuation of Appeal"],
        "flags": ["zoning"],
    }
    (folder / "meetings.json").write_text(json.dumps([original]))
    (folder / "agendas.json").write_text("[]")
    (folder / "failures.json").write_text("[]")
    build(folder, lambda _: summary)

    def collect(*_):
        row = {**original, "agenda_text": None, "verified_at": "2026-12-14T14:00:00Z"}
        del row["ocr_key"]
        (folder / "meetings.json").write_text(json.dumps([row]))
        (folder / "agendas.json").unlink()
        return 1, 0

    calls = []

    def recognize(content, meeting, *, require_all_pages):
        assert require_all_pages
        calls.append(content)
        return original["agenda_text"]

    monkeypatch.setattr(weekly, "collect", collect)
    monkeypatch.setattr(weekly, "save_upcoming", lambda *_: [])
    monkeypatch.setattr(agendas.civic, "candidates", lambda *_: [])
    monkeypatch.setattr(agendas, "download", lambda *_: pdf)
    monkeypatch.setattr(agendas, "ocr_pdf", recognize)
    weekly.refresh(folder, None, now)
    assert not calls
    assert not list(pending(folder, now))
    assert (
        weekly.read(folder, "summaries.json")["meetings"]["1096915"]["status"]
        == "ready"
    )

    site = tmp_path / "public"
    build_site(folder.parent, site, "https://example.org/")
    assert "ocr_key" not in (site / "meetings.json").read_text()

    # Same URL and OCR output, but different document bytes.
    pdf += b"\n"
    weekly.refresh(folder, None, now)
    assert calls == [pdf]
    assert [item["id"] for item in pending(folder, now)] == ["1096915"]
