"""Extract verified council agenda text and split deterministic agenda items.

Uses the existing ClerkBase HTML and pdfplumber text adapters where suitable,
and falls back to confidence-gated local Tesseract OCR (via subprocess on pages
rendered with pdfplumber) when a PDF lacks a readable text layer.
"""

from __future__ import annotations

import re
import subprocess
from collections import Counter
from io import BytesIO

import pdfplumber

from sca import ocr
from sca.sources import clerk, docx, pdf

OCR_RESOLUTION = 300
OCR_TIMEOUT = 30
MAX_OCR_PAGES = 25
MIN_OCR_CONFIDENCE = 70.0
MIN_OCR_PAGE_CONFIDENCE = 60.0
LOW_WORD_CONFIDENCE = 50.0
MAX_LOW_CONF_SHARE = 0.25

MIN_WORDS = 8
MIN_ALPHA_RATIO = 0.50
MAX_REPLACEMENT_RATIO = 0.02

_OCR_TRIGGERS = (
    "images without readable text",
    "Garbled PDF text",
    "Garbled agenda text",
    "Insufficient readable PDF text",
    "Insufficient readable agenda text",
    "Corrupted characters",
    "Poor text quality",
)
_HTML_MARKERS = (b"<html", b"<!doctype", b"<body", b"<div", b"<p", b"<table", b"<head")

_PAGE_MARKER = re.compile(
    r"^(?:page\s+\d+(?:\s+of\s+\d+)?|-?\s*\d{1,3}\s*-?)$",
    re.IGNORECASE,
)
_TRAILING_PAGE_NUM = re.compile(r"\s+\d{1,3}$")
_LONG_PAREN = re.compile(r"\s*\([^)]{31,}\)")
_ADJOURNMENT = re.compile(
    r"^(?:(?:[IVX]+|\d{1,2}|[A-Z])[.)]\s+|\d{1,2}\s+)?"
    r"(?:motion\s+to\s+)?adjourn(?:ment)?[.:]?$",
    re.IGNORECASE,
)

_ROMAN_NUMERALS = (
    "I",
    "II",
    "III",
    "IV",
    "V",
    "VI",
    "VII",
    "VIII",
    "IX",
    "X",
    "XI",
    "XII",
)
_ROMAN_SECTION = re.compile(
    rf"^({'|'.join(_ROMAN_NUMERALS)})\.\s+([A-Z][A-Z\s,&/]{{2,}}(?:\s*[–—\-:]\s*.*)?)$"
)
_SEQ_NUM_ITEM = re.compile(r"^(\d{1,2})\.?\s+(\S.*)$")
_TOP_NUM_SECTION = re.compile(r"^(\d{1,2})\.\s+(.+)$")
_BOARDDOCS_STAMP = re.compile(
    r"^\d{1,2}/\d{1,2}/\d{2}, \d{1,2}:\d{2} [AP]M BoardDocs®? Pro$",
    re.MULTILINE,
)
_SUB_LOWER = re.compile(r"^([a-z])[.)]\s+(.+)$")
_SUB_NUM = re.compile(r"^(\d{1,2})[.)]\s+(.+)$")
_CAPS_ITEM = re.compile(r'^(?:["“”]CA["“”]\s+)?([A-Z])[.)]\s+(.+)$')
_TOP_UPPER = re.compile(r"^([A-Z])[.)]\s+(.+)$")
_DOTTED_ITEM = re.compile(r"^([A-Z])\.(\d{1,2})\s+(\S.*)$")
_DOTTED_SECTION = re.compile(r"^([A-Z])\s?\.\s+([A-Z][A-Z /&',-]+)$")
_NUM_DOTTED_SUB = re.compile(r"^(\d{1,2})\s?\.\s?([a-z])\s+(\S.*)$")
_ROMANS = (*_ROMAN_NUMERALS, "XIII", "XIV", "XV", "XVI", "XVII", "XVIII", "XIX", "XX")
_ROMAN_ANY = re.compile(r"^([IVX]+)\.\s*(\S.*)$")
_ROMAN_SUB = re.compile(r"^([IVX]+)\.([A-Z])(?:\s+(\S.*))?$")
_ATTACHMENTS = re.compile(r"^attachments:$", re.IGNORECASE)
_FILE_NAME = re.compile(r"\.(?:pdf|docx?|xlsx?|pptx?)$", re.IGNORECASE)
_END_MARKER = re.compile(r"^end of consent(?: agenda)?$", re.IGNORECASE)

_EXETER_SECTION = re.compile(
    r"^\W{0,2}No\w?\W{0,3}_?\s*([\dIJilf]{1,2})\s?[:;.,]{0,2}\s+([A-Z]{3,}.*)$"
)
_EXETER_LETTER = re.compile(r"^_?([A-Z]|[A-Z]E)[.,]\s+(\S.*)$")
_EXETER_FOOTER = re.compile(r"^Exeter Town Council .*Agenda, .*Page \d+ of \d+$")
_HOPKINTON_START = re.compile(r"^(?:\d{1,2}:\d{2} [AP]\.M\. )?Call to Order\b")
# Capitals only, and never the wrapped end of an address such as "RI 02804."
_HOPKINTON_HEADING = re.compile(r"^(?=.*[A-Z]{4})[A-Z\d][A-Z\d &’'/,()-]+:?$")
_HOPKINTON_MOTION = re.compile(
    r"\bMOTION TO (?:APPROVE CONSENT AGENDA|SIT AS|ADJOURN AS).*$"
)
_HOPKINTON_PARENT = re.compile(r"^(?:PUBLIC )?HEARINGS?$")

_KNOWN_SECTIONS = (
    "CALL TO ORDER",
    "ROLL CALL",
    "PLEDGE OF ALLEGIANCE",
    "INVOCATION",
    "PROCLAMATIONS",
    "RECOGNITIONS",
    "PRESENTATIONS",
    "PUBLIC HEARING",
    "PUBLIC COMMENT",
    "CITIZENS COMMENT",
    "NEW BUSINESS",
    "OLD BUSINESS",
    "UNFINISHED BUSINESS",
    "SPECIAL BUSINESS",
    "CONSENT AGENDA",
    "CONSENT CALENDAR",
    "APPOINTMENTS",
    "RESIGNATIONS",
    "LICENSES",
    "PERMITS",
    "ORDINANCES",
    "RESOLUTIONS",
    "COMMUNICATIONS",
    "CORRESPONDENCE",
    "REPORTS",
    "ANNOUNCEMENTS",
    "EXECUTIVE SESSION",
    "CLOSED SESSION",
    "MINUTES",
    "BUDGET",
    "ADJOURNMENT",
    "ADJOURN",
)

_SUBLINE_START = re.compile(
    r"^(?:\d+[a-z]?[.)]\s+|[a-z][.)]\s+|[·•\-–—]\s+|None$"
    r"|INVOCATION\b|SALUTE\b|COUNCILORS[’']\s+RESPONSE\b)"
)


def _is_pdf(content: bytes) -> bool:
    return content.startswith(b"%PDF-")


def _is_html(content: bytes) -> bool:
    if b"\x00" in content:
        return False
    sample = content.lstrip(b"\xef\xbb\xbf \t\r\n")[:2048].lower()
    return sample.startswith(b"<") and any(marker in sample for marker in _HTML_MARKERS)


def _check_time(text: str, meeting_time: str | None) -> None:
    if not meeting_time:
        return
    hour, minute = map(int, meeting_time.split(":"))
    if _BOARDDOCS_STAMP.match(text):
        # BoardDocs prints the export time above the meeting date. The first
        # numbered section follows a long public-access notice.
        header = _BOARDDOCS_STAMP.sub("", text).split("\n2. ", 1)[0]
        found = clerk.TIME.search(header)
    else:
        found = clerk.TIME.search(text[:650])
    if not found:
        return
    parsed = (
        int(found[1]) % 12 + 12 * (found[3].lower() == "p"),
        int(found[2] or 0),
    )
    if parsed != (hour, minute):
        raise ValueError(
            f"First time in document {found[0]!r} differs from {meeting_time}"
        )


def _validate_text(text: str, row: dict) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("No readable agenda text")
    if pdf.garbled(text):
        raise ValueError("Garbled agenda text")
    non_ws = [c for c in text if not c.isspace()]
    if not non_ws:
        raise ValueError("No readable agenda text")
    if text.count("\ufffd") / len(non_ws) > MAX_REPLACEMENT_RATIO:
        raise ValueError("Corrupted characters in agenda text")
    alpha_ratio = sum(c.isalpha() for c in non_ws) / len(non_ws)
    if alpha_ratio < MIN_ALPHA_RATIO:
        raise ValueError(f"Poor text quality (alpha ratio {alpha_ratio:.2f})")
    if len(re.findall(r"[A-Za-z]{3,}", text)) < MIN_WORDS:
        raise ValueError("Insufficient readable agenda text")
    if row.get("date"):
        pdf.check_header(text, row["date"])
    _check_time(text, row.get("time"))
    return text


def _run_tesseract(png_bytes: bytes, *, timeout: int = OCR_TIMEOUT) -> str:
    try:
        proc = subprocess.run(
            # Mode 4 reads one column of lines. The default splits hanging item
            # labels, such as "A.", into a column of their own.
            ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "4", "tsv"],
            input=png_bytes,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ValueError("Tesseract OCR is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Tesseract OCR timed out") from exc
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip()
        raise ValueError(f"Tesseract OCR failed (exit {proc.returncode}): {err}")
    return proc.stdout.decode("utf-8", "replace")


def _parse_tesseract_tsv(tsv: str) -> tuple[str, list[float]]:
    raw_lines = [line for line in tsv.splitlines() if line.strip()]
    if not raw_lines:
        return "", []
    header = raw_lines[0].split("\t")
    required = ("block_num", "par_num", "line_num", "conf", "text")
    if any(col not in header for col in required):
        raise ValueError("Unexpected tesseract TSV output")
    idx = {col: header.index(col) for col in required}
    level_idx = header.index("level") if "level" in header else None
    expected_cols = len(header)

    grouped: dict[tuple[str, str, str], list[str]] = {}
    confidences: list[float] = []
    for raw in raw_lines[1:]:
        parts = raw.split("\t", expected_cols - 1)
        if len(parts) < expected_cols:
            continue
        if level_idx is not None and parts[level_idx].strip() != "5":
            continue
        word = parts[idx["text"]].strip()
        if not word:
            continue
        try:
            conf = float(parts[idx["conf"]])
        except ValueError:
            continue
        if conf < 0:
            continue
        key = (parts[idx["block_num"]], parts[idx["par_num"]], parts[idx["line_num"]])
        grouped.setdefault(key, []).append(word)
        confidences.append(conf)
    text = "\n".join(" ".join(words) for words in grouped.values())
    return text.strip(), confidences


def ocr_pdf(
    content: bytes,
    row: dict,
    *,
    require_all_pages: bool = False,
    resolution: int = OCR_RESOLUTION,
    min_confidence: float = MIN_OCR_CONFIDENCE,
    min_page_confidence: float = MIN_OCR_PAGE_CONFIDENCE,
    max_low_conf_share: float = MAX_LOW_CONF_SHARE,
    timeout: int = OCR_TIMEOUT,
    backend: str | None = None,
    preserve_tables: bool = True,
) -> str:
    """Render PDF pages with pdfplumber and run confidence-gated OCR.

    Uses Tesseract by default, or Apple Vision on macOS when `backend="vision"`
    (or `SCA_OCR_BACKEND=vision|auto`) is selected.
    """
    if not _is_pdf(content):
        raise ValueError("Expected a PDF")
    resolved_backend = ocr.resolve_backend(backend)
    png_pages: list[bytes] = []
    try:
        document = pdfplumber.open(BytesIO(content))
    except Exception as exc:
        raise ValueError(f"Unreadable PDF: {exc}") from exc

    with document:
        if not document.pages:
            raise ValueError("PDF has no pages")
        if len(document.pages) > MAX_OCR_PAGES:
            raise ValueError(
                f"PDF has {len(document.pages)} pages, exceeding OCR limit of {MAX_OCR_PAGES}"
            )
        for page in document.pages:
            try:
                image = page.to_image(resolution=resolution).original
                buf = BytesIO()
                image.save(buf, format="PNG")
                png_pages.append(buf.getvalue())
            except Exception as exc:
                raise ValueError(
                    f"Failed to render PDF page {page.page_number}: {exc}"
                ) from exc
            finally:
                page.close()

    parts: list[str] = []
    all_confs: list[float] = []
    if resolved_backend == "vision":
        box_pages = ocr.run_vision(png_pages, timeout=timeout)
        if len(box_pages) != len(png_pages):
            raise ValueError("Apple Vision returned unexpected page count")
        page_results = [
            ocr.reconstruct_page(boxes, preserve_tables=preserve_tables)
            for boxes in box_pages
        ]
    else:
        page_results = [
            _parse_tesseract_tsv(_run_tesseract(png, timeout=timeout))
            for png in png_pages
        ]

    for page_num, (page_text, page_confs) in enumerate(page_results, start=1):
        if require_all_pages and (not page_confs or not page_text):
            raise ValueError(f"No readable OCR text on page {page_num}")
        if page_confs:
            page_mean = sum(page_confs) / len(page_confs)
            if page_mean < min_page_confidence:
                raise ValueError(
                    f"Low OCR confidence on page {page_num}: {page_mean:.1f}"
                )
            all_confs.extend(page_confs)
        if page_text:
            parts.append(page_text)

    if not all_confs or not parts:
        raise ValueError("OCR produced no readable text")
    mean_conf = sum(all_confs) / len(all_confs)
    if mean_conf < min_confidence:
        raise ValueError(f"Low OCR confidence: {mean_conf:.1f}")
    low_share = sum(c < LOW_WORD_CONFIDENCE for c in all_confs) / len(all_confs)
    if low_share > max_low_conf_share:
        raise ValueError(f"Too many low-confidence OCR words ({low_share:.0%})")
    text = "\n\n".join(parts)
    return _validate_text(text, row)


def _normalize_footer_sig(line: str) -> str:
    return _TRAILING_PAGE_NUM.sub("", line).strip().lower()


def _edge_sig(lines: list[str]) -> str:
    # Word order is ignored so a footer that wraps differently still matches.
    return " ".join(sorted(_normalize_footer_sig(" ".join(lines)).split()))


def _clean_lines(text: str) -> list[str]:
    pages = [
        [
            line.strip()
            for line in page.splitlines()
            if line.strip() and not _PAGE_MARKER.match(line.strip())
        ]
        for page in text.split("\n\n")
    ]
    pages = [page for page in pages if page]

    repeated_edges: set[str] = set()
    if len(pages) >= 2:
        counts: Counter[str] = Counter()
        for page in pages:
            edges = [[line] for line in (*page[:2], *page[-2:])]
            for sig in {_edge_sig(group) for group in (*edges, page[:2], page[-2:])}:
                if len(sig) >= 8:
                    counts[sig] += 1
        threshold = max(2, len(pages) // 2)
        repeated_edges = {sig for sig, n in counts.items() if n >= threshold}

    cleaned: list[str] = []
    for page in pages:
        drop = {
            i
            for span in (
                range(min(2, len(page))),
                range(max(0, len(page) - 2), len(page)),
            )
            if _edge_sig([page[i] for i in span]) in repeated_edges
            for i in span
        }
        cleaned.extend(
            line
            for i, line in enumerate(page)
            if i not in drop and _edge_sig([line]) not in repeated_edges
        )
    return cleaned


def _short_heading(heading: str) -> str:
    short = _LONG_PAREN.sub("", heading).strip()
    return " ".join(short.split())


def _is_adjournment(line: str) -> bool:
    return bool(_ADJOURNMENT.match(line.strip()))


def _format_item(lines: list[str], prefix: str | None = None) -> str:
    merged: list[str] = []
    for line in lines:
        if not merged or _SUBLINE_START.match(line) or merged[-1].endswith(":"):
            merged.append(line)
        else:
            merged[-1] = f"{merged[-1]} {line}"
    body = "\n".join(merged).strip()
    if prefix:
        return f"{prefix} — {body}"
    return body


def _split_roman_restarting(lines: list[str]) -> list[str]:
    """Split agendas with "I." sections whose "1." items restart in each section.

    "A." lines under a numbered item are its sub-items; a lettered line before a
    section's first number means another format. An executive session announced
    before section I is kept as one item.
    """
    preamble: list[str] = []
    sections: list[tuple[str, list[str], list[list[str]]]] = []
    for line in lines:
        roman = _ROMAN_ANY.match(line)
        if roman and roman[1] == _ROMANS[len(sections)]:
            sections.append((line, [], []))
            if _is_adjournment(line) or len(sections) == len(_ROMANS):
                break
        elif not sections:
            if re.match(r"executive session\b", line, re.IGNORECASE) or (
                preamble and not preamble[-1].endswith(".")
            ):
                preamble.append(line)
        elif (num := _SUB_NUM.match(line)) and int(num[1]) == len(sections[-1][2]) + 1:
            sections[-1][2].append([line])
        elif not sections[-1][2] and (_TOP_UPPER.match(line) or _ROMAN_SUB.match(line)):
            return []  # Lettered items directly under a section are another format.
        else:
            (sections[-1][2][-1] if sections[-1][2] else sections[-1][1]).append(line)

    if len(sections) < 3 or sum(bool(subs) for *_, subs in sections) < 2:
        return []
    items = [_format_item(preamble)] if preamble else []
    for header, body, subs in sections:
        prefix = _short_heading(header)
        if not subs:
            items.append(_format_item([prefix, *body]))
        for head, *rest in subs:
            title, nested = [head], []
            for line in rest:
                letter = _TOP_UPPER.match(line)
                if letter and ord(letter[1]) == ord("A") + len(nested):
                    nested.append([line])
                else:
                    (nested[-1] if nested else title).append(line)
            if nested:
                parent = f"{prefix} — {_format_item(title).rstrip(':')}"
                items.extend(_format_item(n, prefix=parent) for n in nested)
            else:
                items.append(_format_item(title, prefix=prefix))
    return items


def _split_roman_numbered(lines: list[str]) -> list[str]:
    """Split agendas with Roman numeral sections and sequential numbered items."""
    items: list[str] = []
    current_section: str | None = None
    current_lines: list[str] | None = None
    expected_num = 1
    roman_count = 0
    num_count = 0
    started = False

    def flush() -> None:
        nonlocal current_lines
        if current_lines:
            items.append(_format_item(current_lines, prefix=current_section))
            current_lines = None

    for line in lines:
        roman_match = _ROMAN_SECTION.match(line)
        if roman_match and (started or roman_match[1] == "I"):
            flush()
            started = True
            roman_count += 1
            current_section = _short_heading(line)
            if _is_adjournment(line):
                items.append(current_section)
                break
            continue

        num_match = _SEQ_NUM_ITEM.match(line)
        if num_match and int(num_match[1]) == expected_num:
            flush()
            started = True
            num_count += 1
            expected_num += 1
            current_lines = [line]
            if _is_adjournment(line):
                flush()
                break
            continue

        if current_lines is not None:
            current_lines.append(line)

    flush()
    if roman_count >= 2 and num_count >= 3:
        return items
    return []


def _is_known_section(line: str) -> bool:
    base = re.sub(r"\s*\([^)]*\)\s*$", "", line).strip().rstrip(":")
    if not base or _CAPS_ITEM.match(base) or _TOP_NUM_SECTION.match(base):
        return False
    upper = base.upper()
    # Require the leading section keyword itself to be uppercase so mixed-case
    # prose sentences starting with "Reports..." or "Minutes..." don't match.
    for sec in _KNOWN_SECTIONS:
        if upper == sec or upper.startswith((f"{sec} ", f"{sec},")):
            return base[: len(sec)].isupper()
    return False


def _is_caps_heading(line: str, lookahead: list[str]) -> bool:
    if _is_known_section(line):
        return True
    base = re.sub(r"\s*\([^)]*\)\s*$", "", line).strip()
    if (
        not base
        or len(base) > 60
        or base[0].isdigit()
        or _CAPS_ITEM.match(base)
        or not base.isupper()
        or len(re.findall(r"[A-Z]", base)) < 4
    ):
        return False
    for nxt in lookahead[:6]:
        match = _CAPS_ITEM.match(nxt)
        if match and match[1] == "A":
            return True
    return False


def _split_caps_lettered(lines: list[str]) -> list[str]:
    """Split agendas with ALL-CAPS section headers and A./B./C. (or CA) items."""
    items: list[str] = []
    current_section: str | None = None
    current_lines: list[str] | None = None
    section_had_items = False
    expected_letter = "A"
    section_count = 0
    lettered_count = 0

    def close_section() -> None:
        nonlocal current_lines
        if current_lines:
            items.append(_format_item(current_lines, prefix=current_section))
            current_lines = None
        elif current_section and not section_had_items:
            items.append(current_section)

    for idx, line in enumerate(lines):
        if current_section is None:
            if not _is_known_section(line):
                continue
            current_section = _short_heading(line)
            section_had_items = False
            expected_letter = "A"
            section_count += 1
            if _is_adjournment(line):
                items.append(current_section)
                current_section = None
                break
            continue

        if _is_caps_heading(line, lines[idx + 1 :]):
            close_section()
            current_section = _short_heading(line)
            section_had_items = False
            expected_letter = "A"
            section_count += 1
            if _is_adjournment(line):
                items.append(current_section)
                current_section = None
                break
            continue

        item_match = _CAPS_ITEM.match(line)
        if item_match and item_match[1] == expected_letter:
            if current_lines:
                items.append(_format_item(current_lines, prefix=current_section))
            current_lines = [line]
            section_had_items = True
            lettered_count += 1
            expected_letter = chr(ord(expected_letter) + 1)
            continue

        if current_lines is not None:
            current_lines.append(line)

    close_section()
    if section_count >= 2 and lettered_count >= 1:
        return items
    return []


def _split_boarddocs(lines: list[str]) -> list[str]:
    """Numbered headings with capital-letter items restarting in each section."""
    items = []
    section = None
    body = []
    for line in lines:
        if line.startswith("https://go.boarddocs.com/") or _BOARDDOCS_STAMP.match(line):
            continue
        if _TOP_NUM_SECTION.match(line):
            if section:
                items.append(_format_item(body, section) if body else section)
            section, body = line, []
            if _is_adjournment(line):
                items.append(line)
                return items
        elif section:
            if _TOP_UPPER.match(line) and body:
                items.append(_format_item(body, section))
                body = []
            body.append(line)
    if section:
        items.append(_format_item(body, section) if body else section)
    return items


def _split_numbered_sections(lines: list[str]) -> list[str]:
    """Split agendas with 1., 2., 3. sections and optional a., b., c. sub-items."""
    sections: list[tuple[str, list[str]]] = []
    expected_num = 1

    for line in lines:
        match = _TOP_NUM_SECTION.match(line)
        if match and int(match[1]) == expected_num:
            sections.append((line, []))
            expected_num += 1
            if _is_adjournment(line):
                break
            continue
        if sections:
            sections[-1][1].append(line)

    has_bookends = any(
        "CALL TO ORDER" in header.upper() or _is_adjournment(header)
        for header, _ in sections
    )
    if len(sections) < 3 and not (len(sections) >= 2 and has_bookends):
        return []

    items: list[str] = []
    for header, body in sections:
        prefix = _short_heading(header)
        sub_items: list[list[str]] = []
        expected_sub = "a"
        nested_num_expected: int | None = None
        nested_letter_expected: str | None = None

        for line in body:
            lower_match = _SUB_LOWER.match(line)
            num_match = _SUB_NUM.match(line)

            if (
                sub_items
                and nested_letter_expected is not None
                and lower_match
                and lower_match[1] == nested_letter_expected
            ):
                sub_items[-1].append(line)
                nested_letter_expected = chr(ord(nested_letter_expected) + 1)
                continue

            if (
                sub_items
                and nested_num_expected is not None
                and num_match
                and int(num_match[1]) == nested_num_expected
            ):
                sub_items[-1].append(line)
                nested_num_expected += 1
                nested_letter_expected = "a"
                continue

            if lower_match and lower_match[1] == expected_sub:
                sub_items.append([line])
                expected_sub = chr(ord(expected_sub) + 1)
                nested_num_expected = 1
                nested_letter_expected = None
                continue

            if sub_items:
                sub_items[-1].append(line)

        if sub_items:
            for sub in sub_items:
                items.append(_format_item(sub, prefix=prefix))
        else:
            items.append(_format_item([header, *body]))
    return items


def _split_lettered_sections(lines: list[str]) -> list[str]:
    """Split A., B., C. sections with numbered or Roman numeral sub-items."""
    sections: list[tuple[str, list[str]]] = []
    expected_letter = "A"

    for line in lines:
        match = _TOP_UPPER.match(line)
        if match and match[1] == expected_letter:
            sections.append((line, []))
            expected_letter = chr(ord(expected_letter) + 1)
            if _is_adjournment(line):
                break
            continue
        if sections:
            sections[-1][1].append(line)

    if len(sections) < 3:
        return []

    items: list[str] = []
    for header, body in sections:
        prefix = _short_heading(header)
        # South Kingstown zoning scans use Roman numerals under both headings.
        # OCR confuses I with l or 1 and can repeat labels. Preserve the source
        # label and separate cases by position rather than renumbering them.
        roman = re.match(r"^[A-Z]\. (?:Agenda|Other) Items\b", header, re.IGNORECASE)
        if roman and body and re.match(r"^[Il]\.\s", body[0]):
            cases: list[list[str]] = []
            for line in body:
                if re.match(r"^[Il1VX]+\.\s", line):
                    cases.append([line])
                    if _is_adjournment(line.replace("l", "I").replace("1", "I")):
                        break
                else:
                    cases[-1].append(line)
            items.extend(_format_item(case, prefix=roman[0]) for case in cases)
            continue
        sub_items: list[list[str]] = []
        expected_num = 1
        for line in body:
            match = _SUB_NUM.match(line)
            if match and int(match[1]) == expected_num:
                sub_items.append([line])
                expected_num += 1
            elif sub_items:
                sub_items[-1].append(line)
        if sub_items:
            for sub in sub_items:
                items.append(_format_item(sub, prefix=prefix))
        else:
            items.append(_format_item([header, *body]))
    return items


def _split_dotted_lettered(lines: list[str]) -> list[str]:
    """Split agendas with "A. SECTION" headings and "A.1", "A.2" items."""
    items: list[str] = []
    heading: str | None = None
    current: list[str] | None = None
    # True while every item sits under the section that carries its letter.
    anchored = True

    def close() -> None:
        nonlocal current
        if current:
            items.append(_format_item(current, prefix=heading))
        current = None

    for line in lines:
        if match := _DOTTED_ITEM.match(line):
            close()
            current = [f"{match[1]}.{match[2]} {match[3]}"]
            anchored = anchored and bool(
                heading and heading.startswith(f"{match[1]}. ")
            )
        elif match := _DOTTED_SECTION.match(line):
            close()
            heading = f"{match[1]}. {match[2]}"
        elif (
            _is_known_section(line)
            or _is_adjournment(line)
            # An unlettered heading such as OPEN FORUM/PUBLIC COMMENT.
            or (line.isupper() and len(line) >= 8 and not re.search(r"\d", line))
        ):
            close()
            heading = None
        elif current:
            current.append(line)
    close()
    # A work session can hold a single item. "A. SECTION" directly above "A.1"
    # is enough to recognise the format without the usual three items.
    return items if len(items) >= 3 or anchored else []


def _split_numbered_dotted(lines: list[str]) -> list[str]:
    """Split agendas with "1 Title" items and "1.a" (or "1. a") sub-items."""
    sections: list[tuple[str, list[str]]] = []
    for line in lines:
        match = _SEQ_NUM_ITEM.match(line)
        if match and int(match[1]) == len(sections) + 1:
            sections.append((line, []))
            if _is_adjournment(line):
                break
        elif sections:
            sections[-1][1].append(line)

    items: list[str] = []
    sub_count = 0
    for header, body in sections:
        num = _SEQ_NUM_ITEM.match(header)[1]
        subs: list[list[str]] = []
        for line in body:
            match = _NUM_DOTTED_SUB.match(line)
            if match and match[1] == num and ord(match[2]) == ord("a") + len(subs):
                subs.append([f"{num}.{match[2]} {match[3]}"])
            elif subs:
                subs[-1].append(line)
        sub_count += len(subs)
        prefix = _short_heading(header)
        items.extend(_format_item(sub, prefix=prefix) for sub in subs)
        if not subs:
            items.append(_format_item([header, *body]))
    return items if len(sections) >= 3 and sub_count else []


def _repair_roman(line: str) -> str:
    """Rejoin split labels such as "XIII.N ew Business" and "VIII.E . Personnel"."""
    line = re.sub(r"^([IVX]+)\.([A-Z]) ([a-z])", r"\1. \2\3", line)
    return re.sub(r"^([IVX]+\.[A-Z])\s+\.", r"\1.", line)


def _split_roman_lettered(lines: list[str], *, short: bool = False) -> list[str]:
    """Split agendas with "I." sections and "I.A" (or bare "A.") lettered items.

    A timed block before section I that lists numbered topics (such as an
    executive session held before the business meeting) is kept as one item.
    ``short`` accepts an agenda whose few sub-items carry bare letters only.
    """
    items: list[str] = []
    preamble: list[str] | None = None
    sections: list[tuple[str, list[str], list[list[str]]]] = []
    roman_subs = 0
    last_letter = ""
    skipping = False

    for raw in lines:
        line = _repair_roman(raw)
        roman = _ROMAN_ANY.match(line)
        if roman and roman[1] == _ROMANS[len(sections)]:
            if (
                not sections
                and preamble
                and any(re.match(r"1\.\s", x) for x in preamble)
            ):
                items.append(_format_item(preamble))
            sections.append((re.sub(r"(\w)\(", r"\1 (", line), [], []))
            last_letter = ""
            skipping = False
            if _is_adjournment(line) or len(sections) == len(_ROMANS):
                break
            continue
        if not sections:
            if clerk.TIME.match(line):
                preamble = [line]
            elif preamble is not None:
                preamble.append(line)
            continue

        _, body, subs = sections[-1]
        sub = _ROMAN_SUB.match(line)
        bare = _TOP_UPPER.match(line)
        letter = (
            sub[2] if sub and sub[1] == _ROMANS[len(sections) - 1] else bare and bare[1]
        )
        if letter and letter > last_letter:
            subs.append([line])
            last_letter = letter
            roman_subs += bool(sub)
            skipping = False
        elif _ATTACHMENTS.match(line):
            skipping = True
        elif skipping:
            skipping = not _FILE_NAME.search(line)
        elif not (_END_MARKER.match(line) or _LONG_PAREN.fullmatch(line)):
            (subs[-1] if subs else body).append(line)

    if short:
        if len(sections) < 3 or not _is_adjournment(sections[-1][0]):
            return []
    elif len(sections) < 2 or roman_subs < 2:
        return []
    for header, body, subs in sections:
        prefix = _short_heading(header)
        items.extend(_format_item(sub, prefix=prefix) for sub in subs)
        if not subs:
            items.append(_format_item([prefix, *body]))
    return items


def _split_exeter(lines: list[str]) -> list[str]:
    """ "No. 8: NEW BUSINESS" sections with lettered items. Scans blur some marks."""
    items: list[str] = []
    number, section, letter = 0, None, None
    body: list[str] = []

    def close():
        if section and (body or letter is None):
            items.append(_format_item(body, section) if body else section)

    for line in lines:
        if _EXETER_FOOTER.match(line):
            continue
        heading = _EXETER_SECTION.match(line)
        if heading and (number or heading[1] == "1"):
            close()
            # Counting corrects a misread number. A skipped one means a heading
            # was not read, and its business would fall under the wrong section.
            number += 1
            if heading[1] == str(number + 1):
                return []
            section = f"No. {number}: {heading[2].rstrip(' :;.,')}"
            letter, body = None, []
            if "ADJOURNMENT" in heading[2]:
                items.append(f"No. {number}: ADJOURNMENT")
                return items
            if heading[2].startswith("PUBLIC COMMENT"):
                # The rules for speakers follow. They are not business.
                section = f"No. {number}: PUBLIC COMMENT"
            continue
        if not section or section.endswith(": PUBLIC COMMENT"):
            continue
        sub = _EXETER_LETTER.match(line)
        expected = chr(ord(letter) + 1) if letter else "A"
        # Scans often read "E." or "F." as two letters, such as "KE." or "BE."
        if sub and (sub[1] == expected or (len(sub[1]) == 2 and expected in "EF")):
            if letter:
                close()
            elif body:
                # Text before the first letter belongs to the heading.
                section = " ".join([section, *body])
            letter, body = expected, [f"{expected}. {sub[2]}"]
        else:
            body.append(line)
    return []  # Without an adjournment, the end of the agenda is unknown.


def _split_chariho(lines: list[str]) -> list[str]:
    """ "IX. Business" sections with lettered items, ending at adjournment."""
    items: list[str] = []
    count, section, letter = 0, None, ""
    body: list[str] = []

    def close():
        if section:
            items.append(_format_item(body, section if letter else None))

    for line in lines:
        roman = _ROMAN_ANY.match(line)
        if roman and count < len(_ROMANS) and roman[1] == _ROMANS[count]:
            close()
            count += 1
            section, letter, body = line, "", [line]
            if roman[2].startswith("Adjournment"):
                return [*items, f"{roman[1]}. Adjournment"]
            if roman[2].startswith("Recognition"):
                # These notices name students. They are not business.
                section = re.match(r"[IVX]+\. \w+", line)[0]
                body = [section]
            continue
        if not section or re.search(r"\. Recognitions?$", section):
            continue
        sub = _TOP_UPPER.match(line)
        expected = chr(ord(letter) + 1) if letter else "A"
        if sub and sub[1] == expected:
            if letter:
                close()
            else:
                section = " ".join(body)
            letter, body = expected, [line]
        elif sub and ord(sub[1]) == ord(expected) + 1:
            return []  # A label was not read, so its item would merge.
        elif not body[0].lower().startswith(f"{letter.lower()}. coming events"):
            body.append(line)
    return []  # A lost section number or adjournment ends here.


def _split_hopkinton(lines: list[str]) -> list[str]:
    """Capital headings, each with numbered, bulleted or plain business."""
    items: list[str] = []
    heading: str | None = None
    used = active = False
    body: list[str] = []

    def close():
        nonlocal body, used
        if body:
            items.append(_format_item(body, heading))
            used = True
        body = []

    def finish():
        close()
        if heading and not used and not _HOPKINTON_PARENT.match(heading):
            items.append(heading)

    for line in lines:
        if _HOPKINTON_START.search(line):
            # One filing can hold two agendas, such as before and after an oath.
            finish()
            heading, used, active = None, False, True
            body = [line]
            continue
        if not active:
            continue
        if line.startswith("If communication assistance"):
            finish()
            heading, used, active = None, False, False
            continue
        if line == "COUNCIL":  # the wrapped end of a procedural motion
            continue
        title = _HOPKINTON_MOTION.sub("", line).strip().rstrip(":")
        if line.startswith("Recess to Executive Session"):
            finish()
            heading, used = "Recess to Executive Session", False
        elif line.startswith("Reconvene in Open Session"):
            finish()
            heading, used, body = None, False, [line]
        elif _HOPKINTON_HEADING.match(line):
            if title:
                finish()
                heading, used = title, False
            else:
                close()
        elif re.match(r"(?:\d{1,2}\.|•)\s+\S", line) or (
            heading is None
            and body
            and body[-1].endswith((".", ")"))
            and not body[0].startswith("Reconvene")
        ):
            close()
            body = [line]
        else:
            body.append(line)
    finish()
    return items


def split_items(text: str, row: dict | None = None) -> list[str]:
    """Deterministically split agenda text into individual items where format allows."""
    del row  # Format detection is driven purely by document structure.
    if not text or not text.strip():
        return []
    lines = _clean_lines(text)
    if not lines:
        return []
    if _BOARDDOCS_STAMP.match(text):
        return _split_boarddocs(lines)
    if any(line.startswith("HOPKINTON TOWN COUNCIL") for line in lines[:8]):
        return _split_hopkinton(lines)
    if any(
        re.match(r"CHARIHO .*SCHOOL COMMITTEE", x, re.IGNORECASE) for x in lines[:8]
    ):
        return _split_chariho(lines)
    if sum(bool(_EXETER_SECTION.match(line)) for line in lines) >= 3:
        return _split_exeter(lines)
    for strategy in (
        _split_dotted_lettered,
        _split_roman_restarting,
        _split_roman_numbered,
        _split_roman_lettered,
        _split_caps_lettered,
        _split_numbered_sections,
        _split_lettered_sections,
        _split_numbered_dotted,
    ):
        items = strategy(lines)
        if items:
            return items
    # Last resort, so that no established format changes.
    return _split_roman_lettered(lines, short=True)


def extract(content: bytes, row: dict) -> dict[str, object]:
    """Extract verified text and deterministic agenda items from raw document bytes.

    Returns ``{"text": str, "items": list[str], "method": str}`` or raises
    ``ValueError`` when the document is unreadable, mismatched, or low quality.
    """
    if not isinstance(content, (bytes, bytearray)) or not bytes(content).strip():
        raise ValueError("Empty document")
    if not isinstance(row, dict) or not row.get("date"):
        raise ValueError("Missing meeting date")
    raw = bytes(content)

    if _is_pdf(raw):
        try:
            text = pdf.extract(raw, row)
            method = "pdf_text"
            _validate_text(text, row)
        except ValueError as exc:
            if any(trigger in str(exc) for trigger in _OCR_TRIGGERS):
                text = ocr_pdf(raw, row)
                method = "pdf_ocr"
            else:
                raise
        except Exception as exc:
            raise ValueError(f"Unreadable PDF: {exc}") from exc
    elif docx.is_docx(raw):
        text = docx.extract(raw, row)
        method = "docx_text"
        _validate_text(text, row)
    elif _is_html(raw):
        if not row.get("time"):
            raise ValueError("Missing meeting time")
        text = clerk.extract(raw, row)
        method = "clerk_html"
        _validate_text(text, row)
    else:
        raise ValueError("Unsupported document format")

    return {
        "text": text,
        "items": split_items(text, row),
        "method": method,
    }
