import socket
import stat
from pathlib import Path

from sca import local_kb


def test_ingest_notes_pdfs_and_audio_with_zero_network_egress(tmp_path, monkeypatch):
    # Block all outbound socket connections to prove zero external network egress.
    def deny_network(*args, **kwargs):
        raise AssertionError("Private KB must make zero outbound network calls")

    monkeypatch.setattr(socket, "create_connection", deny_network)

    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "tax-notes.md").write_text(
        "# 2026 Property Tax\n\nPaid Q3 municipal property tax installment on October 15."
    )
    fixture_pdf = Path(__file__).parent / "fixtures/recreation.pdf"
    (vault / "recreation-doc.pdf").write_bytes(fixture_pdf.read_bytes())
    (vault / "voice-memo.m4a").write_bytes(b"fake-audio-bytes")

    def fake_whisper(path: Path):
        assert path.name == "voice-memo.m4a"
        return [("00:05-00:18", "Call contractor about Wickford roof repair quote.")]

    db = tmp_path / "private-kb.sqlite"
    first = local_kb.ingest_directory(
        vault, db_path=db, embedder_kind="local", transcriber=fake_whisper
    )
    assert (first["added"], first["updated"], first["skipped"], first["removed"]) == (
        3,
        0,
        0,
        0,
    )
    # Database file permissions restricted to owner read/write (0600).
    assert stat.S_IMODE(db.stat().st_mode) == 0o600

    # Unchanged re-ingest skips all three files.
    second = local_kb.ingest_directory(
        vault, db_path=db, embedder_kind="local", transcriber=fake_whisper
    )
    assert second["skipped"] == 3 and second["added"] == 0

    # Grounded query hits voice memo with exact timestamp locator.
    audio_ans = local_kb.answer_question("Wickford roof repair quote", db_path=db)
    assert audio_ans["grounded"] is True
    assert audio_ans["citations"][0]["kind"] == "audio"
    assert audio_ans["citations"][0]["locator"] == "00:05-00:18"

    # Grounded query hits PDF with exact page number.
    pdf_ans = local_kb.answer_question("Recreation Committee", db_path=db)
    assert pdf_ans["grounded"] is True
    assert any(
        c["kind"] == "pdf" and c["locator"] == "page 1" for c in pdf_ans["citations"]
    )

    # Unmatched query refuses to speculate.
    miss = local_kb.answer_question("quantum chromodynamics lattice", db_path=db)
    assert miss["grounded"] is False
    assert miss["citations"] == []
    assert "No matching local document" in miss["answer"]
