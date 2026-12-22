# Nightly local QA verifier

`sca.nightly_qa` builds the complete static site (`site/` + `/council/`) into a temporary directory on the Mac Studio and validates every generated artifact in parallel across CPU cores without touching production or blocking `weekly.yml` / `pilot.yml`.

## What it checks

- **HTML pages:** `<title>`, valid JSON-LD (`@context` and `@type`), and every internal link resolving to a generated file.
- **XML & RSS feeds:** well-formed XML via `defusedxml`, non-empty `sitemap.xml`, and valid `<channel>/<title>` on `feed.xml` and all nine town feeds.
- **ICS calendars:** `VCALENDAR` envelope, balanced `VEVENT` blocks, and required `UID`/`DTSTART` fields.
- **Public JSON exports:** valid JSON and required `week`/`meetings` fields on `meetings.json` and archive exports.
- **Live external links (`--check-links`):** checks deduplicated town/state URLs with `robots.txt` compliance and polite per-host throttling.
- **Visual regression diffing (`diff-visual`):** compares desktop (`1280x900`) and mobile (`390x844`) PNG screenshots via Pillow and writes diff images strictly outside git (`~/.cache/southcounty-agenda/qa-visual/`).
- **Consolidated bot issue (`--report-issue`):** maintains one marked GitHub issue (`Nightly local QA · site verification`) and closes it automatically on a clean run.

## Usage

```bash
# Offline parallel build + artifact validation
uv run python -m sca.nightly_qa run

# Full nightly check with live external link check and consolidated issue reporting
uv run python -m sca.nightly_qa run --check-links --report-issue

# Compare two viewport screenshots
uv run python -m sca.nightly_qa diff-visual baseline.png current.png
```
