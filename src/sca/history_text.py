"""Build private, source-addressed citation units for historical drafting."""

import argparse
import json
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from statistics import mean
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

import pdfplumber
from defusedxml import ElementTree

from sca import extraction
from sca.history_queue import audit
from sca.public_history import ROOT
from sca.sources import docx


def scan(page):
    image = page.to_image(resolution=extraction.OCR_RESOLUTION).original
    buf = BytesIO()
    image.save(buf, format="PNG")
    text, scores = extraction._parse_tesseract_tsv(
        extraction._run_tesseract(buf.getvalue())
    )
    if (
        not scores
        or mean(scores) < extraction.MIN_OCR_CONFIDENCE
        or mean(c < extraction.LOW_WORD_CONFIDENCE for c in scores)
        > extraction.MAX_LOW_CONF_SHARE
    ):
        raise ValueError("low confidence")
    return text


def paragraphs(node):
    if node.tag == docx.MC_FALLBACK:
        return
    if node.tag == docx.WORD_NS + "p":
        yield docx._paragraph_text(node).strip()
    for child in node:
        yield from paragraphs(child)


def extract(raw, *, spacing=3):
    if docx.is_docx(raw):
        with ZipFile(BytesIO(raw)) as archive:
            tree = ElementTree.fromstring(
                docx._read_member(archive, "word/document.xml")
            )
        units = [
            {"paragraph": i, "text": s} for i, s in enumerate(paragraphs(tree), 1) if s
        ]
    elif raw.startswith(b"%PDF"):
        units = []
        with pdfplumber.open(BytesIO(raw)) as pdf:
            for page in pdf.pages:
                try:
                    text = page.extract_text(x_tolerance=spacing).strip()
                    ocr = sum(c.isalpha() for c in text) < 30 or "(cid:" in text
                    if ocr:
                        text = scan(page)
                    if not text.strip():
                        raise ValueError("empty page")
                    units.append({"page": page.page_number, "ocr": ocr, "text": text})
                finally:
                    page.close()
    else:
        raise ValueError("unknown format")
    if not units:
        raise ValueError("empty document")
    return units


def priority(job):
    if job.get("entity") == "2296":
        if job.get("kind") == "minutes" and not job.get("draft"):
            return 0
        return 1
    return 2


def batch(root: Path = ROOT, limit=20, retry=False, *, workers=1):
    folder = root / "summary-text-v1"
    folder.mkdir(mode=0o700, exist_ok=True)
    counts = Counter()
    seen = set()
    tasks = []
    for job in sorted(audit(root)["jobs"], key=priority):
        digest = job["sha256"]
        if digest in seen:
            continue
        seen.add(digest)
        target = folder / (digest + ".json")
        spacing = 1 if job.get("entity") == "2296" else 3
        previous = json.loads(target.read_text()) if target.exists() else {}
        if (
            previous
            and previous.get("spacing", 3) == spacing
            and (not retry or "units" in previous)
        ):
            continue
        if len(tasks) >= limit:
            break
        tasks.append((root, folder, target, digest, spacing))
    if workers == 1:
        counts.update(map(extract_one, tasks))
    elif tasks:
        os.environ.setdefault("OMP_THREAD_LIMIT", "1")
        with ProcessPoolExecutor(max_workers=workers) as pool:
            counts.update(pool.map(extract_one, tasks))
    return dict(counts)


def extract_one(task):
    root, folder, target, digest, spacing = task
    result = {"sha256": digest}
    if spacing == 1:
        result["spacing"] = 1
    try:
        raw = (root / "objects" / digest).read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError("source changed")
        result["units"] = extract(raw, spacing=spacing)
        status = "extracted"
    except Exception as exc:
        if isinstance(exc, (NameError, AttributeError, TypeError, MemoryError)):
            raise
        result["hold"] = type(exc).__name__
        status = "held"
    with NamedTemporaryFile(mode="w", dir=folder, delete=False) as out:
        json.dump(result, out)
    Path(out.name).replace(target)
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--retry", action="store_true")
    print(json.dumps(batch(**vars(parser.parse_args()))))
