# Local GPU OCR benchmark (Apple Vision vs. Tesseract)

Measured on December 21, 2026 on Apple M5 Max (18 CPU cores, 32 GPU cores, Metal 4, macOS 27.3) using `uv run python -m sca.ocr benchmark` at 300 DPI after warm compilation of the native Swift Apple Vision helper (`VNRecognizeTextRequest`, `.accurate`, `en-US`).

## Results

| Fixture | Pages | Backend | Total (ms) | ms / page | Mean conf | Words | Split items | Token F1 vs. embedded |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `tests/fixtures/sk_boards/zoning.pdf` (real scan) | 1 | Tesseract | 473.6 | 473.6 | 93.5% | 403 | 8 | — |
| `tests/fixtures/sk_boards/zoning.pdf` (real scan) | 1 | Apple Vision | **307.3** | **307.3** | **100.0%** | 404 | 6 | — |
| `tests/fixtures/extraction_north_kingstown_1097146.pdf` (rasterized) | 5 | Tesseract | 1525.8 | 305.2 | 95.1% | 1098 | 39 | 0.8429 |
| `tests/fixtures/extraction_north_kingstown_1097146.pdf` (rasterized) | 5 | Apple Vision | **725.4** | **145.1** | **96.8%** | 1158 | **45** | **0.8601** |
| `tests/fixtures/recreation.pdf` (rasterized) | 1 | Tesseract | 224.8 | 224.8 | 95.0% | 104 | 12 | 0.2953 |
| `tests/fixtures/recreation.pdf` (rasterized) | 1 | Apple Vision | **189.7** | **189.7** | **100.0%** | 105 | 12 | 0.2914 |
| `tests/fixtures/ashaway.pdf` (rasterized faint scan) | 1 | Tesseract | 197.9 | 197.9 | 57.6% | 40 | 0 | 0.1424 |
| `tests/fixtures/ashaway.pdf` (rasterized faint scan) | 1 | Apple Vision | **185.5** | **185.5** | **65.5%** | **56** | 0 | **0.2160** |

## Findings and recommendation

- **Speed:** Warm Apple Vision batches all pages of a PDF in one native process and runs **1.5–2.1x faster** than CPU Tesseract (`145 ms/page` vs. `305 ms/page` on the 5-page North Kingstown agenda).
- **Accuracy & layout:** Apple Vision eliminates two-column header interleaving (separating South Kingstown Zoning's right-hand member roster from the meeting title/date/address via `sca.ocr.reconstruct_page`), recovers exact names Tesseract garbled (`Thomas Daniels`, `Geoff Elia`, `William MacDonald`), recovers all **45/45** North Kingstown agenda items (vs. 39 for Tesseract), and preserves multi-column budget table row alignment (`|`).
- **Tradeoff:** On `sk_boards/zoning.pdf`, Apple Vision skipped isolated 2-character Roman numerals (`I.`, `II.`, `III.`) in the left margin of section C, yielding 6 split items instead of 8.
- **Decision:** Keep **Tesseract** as the portable default for Linux CI and GitHub Actions (`SCA_OCR_BACKEND=tesseract`, `scan_key` tag `state-ocr-v1`), and enable **Apple Vision** locally on macOS via `SCA_OCR_BACKEND=vision` or `SCA_OCR_BACKEND=auto` (`scan_key` tag `state-ocr-v2:vision`). Switching engines automatically invalidates cached `ocr_key` entries so verified scans never silently mix backends.

## Reproducing

```bash
uv run python -m sca.ocr benchmark \
  tests/fixtures/sk_boards/zoning.pdf \
  tests/fixtures/extraction_north_kingstown_1097146.pdf \
  tests/fixtures/recreation.pdf \
  tests/fixtures/ashaway.pdf \
  --max-pages 5
```
