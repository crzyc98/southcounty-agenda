import json
import subprocess
from hashlib import sha256
from pathlib import Path

import pytest

from sca import extraction
from sca.editorial import SENSITIVE
from sca.extraction import extract, ocr_pdf, split_items
from sca.summaries import meeting_id

FIXTURES = Path(__file__).parent / "fixtures"
REVIEW = json.loads(Path("pilot/2026-12-14/review.json").read_text())
MEETINGS = {
    meeting_id(row["source"]): row
    for row in json.loads(Path("data/2026-12-14/meetings.json").read_text())
}

PILOT_FIXTURES = {
    "1097107": ("extraction_westerly_1097107.htm", "clerk_html", 3),
    "1097106": ("extraction_westerly_1097106.htm", "clerk_html", 24),
    "1097146": ("extraction_north_kingstown_1097146.pdf", "pdf_text", 45),
    "1097053": ("extraction_charlestown_1097053.pdf", "pdf_text", 25),
}

TSV_HEADER = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\t"
    "left\ttop\twidth\theight\tconf\ttext"
)


def pilot_row(mid: str) -> dict[str, str]:
    entry = REVIEW[mid]
    return {k: entry[k] for k in ("town", "date", "time", "body")}


def make_tsv(lines: list[str], confs: float | list[float] = 92.0) -> bytes:
    """Build a realistic Tesseract TSV payload from text lines and confidences."""
    rows = [TSV_HEADER, "1\t1\t0\t0\t0\t0\t0\t0\t200\t260\t-1\t"]
    flat_confs = confs if isinstance(confs, list) else None
    word_idx = 0
    for line_no, line in enumerate(lines, start=1):
        rows.append(f"4\t1\t1\t1\t{line_no}\t0\t0\t0\t100\t12\t-1\t")
        for word_no, word in enumerate(line.split(), start=1):
            conf = flat_confs[word_idx] if flat_confs is not None else confs
            word_idx += 1
            rows.append(
                f"5\t1\t1\t1\t{line_no}\t{word_no}\t10\t10\t20\t10\t{conf:.2f}\t{word}"
            )
    return ("\n".join(rows) + "\n").encode("utf-8")


@pytest.mark.parametrize(
    ("mid", "fixture_name", "expected_method", "expected_count"),
    [(mid, *meta) for mid, meta in PILOT_FIXTURES.items()],
)
def test_pilot_agendas_match_review_hashes_and_extract(
    mid: str, fixture_name: str, expected_method: str, expected_count: int
):
    content = (FIXTURES / fixture_name).read_bytes()
    assert sha256(content).hexdigest() == REVIEW[mid]["sha256"]

    row = pilot_row(mid)
    result = extract(content, row)

    assert set(result) == {"text", "items", "method"}
    assert result["method"] == expected_method
    assert result["text"] == MEETINGS[mid]["agenda_text"]
    assert isinstance(result["items"], list)
    assert len(result["items"]) == expected_count
    assert all(isinstance(item, str) and item.strip() for item in result["items"])
    # Deterministic on repeated runs.
    assert extract(content, row) == result

    norm_text = " ".join(result["text"].split())
    for quote in REVIEW[mid]["preview"]["evidence"]:
        assert " ".join(quote.split()) in norm_text

    # No running page footers or post-adjournment boilerplate leak into items.
    for forbidden in (
        "DOCKET OF THE TOWN COUNCIL",
        "Page 1",
        "Page 2",
        "Page 3",
        "42-46-6(b)",
        "INTERPRETER",
        "Westerly Sun",
        "POSITIONS AVAILABLE",
        "ClerkBase",
    ):
        assert all(forbidden not in item for item in result["items"])


def test_westerly_special_items():
    content = (FIXTURES / "extraction_westerly_1097107.htm").read_bytes()
    result = extract(content, pilot_row("1097107"))
    assert result["items"] == [
        "1. CALL TO ORDER",
        "2. NEW BUSINESS — a. Joint Pre-Budget Meeting with School Committee Pursuant to RIGL §16-2-21(a)",
        "3. ADJOURNMENT",
    ]


def test_westerly_regular_nested_structure():
    content = (FIXTURES / "extraction_westerly_1097106.htm").read_bytes()
    items = extract(content, pilot_row("1097106"))["items"]

    assert items[0].startswith("1. CALL TO ORDER")
    assert items[-1] == "12. ADJOURNMENT"

    fiscal = next(i for i in items if "b. Fiscal Matters" in i)
    assert fiscal.startswith("5. CONSENT CALENDAR — b. Fiscal Matters")
    assert "$19,108.35" in fiscal and "$29,476.11" in fiscal

    # Four-level nesting under 5.c keeps 2. Interviews a..e inside 5.c.
    resign = next(i for i in items if "c. Resignations and Appointments" in i)
    assert "d. Probate Court Judge" in resign
    assert not any(i.startswith("5. CONSENT CALENDAR — d.") for i in items)

    elderly = next(i for i in items if "Exemption for Elderly" in i)
    assert elderly.startswith("8. NEW BUSINESS — a. Proposed Ordinance")

    exec_item = next(i for i in items if "Pending Litigation" in i)
    assert exec_item == (
        "11. POSSIBLE EXECUTIVE SESSION — a) 42-25-5(a)(2) Pending Litigation - Updates"
    )


def test_north_kingstown_roman_sections_and_numbering():
    content = (FIXTURES / "extraction_north_kingstown_1097146.pdf").read_bytes()
    items = extract(content, pilot_row("1097146"))["items"]

    assert items[0] == "1 Call to Order"
    assert items[2].startswith("3 Executive Session\n3a. Executive Session")
    assert "Subsection (2) - Litigation" in items[2]
    assert items[4].startswith("I. SPECIAL BUSINESS — 5 Joint Meeting")
    assert items[10].startswith("III. PUBLIC HEARING — 11 Second Reading")
    assert "Land Use Table" in items[10]
    assert "Data Centers" in items[10]
    assert items[12].startswith(
        "IV. CONSENT AGENDA – Items 13 thru 29 — 13 Approval of Minutes"
    )
    assert items[28].startswith(
        "IV. CONSENT AGENDA – Items 13 thru 29 — 29 First Reading"
    )
    assert items[29].startswith(
        "V. NEW BUSINESS — 30 Alcoholic Beverage License Limits"
    )
    assert items[-1] == "VI. ADJOURNMENT"


def test_charlestown_caps_sections_and_consent_items():
    content = (FIXTURES / "extraction_charlestown_1097053.pdf").read_bytes()
    items = extract(content, pilot_row("1097053"))["items"]

    assert items[0] == "CALL TO ORDER, Pledge of Allegiance"
    assert items[1] == "ROLL CALL"
    assert items[-1] == "ADJOURNMENT"

    consent = [i for i in items if i.startswith("CONSENT AGENDA — ")]
    assert len(consent) == 5
    assert "1. November 9, 2026 (Executive Session)" in consent[0]
    assert "2. November 9, 2026 (Regular Session)" in consent[0]
    assert "$2,898.71" in consent[3]

    license_item = next(i for i in items if "HUNGRY HAVEN" in i)
    assert license_item.startswith("LICENSES AND PERMITS — A.")

    ord_item = next(i for i in items if "Ordinance #438" in i)
    assert ord_item.startswith("ORDINANCES AND RESOLUTIONS — A.")
    assert "Battery Energy Storage Systems" in ord_item


NK_BOARDS = FIXTURES / "nk_boards"


def test_north_kingstown_planning_numbered_dotted_items():
    content = (NK_BOARDS / "planning_1097013.pdf").read_bytes()
    row = {"town": "North Kingstown", "date": "2026-12-15", "time": "18:30"}
    result = extract(content, row)
    items = result["items"]

    assert result["method"] == "pdf_text"
    assert len(items) == 11
    assert items[0] == "1 Call to Order"
    assert items[2].startswith("3 General Business — 3.a Development plan review")
    # "3. c" in the PDF is normalized to "3.c"; the page footer does not leak.
    assert items[4].startswith("3 General Business — 3.c Discussion and Possible")
    assert items[4].endswith("(Uniform Regulations).")
    assert (
        items[6]
        == "3 General Business — 3.e Surety Reduction: The Preserve at Rolling Greens"
    )
    assert items[7] == "4 Administrative Actions Report"
    assert items[9] == "5 Minutes — 5.b December 3, 2026 Site Visit"
    assert items[-1] == "6 Adjournment"
    assert not any("DOCKET" in i or "COMMISSION" in i for i in items)

    with pytest.raises(ValueError, match="differs"):
        extract(content, {**row, "time": "19:00"})
    with pytest.raises(ValueError, match="differs"):
        extract(content, {**row, "date": "2026-12-08"})


def test_north_kingstown_zoning_numbered_dotted_items():
    content = (NK_BOARDS / "zoning_1096498.pdf").read_bytes()
    row = {"town": "North Kingstown", "date": "2026-12-08", "time": "18:00"}
    items = extract(content, row)["items"]

    assert len(items) == 7
    assert items[0] == "1 Call to Order"
    assert items[3] == "4 Minutes — 4.a November 10, 2026"
    assert items[4] == "5 New Business"
    assert items[5].startswith("6 Old Business — 6.a Request by Bob Mohr")
    # The footer wraps differently on each page and is still removed.
    assert items[5].endswith("(continued from 11/10/2026).")
    assert items[-1] == "7 Adjournment"

    with pytest.raises(ValueError, match="differs"):
        extract(content, {**row, "time": "18:30"})


def test_north_kingstown_school_roman_lettered_items():
    content = (NK_BOARDS / "school_1097180.pdf").read_bytes()
    row = {"town": "North Kingstown", "date": "2026-12-15", "time": "19:00"}
    items = extract(content, row)["items"]

    assert len(items) == 26
    # The 6:30 PM executive session before section I stays one separate item.
    assert items[0].startswith("6:30 PM - Executive Session")
    assert "job performance" in items[0] and "Wickford Middle School" in items[0]
    assert (
        items[1]
        == "I. Meeting Organization — A. Call to Order to Reconvene into Open Session"
    )
    assert (
        items[5]
        == "II. Presentations/Recognitions — II.A Presentation on Fall Athletic's Teams"
    )
    personnel = [i for i in items if i.startswith("VIII.E. Personnel Items — ")]
    assert [p.split(" — ")[1] for p in personnel] == [
        "VIII.A Leave of Absence – Teacher Assistant to Serve as a Long-Term Substitute Teacher",
        "VIII.B Leave of Absence Request of Certified Employee A",
    ]
    for sensitive in (items[0], *personnel):
        assert SENSITIVE.search(sensitive)
    assert items[21] == (
        "XII. Unfinished Business — XII.D Fiscal Year 28 Budget Calendar - "
        "Potential Addition of Meeting"
    )
    # Split labels are rejoined and attachment file names are dropped.
    assert items[22].startswith("XIII. New Business — XIII.A North Kingstown High")
    assert items[24].startswith("XIV. Correspondence This agenda item")
    assert items[-1] == "XV. Adjourn"
    assert not any(".pdf" in i or "Attachments" in i or "Educate" in i for i in items)

    # The 6:30 PM executive session is later in the header than the 7:00 PM meeting.
    with pytest.raises(ValueError, match="differs"):
        extract(content, {**row, "time": "18:30"})


NARRAGANSETT_BOARDS = FIXTURES / "narragansett_boards"


def test_narragansett_planning_dotted_lettered_items():
    content = (NARRAGANSETT_BOARDS / "planning_1096956.pdf").read_bytes()
    row = {"town": "Narragansett", "date": "2026-12-15", "time": "18:00"}
    result = extract(content, row)
    items = result["items"]

    assert result["method"] == "pdf_text"
    assert len(items) == 20
    assert items[0] == (
        "A. ADMINISTRATIVE MATTERS — A.1 Vote to Appoint: Temporary Chair for the evening."
    )
    assert items[13] == "B. APPROVAL OF MINUTES — B.8 December 3, 2026"
    # Each named applicant is its own item.
    assert items[16].startswith("E. NEW BUSINESS — E.1 Request for Amendment")
    assert items[16].endswith("Applicant: Fliegauf, Plat M, Lot 167-113, 37 Shore Road")
    assert items[17] == (
        "F. SITE REVIEWS — F.1 Marinelli, Plat N-S, Lot 613, 265 Bonnet Point Road"
    )
    # The page footer between G.1's lines does not leak.
    assert items[18] == (
        "G. REPORTS FROM STAFF / BOARD — G.1 Planning Board Liaison Updates:\n"
        "Coastal Access Improvement Committee (CAIC) Land Conservancy Trust (LCT)"
    )
    assert items[-1].startswith("G. REPORTS FROM STAFF / BOARD — G.2 Legislative")
    assert not any("Town Hall" in i or "Interpreters" in i for i in items)

    with pytest.raises(ValueError, match="differs"):
        extract(content, {**row, "time": "18:30"})
    with pytest.raises(ValueError, match="differs"):
        extract(content, {**row, "date": "2026-12-17"})


def test_narragansett_zoning_dotted_lettered_items():
    content = (NARRAGANSETT_BOARDS / "zoning_1096940.pdf").read_bytes()
    row = {"town": "Narragansett", "date": "2026-12-17", "time": "18:30"}
    items = extract(content, row)["items"]

    assert len(items) == 18
    assert items[0] == (
        "A. ADMINISTRATIVE MATTERS — A.1 Comprehensive Plan Update: Status Report"
    )
    appeals = [i for i in items if i.startswith("C. APPEALS — ")]
    hearings = [i for i in items if i.startswith("D. PUBLIC HEARINGS — ")]
    assert [i.split(" — ")[1][:3] for i in appeals] == [f"C.{n}" for n in range(1, 8)]
    assert len(hearings) == 3
    # C.5 runs across the page break; the footer is dropped and the item kept whole.
    assert appeals[4].endswith("16 Pocono Road (Plat L-1, Lots 4 & 250)")
    assert items[-1].startswith("D. PUBLIC HEARINGS — D.3 Rossoni, Plat N-R")
    assert items[-1].endswith("five bedrooms at the above referenced property.")
    assert not any("Town Hall" in i or "Interpreters" in i for i in items)

    with pytest.raises(ValueError, match="differs"):
        extract(content, {**row, "time": "18:00"})


def test_narragansett_school_roman_restarting_numbers():
    content = (NARRAGANSETT_BOARDS / "school_1096612.pdf").read_bytes()
    row = {"town": "Narragansett", "date": "2026-12-16", "time": "19:00"}
    items = extract(content, row)["items"]

    assert len(items) == 23
    # The 6:30 PM executive session announced in the header is its own item.
    assert items[0].startswith("Executive session at 6:30 PM")
    assert items[0].endswith("(2) Discussions relating Legal Matters.")
    assert items[1] == "I. CALL TO ORDER"
    assert items[3] == "III. SEAL EXECUTIVE SESSION MINUTES"
    assert items[4] == "IV. REPORT OF EXECUTIVE SESSION VOTES"
    assert items[6] == "VI. ORAL REPORTS — 1. Student Liaison Report"
    # Lettered lines under a numbered item are separate items under both parents.
    assert items[9] == (
        "VII. CONSENT AGENDA — 1. Minutes — A. November 18, 2026 | "
        "Executive Session (Limited Distribution)"
    )
    assert items[10].startswith("VII. CONSENT AGENDA — 1. Minutes — B. November 18")
    assert items[13] == "VII. CONSENT AGENDA — 2. Reports — C. Maintenance Report"
    assert items[14] == "VIII. BUDGET REPORT"
    # Numbering restarts at 1 in each section.
    assert items[15] == (
        "IX. SCHOOL COMMITTEE BUSINESS — 1. Approval of NHS Disney Music Trip "
        "in Spring of 2028"
    )
    assert items[-1] == "XII. ADJOURNMENT"
    assert [i for i in items if SENSITIVE.search(i)] == [
        items[0],
        items[3],
        items[4],
        items[9],
    ]
    assert not any("Any changes" in i for i in items)

    # The 6:30 PM executive session is later in the header than the 7:00 PM meeting.
    with pytest.raises(ValueError, match="differs"):
        extract(content, {**row, "time": "18:30"})


def test_other_known_and_unstructured_formats():
    rec = extract(
        (FIXTURES / "recreation.pdf").read_bytes(),
        {
            "town": "New Shoreham",
            "body": "Block Island Recreation Board",
            "date": "2026-12-15",
            "time": "08:15",
        },
    )
    assert rec["method"] == "pdf_text"
    assert len(rec["items"]) == 12
    assert rec["items"][0] == "1. Public Comment"

    richmond = extract(
        (FIXTURES / "clerk-richmond-dec15_26ag.htm").read_bytes(),
        {
            "town": "Richmond",
            "body": "Richmond Town Council",
            "date": "2026-12-15",
            "time": "18:00",
        },
    )
    assert richmond["method"] == "clerk_html"
    assert richmond["items"][0] == "A. CALL TO ORDER"
    assert any(i.startswith("D. PUBLIC HEARING — 1)") for i in richmond["items"])

    ashaway = extract(
        (FIXTURES / "ashaway.pdf").read_bytes(),
        {
            "town": "Hopkinton",
            "body": "Ashaway Fire District",
            "date": "2026-12-15",
            "time": "18:00",
        },
    )
    assert ashaway["method"] == "pdf_text"
    assert ashaway["items"] == []


def test_split_items_empty_and_unstructured():
    assert split_items("") == []
    assert split_items("   \n\n  ") == []
    assert split_items("Notice of meeting on December 14, 2026 at Town Hall.") == []


def test_rejects_bad_inputs_and_mismatched_metadata(monkeypatch):
    row = pilot_row("1097146")
    nk_pdf = (FIXTURES / "extraction_north_kingstown_1097146.pdf").read_bytes()
    westerly_html = (FIXTURES / "extraction_westerly_1097107.htm").read_bytes()

    with pytest.raises(ValueError, match="Empty"):
        extract(b"", row)
    with pytest.raises(ValueError, match="Empty"):
        extract(b"   \n ", row)
    with pytest.raises(ValueError, match="Unsupported"):
        extract(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", row)
    with pytest.raises(ValueError, match="Unreadable PDF"):
        extract(b"%PDF-1.4\nnot valid pdf data", row)
    with pytest.raises(ValueError, match="date"):
        extract(nk_pdf, {"town": "North Kingstown", "body": "Town Council"})
    with pytest.raises(ValueError, match="time"):
        extract(
            westerly_html,
            {"town": "Westerly", "body": "Town Council", "date": "2026-12-14"},
        )

    # Wrong date on a clean text PDF must NOT trigger OCR fallback.
    ocr_called = False

    def fail_ocr(*_args, **_kwargs):
        nonlocal ocr_called
        ocr_called = True
        raise AssertionError("OCR should not run on wrong-date text PDF")

    monkeypatch.setattr(extraction, "ocr_pdf", fail_ocr)
    with pytest.raises(ValueError, match="differs"):
        extract(nk_pdf, {**row, "date": "2026-12-15"})
    with pytest.raises(ValueError, match="differs"):
        extract(nk_pdf, {**row, "time": "19:00"})
    assert not ocr_called

    # Same-day ClerkBase time mismatch.
    with pytest.raises(ValueError, match="18:00"):
        extract(westerly_html, pilot_row("1097106"))

    # Poor-quality HTML (too few words / symbol soup / corrupted replacement chars).
    stub_html = b"<html><body><p>December 14, 2026 6:00 p.m.</p></body></html>"
    with pytest.raises(ValueError, match="Insufficient|Poor"):
        extract(stub_html, pilot_row("1097106"))

    noisy_html = (
        "<html><body><p>December 14, 2026 6:00 p.m. "
        + "\ufffd" * 40
        + " Westerly Town Council meeting agenda notice</p></body></html>"
    ).encode()
    with pytest.raises(ValueError, match="Corrupted"):
        extract(noisy_html, pilot_row("1097106"))


def test_ocr_fallback_renders_pdf_and_splits_items(monkeypatch):
    scanned = (FIXTURES / "extraction_scanned.pdf").read_bytes()
    row = pilot_row("1097106")
    calls = []

    page1_tsv = make_tsv(
        [
            "REGULAR MEETING WESTERLY TOWN COUNCIL",
            "Monday December 14, 2026 6:00 P.M.",
            "1. CALL TO ORDER",
            "2. NEW BUSINESS",
            'a. Proposed "Zoning" Ordinance Amendment Discussion and Action',
        ],
        confs=91.5,
    )
    page2_tsv = make_tsv(
        [
            "b. Annual Town Council Meeting Schedule Review",
            "3. ADJOURNMENT",
        ],
        confs=88.0,
    )
    payloads = iter([page1_tsv, page2_tsv])

    def fake_run(cmd, *, input, capture_output, timeout, check):
        calls.append((cmd, input, capture_output, timeout, check))
        assert cmd == ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "4", "tsv"]
        assert input.startswith(b"\x89PNG\r\n\x1a\n")
        assert capture_output is True and check is False
        return subprocess.CompletedProcess(cmd, 0, stdout=next(payloads), stderr=b"")

    monkeypatch.setattr(extraction.subprocess, "run", fake_run)
    result = extract(scanned, row)

    assert len(calls) == 2
    assert result["method"] == "pdf_ocr"
    assert '"Zoning"' in result["text"]
    assert result["items"] == [
        "1. CALL TO ORDER",
        '2. NEW BUSINESS — a. Proposed "Zoning" Ordinance Amendment Discussion and Action',
        "2. NEW BUSINESS — b. Annual Town Council Meeting Schedule Review",
        "3. ADJOURNMENT",
    ]


@pytest.mark.parametrize("strict", [True, False])
def test_ocr_handles_blank_second_page(monkeypatch, strict):
    scanned = (FIXTURES / "extraction_scanned.pdf").read_bytes()
    row = pilot_row("1097107")
    payloads = iter(
        [
            make_tsv(
                [
                    "SPECIAL MEETING WESTERLY TOWN COUNCIL",
                    "Monday December 14, 2026 5:30 P.M.",
                    "1. CALL TO ORDER",
                    "2. NEW BUSINESS",
                    "a. Joint Pre-Budget Meeting with School Committee",
                    "3. ADJOURNMENT",
                ],
                confs=90.0,
            ),
            (TSV_HEADER + "\n").encode("utf-8"),
        ]
    )

    monkeypatch.setattr(
        extraction.subprocess,
        "run",
        lambda cmd, **_: subprocess.CompletedProcess(
            cmd, 0, stdout=next(payloads), stderr=b""
        ),
    )
    if strict:
        with pytest.raises(ValueError, match="No readable OCR text on page 2"):
            ocr_pdf(scanned, row, require_all_pages=True)
        return
    result = extract(scanned, row)
    assert result["method"] == "pdf_ocr"
    assert len(result["items"]) == 3


@pytest.mark.parametrize(
    ("page_tsvs", "match"),
    [
        # Overall low confidence on both pages.
        (
            [
                make_tsv(
                    ["Westerly Town Council December 14, 2026 6:00 P.M."], confs=62.0
                ),
                make_tsv(["1. CALL TO ORDER 2. ADJOURNMENT"], confs=64.0),
            ],
            "Low OCR confidence",
        ),
        # Page 1 crisp, page 2 smudged below per-page floor (overall mean would exceed 70).
        (
            [
                make_tsv(
                    [
                        "Westerly Town Council Regular Meeting Agenda December 14, 2026 6:00 P.M.",
                        "1. CALL TO ORDER",
                    ],
                    confs=96.0,
                ),
                make_tsv(["2. NEW BUSINESS 3. ADJOURNMENT"], confs=52.0),
            ],
            "page 2",
        ),
        # High mean overall (>=70), but >25% of words are low-confidence (<50).
        (
            [
                make_tsv(
                    ["Westerly Town Council December 14, 2026 6:00 P.M."],
                    confs=[98.0, 98.0, 98.0, 98.0, 98.0, 98.0, 40.0, 40.0],
                ),
                make_tsv(
                    ["1. CALL TO ORDER 2. ADJOURNMENT"],
                    confs=[98.0, 98.0, 98.0, 40.0, 40.0, 40.0],
                ),
            ],
            "Too many low-confidence",
        ),
        # OCR produces wrong meeting date.
        (
            [
                make_tsv(
                    [
                        "Westerly Town Council Regular Meeting December 15, 2026 6:00 P.M."
                    ],
                    confs=93.0,
                ),
                make_tsv(["1. CALL TO ORDER 2. ADJOURNMENT"], confs=93.0),
            ],
            "differs",
        ),
        # OCR produces wrong meeting time.
        (
            [
                make_tsv(
                    [
                        "Westerly Town Council Regular Meeting December 14, 2026 7:00 P.M."
                    ],
                    confs=93.0,
                ),
                make_tsv(["1. CALL TO ORDER 2. ADJOURNMENT"], confs=93.0),
            ],
            "differs",
        ),
        # OCR produces no words.
        (
            [(TSV_HEADER + "\n").encode(), (TSV_HEADER + "\n").encode()],
            "no readable text",
        ),
        # Unexpected TSV header.
        (
            [b"wrong\theader\n1\t2\n", b"wrong\theader\n1\t2\n"],
            "Unexpected tesseract TSV",
        ),
    ],
)
def test_ocr_confidence_and_quality_gates_reject(monkeypatch, page_tsvs, match):
    scanned = (FIXTURES / "extraction_scanned.pdf").read_bytes()
    payloads = iter(page_tsvs)
    monkeypatch.setattr(
        extraction.subprocess,
        "run",
        lambda cmd, **_: subprocess.CompletedProcess(
            cmd, 0, stdout=next(payloads), stderr=b""
        ),
    )
    with pytest.raises(ValueError, match=match):
        extract(scanned, pilot_row("1097106"))


def test_ocr_subprocess_error_modes_and_page_limit(monkeypatch):
    scanned = (FIXTURES / "extraction_scanned.pdf").read_bytes()
    row = pilot_row("1097106")

    def raise_missing(*_args, **_kwargs):
        raise FileNotFoundError("tesseract")

    monkeypatch.setattr(extraction.subprocess, "run", raise_missing)
    with pytest.raises(ValueError, match="not installed"):
        extract(scanned, row)

    def raise_timeout(cmd, **_kwargs):
        raise subprocess.TimeoutExpired(cmd, 30)

    monkeypatch.setattr(extraction.subprocess, "run", raise_timeout)
    with pytest.raises(ValueError, match="timed out"):
        extract(scanned, row)

    monkeypatch.setattr(
        extraction.subprocess,
        "run",
        lambda cmd, **_: subprocess.CompletedProcess(
            cmd, 1, stdout=b"", stderr=b"Error opening data file"
        ),
    )
    with pytest.raises(ValueError, match="failed"):
        extract(scanned, row)

    monkeypatch.setattr(extraction, "MAX_OCR_PAGES", 1)
    with pytest.raises(ValueError, match="exceeding OCR limit"):
        ocr_pdf(scanned, row)


def test_cached_raw_scanned_state_pdf_triggers_ocr_if_present(monkeypatch):
    """When the local raw cache exists, verify Westerly's 6-page scanned SOS PDF renders."""
    raw_dir = Path("data/2026-12-14/raw")
    url = REVIEW["1097106"]["agenda_url"]
    cached = raw_dir / sha256(url.encode()).hexdigest()
    if not cached.is_file():
        pytest.skip("Local raw cache not present")

    rendered_pages = 0

    def fake_run(cmd, *, input, **_kwargs):
        nonlocal rendered_pages
        rendered_pages += 1
        assert input.startswith(b"\x89PNG\r\n\x1a\n")
        if rendered_pages == 1:
            stdout = make_tsv(
                [
                    "REGULAR MEETING WESTERLY TOWN COUNCIL",
                    "Monday December 14, 2026 6:00 P.M.",
                    "1. CALL TO ORDER",
                    "2. NEW BUSINESS",
                    "a. Tax Exemption Ordinance Discussion",
                    "3. ADJOURNMENT",
                ],
                confs=90.0,
            )
        else:
            stdout = (TSV_HEADER + "\n").encode()
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr=b"")

    monkeypatch.setattr(extraction.subprocess, "run", fake_run)
    result = extract(cached.read_bytes(), pilot_row("1097106"))
    assert rendered_pages == 6
    assert result["method"] == "pdf_ocr"
    assert len(result["items"]) == 3


def test_short_roman_agenda_with_bare_letters():
    """A joint meeting agenda with one lettered item per section (#111)."""
    path = next(Path("pilot/text").glob("31745d3c0983*.json"))
    items = split_items(json.loads(path.read_text())["text"])
    assert len(items) == 6
    assert items[3].startswith("IV. Special Business — A. Joint meeting")
    assert items[-1] == "VI. Adjournment"
    assert split_items("I. One\nA. Two\nsome prose\nII. Three") == []


def test_hopkinton_council_reads_both_agendas_in_one_filing():
    """The outgoing council meets first, then the new one is sworn in (#37)."""
    text = (FIXTURES / "councils/hopkinton-2026-12-07.txt").read_text()
    items = split_items(text)
    assert len(items) == 17
    assert items[2].startswith("CONSENT AGENDA — Approve Town Council Meeting Minutes")
    assert items[3].startswith("VACANCIES AND APPOINTMENTS — 1. Discuss")
    assert items[8] == "Nomination and election of Council Vice President."
    assert [item[:17] for item in items[12:15]] == [
        f"NEW BUSINESS — {number}." for number in (1, 2, 3)
    ]
    assert items[-1] == "ADJOURNMENT"
    assert not any("MOTION TO" in item or "Posting" in item for item in items)
    # A special meeting wraps its title after "SPECIAL".
    special = text.replace("COUNCIL MEETING –", "COUNCIL SPECIAL\nMEETING –")
    assert split_items(special) == items


def test_exeter_council_scan_keeps_numbered_sections_and_letters():
    """Saved scan text. Lawsuits and aid applicants were removed from it (#37)."""
    text = (FIXTURES / "councils/exeter-2026-10-05-ocr.txt").read_text()
    items = split_items(text)
    assert len(items) == 28
    new_business = [item for item in items if item.startswith("No. 9: NEW BUSINESS")]
    assert [item.split(" — ")[1][:2] for item in new_business] == [
        "A.",
        "B.",
        "C.",
        "D.",
        "E.",
        "F.",
    ]
    # The scan reads these two labels as "KE," and "BE."
    assert new_business[4].endswith(
        "E. 742 TEN ROD ROAD: AWARDING OF BID; TOWN HALL RENOVATIONS"
    )
    assert new_business[5].endswith("F. CHRISTMAS TREE LIGHTING: RELOCATION")
    assert "No. 8: PUBLIC COMMENT" in items
    assert any(item.startswith("No. 11: COMMUNICATIONS") for item in items)
    assert items[-1] == "No. 13: ADJOURNMENT"
    assert not any("Page " in item or "Gun Club" in item for item in items)


@pytest.mark.parametrize("lost", ["No, 9: NEW BUSINESS:\n", "Noe. 13: ADJOURNMENT\n"])
def test_exeter_council_rejects_an_agenda_with_an_unread_heading(lost):
    text = (FIXTURES / "councils/exeter-2026-10-05-ocr.txt").read_text()
    assert lost in text
    assert split_items(text.replace(lost, "")) == []


def test_chariho_school_committee_reads_every_section_and_letter():
    """Saved text. Students, teachers and lawsuit parties were replaced (#37)."""
    text = (FIXTURES / "schools/chariho-2026-12-08.txt").read_text()
    items = split_items(text)
    assert len(items) == 31
    business = [item for item in items if item.startswith("IX. Business — ")]
    assert [item[15] for item in business] == list("ABCDEFGH")
    assert business[4].endswith("E. Discussion and vote for increase in lunch prices")
    assert items[5].endswith(
        "1. Election of Chairperson\n2. Election of Vice Chairperson"
    )
    # Recognitions name students, and the calendar is not business.
    assert "VII. Recognitions" in items
    assert "XI. Reports — C. Coming Events" in items
    assert not any("Student Gr." in item or "Lion King" in item for item in items)
    assert all(SENSITIVE.search(item) for item in items if "Sample Parent" in item)
    assert items[-1] == "XIII. Adjournment"


@pytest.mark.parametrize(
    "lost", ["IX. Business", "C. Discussion of School Committee", "XIII. Adjournment"]
)
def test_chariho_rejects_an_agenda_with_an_unread_label(lost):
    text = (FIXTURES / "schools/chariho-2026-12-08.txt").read_text()
    assert lost in text
    assert split_items(text.replace(lost, lost.split(" ", 1)[1])) == []


def test_teacher_contract_suspensions_are_sensitive():
    assert SENSITIVE.search("Approval of suspension of teacher contracts due to budget")
    assert not SENSITIVE.search("Approval of teacher make-up days for School Year 2026")
