"""Local GPU OCR backends (Apple Vision) and 2D table/column layout reconstruction (#222).

Provides an optional macOS Metal/ANE Vision OCR backend alongside the portable
Tesseract default, deterministic `scan_key` policy versioning, geometry-based
multi-column/table layout reconstruction, and an offline benchmark CLI.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from io import BytesIO
from itertools import pairwise
from pathlib import Path

import pdfplumber

from sca.sources import pdf

BACKENDS = ("tesseract", "vision")
VISION_TIMEOUT = 60

_NUMERIC_CELL = re.compile(
    r"^(?:\$[\d,]+(?:\.\d{2})?|\d+(?:,\d{3})*(?:\.\d+)?%?"
    r"|\d+-\d+(?:-\d+)?|FY\s?\d{2,4}|\([$\d,.]+\)|N/?A|TBD|-|—)$",
    re.IGNORECASE,
)

# Compiled once per content hash into the user cache directory on macOS.
_VISION_SWIFT_SOURCE = r"""
import Foundation
import Vision
import ImageIO

struct Box: Codable {
    let text: String
    let confidence: Float
    let x: Double
    let y: Double
    let width: Double
    let height: Double
}

let args = CommandLine.arguments
guard args.count >= 2 else {
    fputs("Usage: vision-ocr <image_path> [image_path...]\n", stderr)
    exit(2)
}

var pages: [[Box]] = []
for path in args.dropFirst() {
    let url = URL(fileURLWithPath: path)
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
          let cgImage = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
        fputs("Failed to load image: \(path)\n", stderr)
        exit(1)
    }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    request.minimumTextHeight = 0.0
    request.recognitionLanguages = ["en-US"]

    let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
    try handler.perform([request])

    var results: [Box] = []
    for obs in request.results ?? [] {
        guard let top = obs.topCandidates(1).first else { continue }
        let bb = obs.boundingBox
        let topY = 1.0 - bb.origin.y - bb.size.height
        results.append(Box(
            text: top.string,
            confidence: top.confidence,
            x: Double(bb.origin.x),
            y: Double(topY),
            width: Double(bb.size.width),
            height: Double(bb.size.height)
        ))
    }
    pages.append(results)
}

let data = try JSONEncoder().encode(pages)
FileHandle.standardOutput.write(data)
"""


@dataclass(frozen=True)
class OCRBox:
    """One recognized text span with normalized top-left page coordinates (0..1)."""

    text: str
    confidence: float  # 0..100
    x: float
    y: float
    width: float
    height: float

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height

    @property
    def cy(self) -> float:
        return self.y + self.height / 2.0


def vision_available() -> bool:
    """Return True on macOS when swiftc is available to run Apple Vision."""
    return sys.platform == "darwin" and shutil.which("swiftc") is not None


def resolve_backend(backend: str | None = None) -> str:
    """Resolve an OCR backend name from an explicit arg or SCA_OCR_BACKEND."""
    chosen = (backend or os.environ.get("SCA_OCR_BACKEND") or "tesseract").strip()
    chosen = chosen.lower()
    if chosen == "auto":
        return "vision" if vision_available() else "tesseract"
    if chosen not in BACKENDS:
        raise ValueError(
            f"Unknown OCR backend {chosen!r}; expected one of {', '.join(BACKENDS)} or 'auto'"
        )
    return chosen


def policy_version(backend: str = "tesseract") -> str:
    """Deterministic OCR policy tag included in agendas.scan_key."""
    resolved = resolve_backend(backend)
    if resolved == "tesseract":
        return "state-ocr-v1"
    return f"state-ocr-v2:{resolved}"


def _vision_binary_path(cache_dir: Path | None = None) -> Path:
    digest = hashlib.sha256(_VISION_SWIFT_SOURCE.encode()).hexdigest()[:12]
    base = (
        cache_dir
        or Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
        / "southcounty-agenda"
    )
    return base / f"vision-ocr-{digest}"


def ensure_vision_binary(*, cache_dir: Path | None = None, timeout: int = 120) -> Path:
    """Compile and cache the native Apple Vision helper binary on macOS."""
    if not vision_available():
        raise ValueError("Apple Vision OCR requires macOS with swiftc installed")
    binary = _vision_binary_path(cache_dir)
    if binary.exists() and os.access(binary, os.X_OK):
        return binary
    binary.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=binary.parent) as work:
        src = Path(work) / "vision_ocr.swift"
        out = Path(work) / "vision-ocr"
        src.write_text(_VISION_SWIFT_SOURCE, encoding="utf-8")
        proc = subprocess.run(
            ["swiftc", "-O", str(src), "-o", str(out)],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace").strip()
            raise ValueError(f"Failed to compile Apple Vision helper: {err}")
        out.replace(binary)
    return binary


def parse_vision_json(raw: bytes | str) -> list[list[OCRBox]]:
    """Parse JSON output from the Apple Vision helper into per-page OCRBox lists."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid Apple Vision JSON output: {exc}") from exc
    if not isinstance(data, list):
        raise TypeError("Expected list of pages from Apple Vision helper")
    pages: list[list[OCRBox]] = []
    for page in data:
        if not isinstance(page, list):
            raise TypeError("Expected list of boxes per page from Apple Vision helper")
        boxes: list[OCRBox] = []
        for item in page:
            if not isinstance(item, dict):
                raise TypeError("Invalid Apple Vision box entry")
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            conf = float(item["confidence"])
            if conf <= 1.0:
                conf *= 100.0
            boxes.append(
                OCRBox(
                    text=text,
                    confidence=max(0.0, min(100.0, conf)),
                    x=float(item["x"]),
                    y=float(item["y"]),
                    width=max(0.0, float(item["width"])),
                    height=max(0.0, float(item["height"])),
                )
            )
        pages.append(boxes)
    return pages


def run_vision(
    png_pages: list[bytes],
    *,
    timeout: int = VISION_TIMEOUT,
    cache_dir: Path | None = None,
) -> list[list[OCRBox]]:
    """Run Apple Vision OCR across rendered PNG pages in a single native call."""
    if not png_pages:
        return []
    binary = ensure_vision_binary(cache_dir=cache_dir)
    with tempfile.TemporaryDirectory() as work:
        paths: list[str] = []
        for idx, png in enumerate(png_pages):
            path = Path(work) / f"page_{idx:03d}.png"
            path.write_bytes(png)
            paths.append(str(path))
        try:
            proc = subprocess.run(
                [str(binary), *paths],
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise ValueError("Apple Vision helper is unavailable") from exc
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Apple Vision OCR timed out") from exc
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip()
        raise ValueError(f"Apple Vision OCR failed (exit {proc.returncode}): {err}")
    return parse_vision_json(proc.stdout)


def _group_rows(boxes: list[OCRBox]) -> list[list[OCRBox]]:
    """Cluster boxes into horizontal visual lines tolerant of mild scan skew."""
    if not boxes:
        return []
    ordered = sorted(boxes, key=lambda b: (b.cy, b.x))
    rows: list[list[OCRBox]] = []
    for box in ordered:
        placed = False
        for row in reversed(rows[-4:]):
            ref_y = statistics.mean(b.cy for b in row)
            ref_h = max(statistics.median(b.height for b in row), box.height, 0.006)
            if abs(box.cy - ref_y) <= 0.55 * ref_h:
                row.append(box)
                placed = True
                break
        if not placed:
            rows.append([box])
    for row in rows:
        row.sort(key=lambda b: b.x)
    rows.sort(key=lambda r: statistics.mean(b.cy for b in r))
    return rows


def _is_numeric_cell(text: str) -> bool:
    return bool(_NUMERIC_CELL.match(text.strip()))


def _detect_overlapping_numbers(row: list[OCRBox]) -> bool:
    """Detect severely overlapping boxes on numeric cells (sign of garbled overprint)."""
    for left, right in pairwise(row):
        overlap = left.right - right.x
        min_w = min(left.width, right.width)
        if (
            min_w > 0
            and overlap > 0.30 * min_w
            and (_is_numeric_cell(left.text) or _is_numeric_cell(right.text))
        ):
            return True
    return False


def _is_hanging_label_column(rows: list[list[OCRBox]], cut: float) -> bool:
    """Return True when the left side of `cut` is only narrow list/item markers."""
    left_spans = [
        [b for b in r if b.right <= cut]
        for r in rows
        if any(b.right <= cut for b in r) and any(b.x >= cut for b in r)
    ]
    if not left_spans:
        return False
    widths = [
        max(b.right for b in span) - min(b.x for b in span) for span in left_spans
    ]
    texts = [" ".join(b.text for b in span).strip() for span in left_spans]
    return statistics.median(widths) < 0.08 or all(len(t) <= 5 for t in texts)


def _find_gutter(rows: list[list[OCRBox]], min_gap: float = 0.045) -> float | None:
    """Find a vertical gutter cleanly separating multi-box rows into left and right."""
    multi = [r for r in rows if len(r) >= 2]
    if len(multi) < 3:
        return None
    candidates: list[float] = []
    for row in multi:
        for left, right in pairwise(row):
            gap = right.x - left.right
            if gap >= min_gap:
                candidates.append((left.right + right.x) / 2.0)
    if not candidates:
        return None
    best_x: float | None = None
    best_hits = 0
    for cut in candidates:
        valid = True
        hits = 0
        for row in rows:
            if any(b.x < cut < b.right for b in row):
                valid = False
                break
            has_left = any(b.right <= cut for b in row)
            has_right = any(b.x >= cut for b in row)
            if has_left and has_right:
                hits += 1
        if (
            valid
            and hits >= 3
            and hits > best_hits
            and not _is_hanging_label_column(rows, cut)
        ):
            best_hits = hits
            best_x = cut
    return best_x


def _is_table_band(rows: list[list[OCRBox]], cut: float) -> bool:
    """Distinguish a structured data table from a two-column prose/sidebar block."""
    paired = [
        (
            [b for b in r if b.right <= cut],
            [b for b in r if b.x >= cut],
        )
        for r in rows
    ]
    both = [(left, right) for left, right in paired if left and right]
    if len(both) < 2:
        return False
    # 3+ horizontally separated columns strongly indicate a table.
    wide_rows = sum(
        sum(1 for a, b in pairwise(r) if (b.x - a.right) >= 0.035) >= 2 for r in rows
    )
    if wide_rows >= 2:
        return True
    numeric_right = sum(
        any(_is_numeric_cell(b.text) for b in right) for _, right in both
    )
    return numeric_right / len(both) >= 0.5


def _format_table_row(row: list[OCRBox], col_gap: float = 0.035) -> str:
    if _detect_overlapping_numbers(row):
        raise ValueError("Overlapping OCR boxes in table row")
    cells: list[list[str]] = [[row[0].text]]
    for prev, curr in pairwise(row):
        if (curr.x - prev.right) >= col_gap:
            cells.append([curr.text])
        else:
            cells[-1].append(curr.text)
    return " | ".join(" ".join(cell) for cell in cells)


def _format_plain_row(row: list[OCRBox]) -> str:
    return " ".join(b.text for b in row)


def reconstruct_page(
    boxes: list[OCRBox], *, preserve_tables: bool = True
) -> tuple[str, list[float]]:
    """Reconstruct clean reading-order text from 2D OCR bounding boxes.

    - Reunites hanging labels (`A.`, `B.`, `I.`) on the same horizontal row.
    - Separates two-column prose/header sidebars (such as board member rosters)
      so left/main column text stays contiguous instead of interleaving.
    - Preserves row-to-dollar alignment with ` | ` separators on detected
      budget and zoning tables when `preserve_tables=True`.
    """
    if not boxes:
        return "", []

    # Drop tiny seal fragments at extreme margins (e.g. curved seal letters) only
    # if empty; keep all real words with their confidences.
    rows = _group_rows(boxes)
    confs = [b.confidence for b in boxes]

    # Segment rows into bands separated by full-width spanning lines or large
    # vertical gaps so header sidebars and embedded tables are analyzed locally.
    heights = [b.height for b in boxes if b.height > 0]
    med_h = statistics.median(heights) if heights else 0.015
    bands: list[list[list[OCRBox]]] = []
    current: list[list[OCRBox]] = []
    for row in rows:
        is_wide_single = len(row) == 1 and row[0].width >= 0.55
        if current:
            prev_bottom = max(b.bottom for b in current[-1])
            curr_top = min(b.y for b in row)
            big_gap = (curr_top - prev_bottom) > 2.2 * med_h
        else:
            big_gap = False
        if is_wide_single:
            if current:
                bands.append(current)
                current = []
            bands.append([row])
        elif big_gap and current:
            bands.append(current)
            current = [row]
        else:
            current.append(row)
    if current:
        bands.append(current)

    out_lines: list[str] = []
    for band in bands:
        cut = _find_gutter(band)
        if cut is not None:
            if preserve_tables and _is_table_band(band, cut):
                for row in band:
                    out_lines.append(_format_table_row(row))
            else:
                right_indices = [
                    i for i, r in enumerate(band) if any(b.x >= cut for b in r)
                ]
                start_i, end_i = right_indices[0], right_indices[-1] + 1
                for r in band[:start_i]:
                    out_lines.append(_format_plain_row(r))
                middle = band[start_i:end_i]
                left_rows = [
                    [b for b in r if b.right <= cut]
                    for r in middle
                    if any(b.right <= cut for b in r)
                ]
                right_rows = [
                    [b for b in r if b.x >= cut]
                    for r in middle
                    if any(b.x >= cut for b in r)
                ]
                for r in left_rows:
                    out_lines.append(_format_plain_row(r))
                for r in right_rows:
                    out_lines.append(_format_plain_row(r))
                for r in band[end_i:]:
                    out_lines.append(_format_plain_row(r))
        elif preserve_tables and len(band) >= 2:
            # Check for compact 2-row tables (fewer than 3 rows) with numeric columns.
            wide_numeric = sum(
                len(r) >= 2
                and any((b.x - a.right) >= 0.035 for a, b in pairwise(r))
                and any(_is_numeric_cell(b.text) for b in r[1:])
                for r in band
            )
            if wide_numeric >= 2 and wide_numeric / len(band) >= 0.5:
                for row in band:
                    out_lines.append(_format_table_row(row))
            else:
                for row in band:
                    out_lines.append(_format_plain_row(row))
        else:
            for row in band:
                out_lines.append(_format_plain_row(row))

    return "\n".join(line for line in out_lines if line.strip()), confs


def _token_f1(reference: str, candidate: str) -> float:
    ref_tokens = re.findall(r"[A-Za-z0-9$.,/-]+", reference.lower())
    cand_tokens = re.findall(r"[A-Za-z0-9$.,/-]+", candidate.lower())
    if not ref_tokens or not cand_tokens:
        return 0.0
    ref_counts: dict[str, int] = {}
    for tok in ref_tokens:
        ref_counts[tok] = ref_counts.get(tok, 0) + 1
    overlap = 0
    for tok in cand_tokens:
        if ref_counts.get(tok, 0) > 0:
            overlap += 1
            ref_counts[tok] -= 1
    if overlap == 0:
        return 0.0
    precision = overlap / len(cand_tokens)
    recall = overlap / len(ref_tokens)
    return round(2 * precision * recall / (precision + recall), 4)


def benchmark_pdf(
    pdf_path: Path,
    *,
    backends: tuple[str, ...] = ("tesseract", "vision"),
    resolution: int = 300,
    max_pages: int = 5,
    meeting_date: str | None = None,
) -> dict:
    """Benchmark OCR backends on one PDF fixture (rendered at `resolution` DPI)."""
    from sca import extraction

    raw_bytes = pdf_path.read_bytes()
    png_pages: list[bytes] = []
    embedded_parts: list[str] = []
    with pdfplumber.open(BytesIO(raw_bytes)) as doc:
        for page in doc.pages[:max_pages]:
            embedded_parts.append((page.extract_text() or "").strip())
            image = page.to_image(resolution=resolution).original
            buf = BytesIO()
            image.save(buf, format="PNG")
            png_pages.append(buf.getvalue())
            page.close()
    reference = "\n\n".join(p for p in embedded_parts if p)

    results: dict[str, dict] = {}
    for backend in backends:
        resolved = resolve_backend(backend)
        t0 = time.perf_counter()
        if resolved == "tesseract":
            page_texts: list[str] = []
            confs: list[float] = []
            for png in png_pages:
                tsv = extraction._run_tesseract(png)
                txt, page_confs = extraction._parse_tesseract_tsv(tsv)
                if txt:
                    page_texts.append(txt)
                confs.extend(page_confs)
            text = "\n\n".join(page_texts)
        else:
            box_pages = run_vision(png_pages)
            page_texts = []
            confs = []
            for boxes in box_pages:
                txt, page_confs = reconstruct_page(boxes, preserve_tables=True)
                if txt:
                    page_texts.append(txt)
                confs.extend(page_confs)
            text = "\n\n".join(page_texts)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        header_ok = None
        if meeting_date:
            try:
                pdf.check_header(text, meeting_date, required=True)
                header_ok = True
            except ValueError:
                header_ok = False
        items = extraction.split_items(text)
        entry = {
            "elapsed_ms": elapsed_ms,
            "ms_per_page": round(elapsed_ms / max(len(png_pages), 1), 1),
            "mean_confidence": round(sum(confs) / len(confs), 1) if confs else 0.0,
            "words": len(text.split()),
            "items": len(items),
            "header_date_ok": header_ok,
        }
        if reference:
            entry["token_f1_vs_embedded"] = _token_f1(reference, text)
        results[resolved] = entry

    return {
        "file": str(pdf_path),
        "pages": len(png_pages),
        "has_embedded_text": bool(reference),
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    bench = sub.add_parser(
        "benchmark", help="Benchmark OCR backends on saved PDF fixtures"
    )
    bench.add_argument("files", nargs="+", type=Path)
    bench.add_argument("--backends", default="tesseract,vision")
    bench.add_argument("--resolution", type=int, default=300)
    bench.add_argument("--max-pages", type=int, default=5)
    bench.add_argument("--date", dest="meeting_date")

    args = parser.parse_args(argv)
    if args.command == "benchmark":
        selected = tuple(b.strip() for b in args.backends.split(",") if b.strip())
        if "vision" in selected:
            ensure_vision_binary()
        report = [
            benchmark_pdf(
                path,
                backends=selected,
                resolution=args.resolution,
                max_pages=args.max_pages,
                meeting_date=args.meeting_date,
            )
            for path in args.files
        ]
        print(json.dumps(report, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
