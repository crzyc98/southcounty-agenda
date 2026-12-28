import json
from hashlib import sha256

import pytest

from sca.history_queue import audit
from sca.public_history import TARGET, export


def test_snapshot_has_only_public_metadata():
    data = json.loads(TARGET.read_text())
    assert set(data) - {"highlights"} == {"bodies", "rows"}
    eligible = {
        fid
        for _, _, entity, fid, status, _, minutes in data["rows"]
        if entity in ("2104", "2296", "3354") and status == "Listing" and minutes
    }
    for fid, items in data.get("highlights", {}).items():
        assert fid in eligible and items
        for item in items:
            assert set(item) == {"summary", "page", "action"}
            assert type(item["page"]) is int and item["page"] > 0
            assert 0 < len(item["summary"]) <= 160
    assert len(data["bodies"]) == 34
    assert len({row[3] for row in data["rows"]}) == len(data["rows"])
    for day, clock, entity, fid, status, agenda, minutes in data["rows"]:
        assert entity in data["bodies"] and fid.isdigit()
        assert status in ("Listing", "Canceled", "Annual calendar", "Draft minutes")
        assert not agenda or agenda.startswith("/Notices/")
        assert not minutes or minutes.startswith("/Minutes/")


def test_export_limits_links_and_removes_private_content(tmp_path):
    def save(name, value):
        (tmp_path / name).write_text(json.dumps(value))

    row = {
        "town": "Exeter",
        "entity": 1182,
        "filing": "123",
        "date": "2024-01-01",
        "time": "12:00",
        "private": "secret",
    }
    save("board-plan.json", [])
    save("plan.json", [row, row])

    def blob(folder, raw):
        target = tmp_path / folder
        target.mkdir(exist_ok=True)
        digest = sha256(raw).hexdigest()
        (target / digest).write_bytes(raw)
        return digest

    record = {
        **row,
        "detail_sha256": blob("details", b"<html>secret</html>"),
        "agenda": {
            "sha256": blob("objects", b"private"),
            "url": "https://opengov.sos.ri.gov/Common/DownloadMeetingFiles?FilePath=/Notices/1/2024/123.pdf",
        },
    }
    save("records.json", {"123": record})
    report = audit(tmp_path)
    assert report == audit(tmp_path)
    assert len(report["jobs"]) == 1
    assert report["gaps"] == [{"filing": "123", "kind": "minutes"}]
    assert "secret" not in json.dumps(report)
    record["minutes"] = dict(
        record["agenda"],
        draft=True,
        url=record["agenda"]["url"].replace("Notices", "Minutes"),
    )
    record["agenda"] = dict(record["agenda"], sha256=blob("objects", b"revision"))
    save("records.json", {"123": record})
    revised = audit(tmp_path)
    assert revised["jobs"][0]["key"] != report["jobs"][0]["key"]
    assert revised["jobs"][1]["draft"]
    assert revised["coverage"][0]["counts"] == {
        "filings": 1,
        "agenda": 1,
        "draft_minutes": 1,
    }
    data = export(tmp_path)
    assert "secret" not in json.dumps(data)
    assert len(data["rows"]) == 1 and data["rows"][0][5]
    (tmp_path / "objects" / record["agenda"]["sha256"]).write_bytes(b"corrupt")
    assert export(tmp_path)["rows"][0][5] is None
    assert audit(tmp_path)["gaps"][0]["kind"] == "agenda"
    save("records.json", {"123": {**record, "cancelled": True}})
    assert export(tmp_path)["rows"][0][4:] == ["Canceled", None, None]
    assert not audit(tmp_path)["jobs"] and not audit(tmp_path)["gaps"]
    save("plan.json", [row, {**row, "time": "20:00"}])
    with pytest.raises(ValueError):
        export(tmp_path)


def test_archive_recaps_require_current_public_match():
    from sca.build.site import archive_recaps

    history = {
        "bodies": {"1": ["Council"]},
        "rows": [["2026-12-07", "12:00", "1", "123", "Listing", None, None]],
    }
    pages = {"123": "meeting/index.html"}
    recap = {
        "status": "verified",
        "label": "Draft minutes",
        "items": [
            {"action_label": "Deferred", "summary": "Testing", "private": "secret"}
        ],
        "minutes_url": "https://example.org/minutes",
    }
    meeting = {"id": "123", "date": "2026-12-07", "body": "Council", "recap": recap}
    result = archive_recaps(history, pages, [meeting])
    assert result["123"] == {
        "label": "Draft minutes",
        "lines": ["Deferred · Testing"],
        "url": recap["minutes_url"],
    }
    assert not archive_recaps(history, {}, [meeting])
    assert not archive_recaps(history, pages, [dict(meeting, date="2026-12-08")])
    assert not archive_recaps(history, pages, [dict(meeting, body="Other")])
    recap["status"] = "pending"
    assert not archive_recaps(history, pages, [meeting])


def test_history_early_recap_links_to_overview_only():
    from sca.build.site import archive_recaps

    history = {
        "bodies": {"2296": ["North Kingstown Town Council"]},
        "rows": [["2026-12-14", "18:00", "2296", "1097146", "Listing", None, None]],
    }
    early = {
        "items": [{"summary": "A ban was approved.", "private": "hidden"}],
        "url": "https://example.org/overview",
    }
    meeting = {
        "id": "1097146",
        "date": "2026-12-14",
        "body": "North Kingstown Town Council",
        "recap": {"status": "pending", "early": early},
    }
    data = archive_recaps(history, {"1097146": "meeting/index.html"}, [meeting])[
        "1097146"
    ]
    assert data["early"] and "overview" in data["label"]
    assert data["url"] == early["url"]
    assert data["lines"] == ["A ban was approved."]
    assert "hidden" not in json.dumps(data)
