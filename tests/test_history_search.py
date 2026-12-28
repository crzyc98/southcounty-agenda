import json
import sqlite3

from sca.history_search import search


def test_private_results_follow_manifest(tmp_path):
    row = {
        "meeting": "1",
        "date": "2026-12-14",
        "board": "Town Council",
        "kind": "agenda",
        "version": 1,
        "sha256": "abc",
        "url": "https://www.northkingstownri.gov/AgendaCenter/test",
        "status": "saved",
    }
    path = tmp_path / "manifest.json"
    manifest = {"documents": [row], "status": {}}
    path.write_text(json.dumps(manifest))
    db = sqlite3.connect(tmp_path / "pages.sqlite")
    db.execute(
        "CREATE VIRTUAL TABLE pages USING fts5(text,citation UNINDEXED,method UNINDEXED)"
    )
    db.execute(
        "INSERT INTO pages VALUES(?,?,?)",
        ("Fortinet private text", json.dumps({**row, "page": 3}), "native"),
    )
    db.commit()
    db.close()
    html = search({"q": "Fortinet"}, tmp_path)
    assert "#page=3" in html and "private text" not in html
    for params in (
        {"q": "missing"},
        {"town": "Westerly"},
        {"board": "Planning Commission"},
        {"date": "2026-12-15"},
        {"kind": "minutes"},
    ):
        assert "No matching records" in search(params, tmp_path)
    assert "0 unavailable documents" in search({}, tmp_path)
    for method in ("unreadable", "withheld", "ocr"):
        with sqlite3.connect(tmp_path / "pages.sqlite") as db:
            db.execute("UPDATE pages SET method=?", (method,))
        db.close()
        html = search({}, tmp_path)
        assert "1 unavailable documents" in html and "#page=3" not in html
    with sqlite3.connect(tmp_path / "pages.sqlite") as db:
        db.execute("UPDATE pages SET method='native'")
    db.close()
    assert "#page=3" in search({}, tmp_path)
    row["status"] = "withdrawn"
    path.write_text(json.dumps(manifest))
    assert "#page=3" not in search({}, tmp_path)
