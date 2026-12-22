import json
import subprocess
from pathlib import Path

import pytest

from sca import agendas, extraction, ocr


def _box(text: str, x: float, y: float, w: float, h: float = 0.014, conf: float = 98.0):
    return ocr.OCRBox(text=text, confidence=conf, x=x, y=y, width=w, height=h)


def test_backend_resolution_and_policy_version(monkeypatch):
    monkeypatch.delenv("SCA_OCR_BACKEND", raising=False)
    assert ocr.resolve_backend() == "tesseract"
    assert ocr.policy_version("tesseract") == "state-ocr-v1"
    assert ocr.policy_version("vision") == "state-ocr-v2:vision"

    monkeypatch.setenv("SCA_OCR_BACKEND", "vision")
    assert ocr.resolve_backend() == "vision"

    monkeypatch.setenv("SCA_OCR_BACKEND", "auto")
    monkeypatch.setattr(ocr, "vision_available", lambda: True)
    assert ocr.resolve_backend() == "vision"
    monkeypatch.setattr(ocr, "vision_available", lambda: False)
    assert ocr.resolve_backend() == "tesseract"

    with pytest.raises(ValueError, match="Unknown OCR backend"):
        ocr.resolve_backend("nonexistent")


def test_scan_key_versions_by_backend_deterministically(monkeypatch):
    monkeypatch.delenv("SCA_OCR_BACKEND", raising=False)
    meeting = {
        "source": "https://opengov.sos.ri.gov/?MeetingID=1",
        "agenda_url": "https://opengov.sos.ri.gov/file.pdf",
        "town": "South Kingstown",
        "body": "South Kingstown Zoning Board of Review",
        "date": "2026-12-16",
        "time": "19:00",
    }
    raw = b"%PDF-1.4 scan bytes"
    text = "Wednesday, December 16, 2026 at 7:00 PM\nA. Call to Order"

    tess_default = agendas.scan_key(meeting, raw, text)
    tess_explicit = agendas.scan_key(meeting, raw, text, backend="tesseract")
    vision_key = agendas.scan_key(meeting, raw, text, backend="vision")
    assert tess_default == tess_explicit
    assert vision_key != tess_default


def test_reconstruct_page_separates_two_column_header_and_keeps_hanging_labels():
    boxes = [
        # Center header block (x ~ 0.30..0.68) paired with right member sidebar (x ~ 0.75..0.94)
        _box("Town of South Kingstown", 0.34, 0.05, 0.31),
        _box("Robert Cagnetta, Chair", 0.79, 0.05, 0.15),
        _box("Zoning Board of Review Meeting Agenda", 0.34, 0.09, 0.30),
        _box("Thomas Daniels, Vice Chair", 0.76, 0.09, 0.18),
        _box("Wednesday, December 16, 2026 at 7:00 PM", 0.33, 0.12, 0.33),
        _box("Arlene Hicks, Member", 0.79, 0.12, 0.15),
        _box("180 High Street, Wakefield, RI 02879", 0.36, 0.15, 0.27),
        _box("William MacDonald, Member", 0.75, 0.15, 0.20),
        # Hanging agenda labels below a vertical gap
        _box("A.", 0.06, 0.22, 0.03),
        _box("Call to Order", 0.10, 0.22, 0.15),
        _box("B.", 0.06, 0.25, 0.03),
        _box("Chairman Introductions and Instructions", 0.10, 0.25, 0.31),
    ]
    text, confs = ocr.reconstruct_page(boxes, preserve_tables=True)
    lines = text.splitlines()
    assert len(confs) == len(boxes)
    # Center header lines stay contiguous and unmixed with member roster names
    assert lines[:4] == [
        "Town of South Kingstown",
        "Zoning Board of Review Meeting Agenda",
        "Wednesday, December 16, 2026 at 7:00 PM",
        "180 High Street, Wakefield, RI 02879",
    ]
    assert lines[4:8] == [
        "Robert Cagnetta, Chair",
        "Thomas Daniels, Vice Chair",
        "Arlene Hicks, Member",
        "William MacDonald, Member",
    ]
    # Hanging labels reunited cleanly on one line
    assert lines[8:] == [
        "A. Call to Order",
        "B. Chairman Introductions and Instructions",
    ]


def test_reconstruct_page_preserves_budget_table_alignment_and_rejects_overlap():
    table_boxes = [
        _box("Department", 0.08, 0.20, 0.22),
        _box("FY2026", 0.52, 0.20, 0.10),
        _box("FY2027", 0.74, 0.20, 0.10),
        _box("Public Works", 0.08, 0.23, 0.20),
        _box("$1,250,000", 0.50, 0.23, 0.14),
        _box("$1,310,000", 0.72, 0.23, 0.14),
        _box("Library Operations", 0.08, 0.26, 0.25),
        _box("$420,000", 0.50, 0.26, 0.12),
        _box("$445,500", 0.72, 0.26, 0.12),
    ]
    text, _ = ocr.reconstruct_page(table_boxes, preserve_tables=True)
    assert text.splitlines() == [
        "Department | FY2026 | FY2027",
        "Public Works | $1,250,000 | $1,310,000",
        "Library Operations | $420,000 | $445,500",
    ]

    # Overprinted/colliding numeric boxes must be rejected rather than guessed.
    colliding = [
        _box("Department", 0.08, 0.20, 0.22),
        _box("FY2026", 0.52, 0.20, 0.10),
        _box("Public Works", 0.08, 0.23, 0.20),
        _box("$1,250,000", 0.50, 0.23, 0.14),
        _box("$9,999,999", 0.52, 0.23, 0.14),
    ]
    with pytest.raises(ValueError, match="Overlapping OCR boxes"):
        ocr.reconstruct_page(colliding, preserve_tables=True)


def test_parse_vision_json_and_error_handling():
    raw = json.dumps(
        [
            [
                {
                    "text": "Town Council Agenda",
                    "confidence": 0.96,
                    "x": 0.1,
                    "y": 0.1,
                    "width": 0.4,
                    "height": 0.02,
                }
            ]
        ]
    )
    pages = ocr.parse_vision_json(raw)
    assert len(pages) == 1 and len(pages[0]) == 1
    assert pages[0][0].confidence == pytest.approx(96.0)

    with pytest.raises(ValueError, match="Invalid Apple Vision JSON"):
        ocr.parse_vision_json(b"{not-json")
    with pytest.raises(TypeError, match="Expected list of pages"):
        ocr.parse_vision_json(b"{}")


def test_ocr_pdf_vision_backend_applies_confidence_and_validation_gates(monkeypatch):
    scanned = (Path(__file__).parent / "fixtures/extraction_scanned.pdf").read_bytes()
    row = {"date": "2026-12-14", "time": "18:00"}

    good_pages = [
        [
            _box(
                "Westerly Town Council Regular Meeting Agenda",
                0.1,
                0.05,
                0.6,
                conf=97.0,
            ),
            _box("Monday, December 14, 2026 at 6:00 PM", 0.1, 0.09, 0.5, conf=96.0),
            _box("1.", 0.06, 0.16, 0.03, conf=98.0),
            _box("Call to Order", 0.10, 0.16, 0.20, conf=98.0),
        ],
        [
            _box("2.", 0.06, 0.10, 0.03, conf=95.0),
            _box("New Business and Budget Discussion", 0.10, 0.10, 0.45, conf=94.0),
            _box("3.", 0.06, 0.15, 0.03, conf=96.0),
            _box("Adjournment", 0.10, 0.15, 0.20, conf=96.0),
        ],
    ]
    monkeypatch.setattr(ocr, "run_vision", lambda pngs, timeout=60: good_pages)
    text = extraction.ocr_pdf(scanned, row, backend="vision")
    assert "1. Call to Order" in text
    assert "2. New Business and Budget Discussion" in text
    assert len(extraction.split_items(text, row)) == 3

    # Low page confidence is rejected identically to Tesseract.
    weak_pages = [
        good_pages[0],
        [_box("Smudged page text", 0.1, 0.1, 0.3, conf=45.0)],
    ]
    monkeypatch.setattr(ocr, "run_vision", lambda pngs, timeout=60: weak_pages)
    with pytest.raises(ValueError, match="Low OCR confidence on page 2"):
        extraction.ocr_pdf(scanned, row, backend="vision")


def test_run_vision_subprocess_errors(monkeypatch):
    monkeypatch.setattr(
        ocr, "ensure_vision_binary", lambda cache_dir=None: Path("/bin/vision")
    )
    monkeypatch.setattr(
        ocr.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            a[0], 1, stdout=b"", stderr=b"boom"
        ),
    )
    with pytest.raises(ValueError, match="Apple Vision OCR failed"):
        ocr.run_vision([b"\x89PNG"])
