"""Private page-level keyword index for saved North Kingstown records."""

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter
from io import BytesIO
from statistics import mean

import pdfplumber

from sca import extraction
from sca.backfill import ROOT
from sca.editorial import sensitive_item
from sca.sources import docx, pdf


def page_text(page, ocr=True):
    text = page.extract_text().strip()
    if len(text.split()) >= 8 and not pdf.garbled(text):
        return "native", text
    if not ocr:
        return "unreadable", ""
    image = BytesIO()
    page.to_image(resolution=250).original.save(image, format="PNG")
    text, scores = extraction._parse_tesseract_tsv(
        extraction._run_tesseract(image.getvalue())
    )
    if (
        not scores
        or mean(scores) < extraction.MIN_OCR_CONFIDENCE
        or pdf.garbled(text)
        or len(text.split()) < 8
    ):
        return "unreadable", ""
    return "ocr", text


def pages(raw, row):
    if row["format"] == "docx":
        yield None, "docx", docx.extract(raw, row)
        return
    with pdfplumber.open(BytesIO(raw)) as document:
        scans = 0
        for page in document.pages:
            try:
                method, text = page_text(page, ocr=scans < extraction.MAX_OCR_PAGES)
                scans += method != "native"
                yield page.page_number, method, text
            finally:
                page.close()


def screen(board, method, text):
    """Withhold whole pages, including common PDF words merged without spaces."""
    normalized = " ".join(text.split())
    compact = normalized.lower().replace(" ", "")
    if sensitive_item(f"North Kingstown {board}", normalized) or any(
        term in compact
        for term in (
            "executivesession",
            "closedsession",
            "closedmeeting",
            "personnel",
            "litigation",
            "disciplin",
        )
    ):
        return "withheld", ""
    if method not in {"native", "docx", "ocr"}:
        return "unreadable", ""
    return method, text


def build(root=ROOT):
    records = json.loads((root / "manifest.json").read_text())["documents"]
    counts = Counter()
    with tempfile.TemporaryDirectory(dir=root) as work:
        path = os.path.join(work, "pages.sqlite")
        db = sqlite3.connect(path)
        try:
            db.execute(
                "CREATE VIRTUAL TABLE pages USING fts5(text, citation UNINDEXED, method UNINDEXED)"
            )
            for row in records:
                if row["status"] != "saved":
                    continue
                digest = row["sha256"]
                if not re.fullmatch("[0-9a-f]{64}", digest):
                    raise ValueError("Invalid object key")
                raw = (root / "objects" / digest).read_bytes()
                if hashlib.sha256(raw).hexdigest() != digest:
                    raise ValueError("Archive content hash mismatch")
                for number, method, text in pages(raw, row):
                    method, text = screen(row["board"], method, text)
                    citation = json.dumps({**row, "page": number})
                    db.execute(
                        "INSERT INTO pages VALUES(?,?,?)", (text, citation, method)
                    )
                    counts[method] += 1
            db.commit()
        finally:
            db.close()
        os.chmod(path, 0o600)
        os.replace(path, root / "pages.sqlite")
    return counts


if __name__ == "__main__":
    print(json.dumps(build()))
