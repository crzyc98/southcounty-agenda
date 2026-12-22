"""Read plain text from OOXML Word (.docx) agendas with header date checks."""

import re
import zipfile
from io import BytesIO

from defusedxml import ElementTree

from sca.sources import pdf

WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
MAX_XML_BYTES = 10 * 1024 * 1024


def is_docx(content: bytes) -> bool:
    """Return True if raw bytes are a ZIP archive containing word/document.xml."""
    if not content.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            return "word/document.xml" in archive.namelist()
    except zipfile.BadZipFile:
        return False


def _paragraph_text(node) -> str:
    """Extract text directly within a w:p without duplicating nested paragraphs."""
    chunks: list[str] = []

    def walk(element):
        for child in element:
            tag = child.tag
            if tag in (f"{WORD_NS}p", MC_FALLBACK):
                continue
            if tag == f"{WORD_NS}t" and child.text:
                chunks.append(child.text)
            elif tag == f"{WORD_NS}tab":
                chunks.append(" ")
            elif tag in (f"{WORD_NS}br", f"{WORD_NS}cr"):
                chunks.append("\n")
            else:
                walk(child)

    walk(node)
    return "".join(chunks)


def _xml_lines(raw_xml: bytes) -> list[str]:
    root = ElementTree.fromstring(raw_xml)
    lines: list[str] = []

    def walk(element):
        if element.tag == MC_FALLBACK:
            return
        if element.tag == f"{WORD_NS}p":
            for part in _paragraph_text(element).splitlines():
                cleaned = " ".join(part.split())
                if cleaned:
                    lines.append(cleaned)
        for child in element:
            walk(child)

    walk(root)
    return lines


def _read_member(archive: zipfile.ZipFile, name: str) -> bytes:
    info = archive.getinfo(name)
    if info.file_size > MAX_XML_BYTES:
        raise ValueError(f"DOCX member {name} exceeds size limit")
    with archive.open(info) as stream:
        data = stream.read(MAX_XML_BYTES + 1)
    if len(data) > MAX_XML_BYTES:
        raise ValueError(f"DOCX member {name} exceeds size limit")
    return data


def extract(content: bytes, meeting: dict) -> str:
    """Read text from a .docx agenda and verify its header date."""
    if not content.startswith(b"PK\x03\x04"):
        raise ValueError("Expected a DOCX")
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            names = archive.namelist()
            if "word/document.xml" not in names:
                raise ValueError("Expected a DOCX")
            header_names = sorted(
                n for n in names if re.fullmatch(r"word/header\d*\.xml", n)
            )
            lines: list[str] = []
            seen_headers: set[str] = set()
            for name in header_names:
                for line in _xml_lines(_read_member(archive, name)):
                    if line not in seen_headers:
                        seen_headers.add(line)
                        lines.append(line)
            lines.extend(_xml_lines(_read_member(archive, "word/document.xml")))
    except (zipfile.BadZipFile, ElementTree.ParseError) as exc:
        raise ValueError(f"Unreadable DOCX: {exc}") from exc

    text = "\n".join(lines)
    if len(re.findall(r"[A-Za-z]{3,}", text)) < 8:
        raise ValueError("Insufficient readable DOCX text")
    pdf.check_header(text, meeting["date"])
    return text
