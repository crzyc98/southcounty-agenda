"""South Kingstown School Committee, state filing 1096839."""

from pathlib import Path

import pytest

from sca.editorial import sensitive_item
from sca.extraction import extract

SCHOOL = (Path(__file__).parent / "fixtures/sk_boards/school.pdf").read_bytes()
ROW = {"date": "2026-12-08", "time": "17:00"}


def test_school_boarddocs_keeps_section_context_and_wrapped_items():
    result = extract(SCHOOL, ROW)
    assert result["method"] == "pdf_text"
    items = result["items"]
    assert len(items) == 21
    assert items[0] == "1. 5:00 PM - Open Session - Business — A. Call to Order"
    assert items[2].startswith("2. Executive Session — A.")
    assert "Negotiations - SKESP" in items[2]
    assert items[3].startswith("3. 6:00 PM - Reconvene Open Session")
    assert "WESTERLY PUBLIC SCHOOLS" in items[10]
    assert "Homeschool Requests" in items[11]
    assert "Personnel Actions" in items[12]
    assert all(
        sensitive_item("South Kingstown School Committee", items[i])
        for i in (2, 5, 6, 8, 11, 12, 13)
    )
    assert items[14].startswith("7. School Committee Business — B.")
    assert items[19].endswith("Field/Stadium Complex at Curtis Corner")
    assert items[-1] == "8. Adjournment"
    assert "boarddocs" not in " ".join(items).lower()


@pytest.mark.parametrize("clock", ["14:34", "18:00"])
def test_school_boarddocs_rejects_export_and_reconvening_times(clock):
    with pytest.raises(ValueError, match="5:00 PM"):
        extract(SCHOOL, {**ROW, "time": clock})


def test_school_boarddocs_still_checks_meeting_date():
    with pytest.raises(ValueError, match="First date"):
        extract(SCHOOL, {**ROW, "date": "2026-12-03"})
