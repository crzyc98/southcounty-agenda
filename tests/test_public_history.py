import json
from hashlib import sha256

import pytest

from sca.public_history import TARGET, export


def test_snapshot_has_only_public_metadata():
    data = json.loads(TARGET.read_text())
    assert set(data) == {"bodies", "rows"}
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
    data = export(tmp_path)
    assert "secret" not in json.dumps(data)
    assert len(data["rows"]) == 1 and data["rows"][0][5]
    (tmp_path / "objects" / record["agenda"]["sha256"]).write_bytes(b"corrupt")
    assert export(tmp_path)["rows"][0][5] is None
    save("records.json", {"123": {**record, "cancelled": True}})
    assert export(tmp_path)["rows"][0][4:] == ["Canceled", None, None]
    save("plan.json", [row, {**row, "time": "20:00"}])
    with pytest.raises(ValueError):
        export(tmp_path)
