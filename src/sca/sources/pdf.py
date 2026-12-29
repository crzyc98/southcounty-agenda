"""Read text layers only. Never infer text from an empty scan."""

import calendar
import re
from datetime import date
from io import BytesIO

import pdfplumber


class ImageOnlyPage(ValueError):
    """A scanned page needs OCR before the document can be used."""


class DateConflict(ValueError):
    """The document names another date first. `text` is what it says."""

    def __init__(self, message, text):
        super().__init__(message)
        self.text = text


# Titles seen on yearly schedules, such as "2027 Meeting Calendar",
# "Schedule of Open Meetings - 2027" or "Meeting Schedule / 2027 Calendar Year".
KIND = (
    r"(?:meeting (?:schedule|calendar|dates)|schedule of (?:\w+ )?meetings"
    r"|annual calendar)"
)
SCHEDULE = re.compile(
    rf"^[ \t]*(?:20\d\d [\w&,' ]{{0,40}}{KIND}"
    rf"|(?:[\w&]+ ){{0,4}}{KIND}[ ,:–-]*\n?[ \t]*20\d\d(?: calendar year)?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)


def yearly_schedule(text, meeting_date):
    """Whether a document is a year's list of meetings, not an agenda for one.

    An agenda can mention a schedule, so a document that opens with the
    meeting's own date never counts.
    """
    if not SCHEDULE.search(text[:650]):
        return False
    try:
        check_header(text, meeting_date, required=True)
    except ValueError:
        return True
    return False


def check_header(text, meeting_date, *, required=False):
    # A filing date in the portal can disagree with the actual document.
    # Only inspect the header, since minutes frequently mention older dates.
    day = date.fromisoformat(meeting_date)
    header = text[:650]
    names = "|".join(calendar.month_name[1:]) + "|" + "|".join(calendar.month_abbr[1:])
    found = re.search(
        rf"\b({names})\.?\s*(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(20\d{{2}})\b)?"
        r"|\b(\d{1,2})/(\d{1,2})/(20\d{2})\b",
        header,
        re.IGNORECASE,
    )
    if not found:
        if required:
            raise ValueError("Missing meeting date in scanned notice")
        return
    month, number, year, mm, dd, yyyy = found.groups()
    if month:
        month_num = [s.lower() for s in calendar.month_abbr].index(month[:3].lower())
    else:
        month_num, number, year = int(mm), dd, yyyy
    if (int(year or day.year), month_num, int(number)) != (
        day.year,
        day.month,
        day.day,
    ):
        raise DateConflict(
            f"First date in document {found[0]!r} differs from {meeting_date}", text
        )


def garbled(text, tables=False):
    """Find scrambled words. With `tables`, rows of capital codes are allowed."""
    runs = re.findall(r"(?:\b[A-Za-z]{1,2}\s+){7,}", text[:450])
    if tables:
        runs = [run for run in runs if not run.isupper()]
    return bool(runs) or "(cid:" in text


def image_share(page):
    """The part of the page covered by pasted images, from 0 to 1."""
    covered = 0
    for image in page.images:
        width = min(image["x1"], page.width) - max(image["x0"], 0)
        height = min(image["bottom"], page.height) - max(image["top"], 0)
        covered += max(width, 0) * max(height, 0)
    return covered / (page.width * page.height)


def extract(content, meeting, *, tables=False, read_images=None):
    """Read the text layer. `read_images(page, text)` may add marked image text."""
    if not content.startswith(b"%PDF-"):
        raise ValueError("Expected a PDF")
    parts = []
    with pdfplumber.open(BytesIO(content)) as document:
        for page in document.pages:
            text = page.extract_text(x_tolerance=1, y_tolerance=2).strip()
            if garbled(text, tables):
                # Overprinted lines can still have intact PDF content order.
                text = page.extract_text(use_text_flow=True).strip()
                if garbled(text, tables) or not text:
                    raise ValueError(f"Garbled PDF text on page {page.page_number}")
            if not text and page.images:
                raise ImageOnlyPage(
                    f"Page {page.page_number} has images without readable text"
                )
            if text and read_images and image_share(page) >= 0.15:
                text += read_images(page, text)
            if text:
                parts.append(text)
            page.close()
    text = "\n\n".join(parts)
    if len(re.findall(r"[A-Za-z]{3,}", text)) < 8:
        raise ValueError("Insufficient readable PDF text")
    check_header(text, meeting["date"])
    return text
