from pathlib import Path

import pytest

from sca.sources.pdf import check_header, extract


def test_saved_pdf():
    data = (Path(__file__).parent / "fixtures/recreation.pdf").read_bytes()
    assert "Recreation Board Meeting" in extract(data, {"date": "2026-12-15"})
    with pytest.raises(ValueError, match="differs"):
        extract(data, {"date": "2026-12-16"})


def test_header_precedes_minutes():
    check_header("December 15, at 7 pm\nMinutes of November 6, 2026", "2026-12-15")
    with pytest.raises(ValueError, match="differs"):
        check_header("12/15/2025", "2026-12-15")


def test_error_page():
    with pytest.raises(ValueError, match="Expected"):
        extract(b"<html>Error</html>", {})


def test_overprinted_pdf_preserves_content_order():
    data = (Path(__file__).parent / "fixtures/ashaway.pdf").read_bytes()
    text = extract(data, {"date": "2026-12-15"})
    assert "BOARD OF FIRE COMMISSIONERS" in text
    assert "Motion to Adjourn" in text
