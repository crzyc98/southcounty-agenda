from datetime import date
from pathlib import Path

import pytest

from sca import weekly


def test_saturday_rollover():
    assert weekly.next_monday(date(2026, 12, 26)) == date(2026, 12, 28)
    assert weekly.next_monday(date(2026, 12, 31)) == date(2027, 1, 4)


def test_empty_collection_stops_even_with_old_data(monkeypatch):
    monkeypatch.setattr(weekly, "collect", lambda *_: (0, 1))
    with pytest.raises(RuntimeError, match="No meetings"):
        weekly.refresh(Path("data/2026-12-14"), None)


def test_fallback_alert_and_expected_rejection(monkeypatch):
    reports = {
        "failures.json": [],
        "summaries.json": {"meetings": {}},
        "agendas.json": [
            {
                "body": "Town Council",
                "platform": "state",
                "source": "a",
                "errors": [{"error": "503"}],
            },
            {
                "body": "Town Council",
                "platform": "ClerkBase",
                "source": "b",
                "errors": [{"error": "agenda does not start at 17:30"}],
            },
        ],
    }
    monkeypatch.setattr(weekly, "read", lambda folder, name: reports[name])
    assert weekly.warnings(None) == ["Town Council: 503"]


def test_manual_test_mode_is_offline(tmp_path, monkeypatch):
    monkeypatch.setenv("MODE", "test")
    monkeypatch.setenv("SITE_URL", "https://example.org/")
    monkeypatch.setenv("PUBLISH_DIR", str(tmp_path / "public"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "report"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "outputs"))
    monkeypatch.setattr(weekly, "refresh", lambda *_: pytest.fail("Unexpected refresh"))
    weekly.main()
    assert "https://example.org/archive/" in (tmp_path / "public/feed.xml").read_text()
    assert not list((tmp_path / "public").rglob("*.json"))
    assert "warnings=" in (tmp_path / "outputs").read_text()
