import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from sca import history_text as ht


def test_paragraphs_and_resume(tmp_path, monkeypatch):
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{ht.docx.WORD_NS[1:-1]}"><w:p/><w:p><w:r><w:t>Motion carried</w:t></w:r></w:p></w:document>',
        )
    folder = tmp_path / "objects"
    folder.mkdir()
    jobs = []
    for raw in [b"broken", buf.getvalue()]:
        key = sha256(raw).hexdigest()
        (folder / key).write_bytes(raw)
        jobs.append({"sha256": key})
    monkeypatch.setattr(ht, "audit", lambda root: {"jobs": jobs * 2})
    assert ht.batch(tmp_path, 1) == {"held": 1}
    assert ht.batch(tmp_path) == {"extracted": 1}
    assert ht.batch(tmp_path) == {}
    assert ht.batch(tmp_path, retry=True) == {"held": 1}
    data = json.loads((tmp_path / "summary-text-v1" / (key + ".json")).read_text())
    assert data == {
        "sha256": key,
        "units": [{"paragraph": 2, "text": "Motion carried"}],
    }


def test_scan_confidence(monkeypatch):
    raw = Path("tests/fixtures/extraction_scanned.pdf").read_bytes()
    monkeypatch.setattr(ht.extraction, "_run_tesseract", lambda png: "")
    monkeypatch.setattr(
        ht.extraction, "_parse_tesseract_tsv", lambda t: ("motion", [10])
    )
    with pytest.raises(ValueError, match="low confidence"):
        ht.extract(raw)
    monkeypatch.setattr(
        ht.extraction, "_parse_tesseract_tsv", lambda t: ("motion", [99])
    )
    units = ht.extract(raw)
    assert units[0] == {"page": 1, "ocr": True, "text": "motion"}
