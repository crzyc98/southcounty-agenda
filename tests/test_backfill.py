import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from sca import backfill

END = date(2026, 12, 24)
KEY = "_09262026-101"
PAGE = f"""
<div id="cat16"><h2>Town Council</h2><ul class="years"><li class="current">2026</li></ul>
<table><tr class="catAgendaRow"><td><h3 id="{KEY}"></h3>
<a href="/AgendaCenter/ViewFile/Agenda/{KEY}">agenda</a>
<a href="/AgendaCenter/ViewFile/Minutes/{KEY}">minutes</a>
<a href="/AgendaCenter/ViewFile/AgendaPacket/_09262026-102">other meeting</a>
</td></tr></table></div>
<div id="cat4"><h2>Planning Commission</h2><ul class="years"><li class="current">2026</li></ul>
<table><tr class="catAgendaRow"><td><h3 id="_09252026-99"></h3></td></tr></table></div>
"""


@pytest.fixture
def remote(monkeypatch):
    monkeypatch.setattr("sca.pilot_http.time.sleep", lambda _: None)
    monkeypatch.setattr(backfill, "inspect_queues", lambda: {"has_work": False})
    files = {
        "/robots.txt": b"User-agent: *\nAllow: /",
        "/AgendaCenter": PAGE.encode(),
        f"/AgendaCenter/ViewFile/Agenda/{KEY}": b"%PDF-original",
        f"/AgendaCenter/ViewFile/Minutes/{KEY}": b"%PDF-minutes",
    }
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, content=files[r.url.path])
        )
    ) as client:
        yield client, files


def test_partial_resume_and_revision(tmp_path, remote):
    client, files = remote
    partial = backfill.run(tmp_path, END, client, requests=3)
    assert partial["paused"] == "request budget"
    assert partial["status"] == {"saved": 1, "pending": 1, "not_linked": 1}
    complete = backfill.run(tmp_path, END, client)
    assert complete["requests"] == 1
    assert complete["status"] == {"saved": 2, "not_linked": 1}
    assert backfill.run(tmp_path, END, client)["requests"] == 0
    files[f"/AgendaCenter/ViewFile/Agenda/{KEY}"] = b"%PDF-revised"
    for file in (tmp_path / "http").glob("*.json"):
        file.unlink()
    backfill.run(tmp_path, END, client)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["documents"][0]["version"] == 2
    assert {p.read_bytes() for p in (tmp_path / "objects").iterdir()} == {
        b"%PDF-original",
        b"%PDF-revised",
        b"%PDF-minutes",
    }


def test_limits_and_live_preemption(tmp_path, remote, monkeypatch):
    client, _ = remote
    assert backfill.run(tmp_path, END, client, max_bytes=100)["paused"] == "disk budget"
    monkeypatch.setattr(backfill, "inspect_queues", lambda: {"has_work": True})
    assert backfill.run(tmp_path, END, client)["paused"] == "live queue"
    monkeypatch.setattr(backfill, "inspect_queues", lambda: {"has_work": False})
    client.event_hooks["response"].append(
        lambda _: monkeypatch.setattr(
            backfill, "inspect_queues", lambda: {"has_work": True}
        )
    )
    result = backfill.run(tmp_path, END, client)
    assert (result["paused"], result["requests"]) == ("live queue", 1)


@pytest.mark.parametrize(
    "limited",
    ["/robots.txt", "/AgendaCenter", f"/AgendaCenter/ViewFile/Agenda/{KEY}"],
)
def test_rate_limit_stops_every_request(tmp_path, remote, limited):
    _, files = remote
    seen = []
    blocked = True

    def handler(request):
        seen.append(request.url.path)
        if blocked and request.url.path == limited:
            return httpx.Response(429, headers={"Retry-After": "7200"})
        return httpx.Response(200, content=files[request.url.path])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        before = datetime.now(UTC)
        assert backfill.run(tmp_path, END, client)["paused"] == "rate limited"
        assert seen[-1] == limited
        file = tmp_path / "backoff.json"
        until = datetime.fromisoformat(json.loads(file.read_text())["until"])
        assert until >= before + timedelta(hours=2)
        blocked = False
        seen.clear()
        again = backfill.run(tmp_path, END, client)
        assert (again["paused"], again["requests"], seen) == ("rate limited", 0, [])
        file.write_text(json.dumps({"until": before.isoformat()}))
        done = backfill.run(tmp_path, END, client)
        assert done["paused"] is None and done["status"]["saved"] == 2


def test_retry_at_formats():
    now = datetime(2026, 12, 24, 12, tzinfo=UTC)
    for header, minutes in (
        ("7200", 120),
        ("5", 15),
        ("Thu, 24 Dec 2026 15:00:00 GMT", 180),
        ("", 60),
        ("soon", 60),
        ("9" * 30, 60),
    ):
        assert backfill.retry_at(header, now) == now + timedelta(minutes=minutes)


def test_missing_and_invalid_files(tmp_path, remote):
    client, files = remote
    files[f"/AgendaCenter/ViewFile/Minutes/{KEY}"] = b"missing"
    summary = backfill.run(tmp_path, END, client)
    assert summary["status"] == {"saved": 1, "error": 1, "not_linked": 1}


def test_new_year_uses_previous_category():
    def get(url):
        if url == backfill.BASE:
            return PAGE.replace(">2026<", ">2027<")
        assert "year=2026&catID=" in url
        return PAGE.split("</div>")[0].replace("09262026", "12312026")

    gaps = []
    rows = list(backfill.inventory(get, date(2027, 1, 1), gaps))
    assert not gaps
    assert len(rows) == 6
    assert {row["date"] for row in rows} == {"2026-12-31"}
    assert {row["board"] for row in rows} == set(backfill.BOARDS)
