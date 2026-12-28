import hashlib
import json
import sqlite3
from unittest.mock import MagicMock, Mock

import pytest

from sca import history_index as index


def test_scanned_page_confidence(monkeypatch):
    page = Mock()
    page.extract_text.return_value = ""
    monkeypatch.setattr(index.extraction, "_run_tesseract", lambda data: "tsv")
    text = "The planning commission will open a public hearing"
    for score, expected in [(95, ("ocr", text)), (25, ("unreadable", ""))]:
        monkeypatch.setattr(
            index.extraction, "_parse_tesseract_tsv", lambda raw, s=score: (text, [s])
        )
        assert index.page_text(page) == expected


def test_ocr_page_limit(monkeypatch):
    scan, typed = Mock(), Mock()
    scan.extract_text.return_value = ""
    typed.extract_text.return_value = "one two three four five six seven eight"
    document = Mock(pages=[scan, scan, typed, scan, typed])
    opened = MagicMock()
    opened.__enter__.return_value = document
    monkeypatch.setattr(index.pdfplumber, "open", lambda _: opened)
    monkeypatch.setattr(index.extraction, "MAX_OCR_PAGES", 2)
    run = Mock(return_value="tsv")
    monkeypatch.setattr(index.extraction, "_run_tesseract", run)
    monkeypatch.setattr(
        index.extraction, "_parse_tesseract_tsv", lambda _: ("word " * 9, [95])
    )
    methods = [method for _, method, _ in index.pages(b"", {"format": "pdf"})]
    assert methods == ["ocr", "ocr", "native", "unreadable", "native"]
    assert run.call_count == 2


def test_rebuild_replaces_prior_version(tmp_path, monkeypatch):
    (tmp_path / "objects").mkdir()
    monkeypatch.setattr(index, "pages", lambda raw, row: [(2, "native", raw.decode())])
    for version, raw in enumerate([b"original", b"revised"], 1):
        digest = hashlib.sha256(raw).hexdigest()
        (tmp_path / "objects" / digest).write_bytes(raw)
        row = {
            "sha256": digest,
            "board": "Town Council",
            "status": "saved",
            "version": version,
            "url": "https://example.org/record",
        }
        (tmp_path / "manifest.json").write_text(json.dumps({"documents": [row]}))
        index.build(tmp_path)
    db = sqlite3.connect(tmp_path / "pages.sqlite")
    assert db.execute("select count(*) from pages").fetchone() == (1,)
    citation = db.execute(
        "select citation from pages where pages match 'revised'"
    ).fetchone()[0]
    assert json.loads(citation) == {**row, "page": 2}
    db.close()
    (tmp_path / "objects" / digest).write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        index.build(tmp_path)


@pytest.mark.parametrize(
    "text",
    [
        "Executive\nsession",
        "DiscussClosedSession",
        "notice of violation",
        "Student hearing",
    ],
)
def test_sensitive_pages_are_omitted(text):
    assert index.screen("Planning Commission", "native", text) == ("withheld", "")
