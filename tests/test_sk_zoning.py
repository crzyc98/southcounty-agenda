"""South Kingstown zoning filing 1096915, including OCR label ambiguities."""

from pathlib import Path

from bs4 import BeautifulSoup

from sca import extraction
from sca.sources import ri

SAVED = Path(__file__).parent / "fixtures" / "sk_boards"


def test_zoning_ocr_preserves_individual_cases(monkeypatch):
    detail = BeautifulSoup((SAVED / "zoning-detail.html").read_bytes(), "html.parser")
    assert detail.select_one("#HdnCancelMeetingFlag")["value"] == "0"
    assert ri.agenda_url(detail).endswith("573389.pdf")
    # Replay verified OCR output without requiring Tesseract on CI.
    row = {"date": "2026-12-16", "time": "19:00"}
    pdf = (SAVED / "zoning.pdf").read_bytes()

    def replay(content, meeting):
        assert content == pdf and meeting == row
        return (SAVED / "zoning-ocr.txt").read_text()

    monkeypatch.setattr(extraction, "ocr_pdf", replay)
    result = extraction.extract(pdf, row)
    assert result["method"] == "pdf_ocr"
    items = result["items"]
    assert len(items) == 8
    assert items[0] == "A. Call to Order"
    assert "Introductions" in items[1]
    for case, identifier in zip(items[2:5], ["26-4:", "26-35:", "26-42:"], strict=True):
        assert case.startswith("C. Agenda Items — ")
        assert identifier in case and case.count(" - Application") == 1
    assert "Attendance" in items[5]
    assert "Approval" in items[6]
    assert items[7].endswith("Adjournment")
    assert all("Posted on" not in item for item in items)


def test_numbered_agenda_items_remain_separate():
    lines = "A. Call to Order\nB. Roll call\nC. Agenda Items\n1. First\n2. Second"
    assert extraction.split_items(lines)[-2:] == [
        "C. Agenda Items — 1. First",
        "C. Agenda Items — 2. Second",
    ]
