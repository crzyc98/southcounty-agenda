import json
from pathlib import Path

import httpx

from sca.agendas import enrich


def test_failed_index_falls_back_and_bad_pdf_does_not_stop_week(tmp_path, monkeypatch):
    monkeypatch.setattr("sca.download.time.sleep", lambda _: None)
    base = {
        "town": "Hopkinton",
        "body": "Hopkinton Planning Board",
        "date": "2026-12-15",
        "time": "08:15",
        "agenda_text": None,
    }
    rows = [
        dict(
            base,
            source=f"https://example.org/{i}",
            agenda_url="https://example.org/" + file,
        )
        for i, file in enumerate(["bad", "good", "good"])
    ]
    path = tmp_path / "meetings.json"
    path.write_text(json.dumps(rows))

    def respond(request):
        if request.url.path == "/good":
            return httpx.Response(
                200,
                content=(
                    Path(__file__).parent / "fixtures/recreation.pdf"
                ).read_bytes(),
            )
        if request.url.path == "/bad":
            return httpx.Response(200, content=b"Not a PDF")
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert enrich(tmp_path, client) == (3, 1)
    enriched = json.loads(path.read_text())
    assert enriched[0]["agenda_text"] is None
    assert enriched[1]["agenda_text"]
    assert enriched[1]["agenda_url"] == rows[1]["agenda_url"]
    report = json.loads((tmp_path / "agendas.json").read_text())
    assert len(report[0]["errors"]) == 2
    assert report[1]["platform"] == "state"
    assert report[2]["duplicate_of"] == rows[1]["source"]


def test_state_scan_requires_matching_header_and_readable_pages(monkeypatch):
    from sca import agendas

    row = {"date": "2026-12-16", "time": "19:00", "agenda_url": "state"}
    monkeypatch.setattr(agendas.civic, "candidates", lambda *_: [])

    def resolve():
        return agendas.resolve(row, {"platform": "PDF"}, lambda _: b"%PDF-scan")

    def unreadable(*_):
        raise agendas.pdf.ImageOnlyPage("Page 1 has images without readable text")

    monkeypatch.setattr(agendas.pdf, "extract", unreadable)
    for header in (
        "December 16, 2026 at 7:00 PM",
        "December 7, 2026 at 7:00 PM",
        "7:00 PM",
        "December 16, 2026",
    ):

        def scan(*_, require_all_pages, value=header):
            assert require_all_pages
            return value

        monkeypatch.setattr(agendas, "ocr_pdf", scan)
        text, _, _, errors = resolve()
        if header == "December 16, 2026 at 7:00 PM":
            assert text == header and not errors
        else:
            assert text is None and errors

    def mismatch(*_):
        raise ValueError("First date in document differs")

    monkeypatch.setattr(agendas.pdf, "extract", mismatch)
    assert resolve()[-1][0]["error"] == "First date in document differs"
