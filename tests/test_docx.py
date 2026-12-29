import io
import zipfile

import httpx
import pytest

from sca import agendas, extraction, upcoming
from sca.sources import docx

WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def make_docx(body_xml: str, headers: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "word/document.xml",
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<w:document xmlns:w="{WORD_NS}" xmlns:mc="{MC_NS}">'
            f"<w:body>{body_xml}</w:body></w:document>",
        )
        for name, xml in (headers or {}).items():
            archive.writestr(
                name,
                f'<?xml version="1.0" encoding="UTF-8"?>'
                f'<w:hdr xmlns:w="{WORD_NS}" xmlns:mc="{MC_NS}">{xml}</w:hdr>',
            )
    return buf.getvalue()


def sample_agenda_docx(date_text: str = "December 21, 2026") -> bytes:
    header = (
        "<w:p><w:r><w:t>Hopkinton Land Trust</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Notice of Meeting/Agenda</w:t></w:r></w:p>"
    )
    body = (
        f"<w:p><w:r><w:t>Date: {date_text}</w:t><w:tab/>"
        "<w:t>Time: 6:00 PM</w:t><w:br/>"
        "<w:t>Location: Crandall House, 188 Main Street</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>1. Call to Order</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>2. Long Meadow Preserve trail and parking lot plans</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>3. Brushy Brook development and solar updates</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>4. Adjournment</w:t></w:r></w:p>"
    )
    return make_docx(body, {"word/header1.xml": header})


def test_extracts_headers_body_breaks_and_skips_fallback_duplicates():
    body = (
        "<w:p><w:r><w:t>Date: December 21, 2026</w:t><w:tab/><w:t>6:00 PM</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>First line</w:t><w:br/><w:t>Second line</w:t></w:r>"
        "<mc:AlternateContent>"
        "<mc:Choice><w:p><w:r><w:t>Long Meadow trail update</w:t></w:r></w:p></mc:Choice>"
        "<mc:Fallback><w:p><w:r><w:t>Long Meadow trail update</w:t></w:r></w:p></mc:Fallback>"
        "</mc:AlternateContent></w:p>"
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Public forum and adjournment</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    raw = make_docx(
        body,
        {
            "word/header1.xml": "<w:p><w:r><w:t>Hopkinton Land Trust</w:t></w:r></w:p>",
            "word/header2.xml": "<w:p><w:r><w:t>Hopkinton Land Trust</w:t></w:r></w:p>",
        },
    )
    assert docx.is_docx(raw)
    text = docx.extract(raw, {"date": "2026-12-21"})
    lines = text.splitlines()
    assert lines[0] == "Hopkinton Land Trust"
    assert lines.count("Hopkinton Land Trust") == 1
    assert "Date: December 21, 2026 6:00 PM" in lines
    assert "First line" in lines and "Second line" in lines
    assert lines.count("Long Meadow trail update") == 1
    assert "Public forum and adjournment" in lines


def test_rejects_date_mismatch_invalid_zip_and_short_docx():
    wrong_date = sample_agenda_docx("January 26, 2027")
    with pytest.raises(ValueError, match="First date in document"):
        docx.extract(wrong_date, {"date": "2026-12-21"})

    short = make_docx("<w:p><w:r><w:t>Too short</w:t></w:r></w:p>")
    with pytest.raises(ValueError, match="Insufficient readable DOCX text"):
        docx.extract(short, {"date": "2026-12-21"})

    assert not docx.is_docx(b"Not a zip")
    assert not docx.is_docx(b"PK\x03\x04corrupt")

    other_zip = io.BytesIO()
    with zipfile.ZipFile(other_zip, "w") as archive:
        archive.writestr("hello.txt", "world")
    assert not docx.is_docx(other_zip.getvalue())
    with pytest.raises(ValueError, match="Expected a DOCX"):
        docx.extract(other_zip.getvalue(), {"date": "2026-12-21"})


def test_agendas_resolve_reads_civicplus_docx_without_error(monkeypatch):
    raw = sample_agenda_docx("December 21, 2026")
    row = {
        "town": "Hopkinton",
        "body": "Hopkinton Land Trust",
        "date": "2026-12-21",
        "time": "18:00",
        "source": "https://example.org/meeting/1097409",
        "agenda_url": "https://example.org/state.pdf",
    }
    town_url = "https://www.hopkintonri.gov/AgendaCenter/ViewFile/Agenda/_12212026-247"
    monkeypatch.setattr(agendas.civic, "candidates", lambda *_: [town_url])
    text, platform, url, errors = agendas.resolve(
        row,
        {"platform": "PDF", "agenda_url": "https://www.hopkintonri.gov/AgendaCenter"},
        lambda target: raw if target == town_url else b"not called",
    )
    assert platform == "PDF"
    assert url == town_url
    assert errors == []
    assert "Hopkinton Land Trust" in text
    assert "Long Meadow Preserve" in text


def test_extraction_and_upcoming_support_docx(tmp_path):
    raw = sample_agenda_docx("December 21, 2026")
    result = extraction.extract(raw, {"date": "2026-12-21", "time": "18:00"})
    assert result["method"] == "docx_text"
    assert "Long Meadow Preserve" in result["text"]
    assert len(result["items"]) >= 2

    wrong_date = sample_agenda_docx("January 26, 2027")

    def respond(request):
        return httpx.Response(200, content=wrong_date)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        problem = upcoming.document_problem(
            client, tmp_path, "https://example.org/agenda.docx", "2026-12-21"
        )
    assert problem == "conflict"
