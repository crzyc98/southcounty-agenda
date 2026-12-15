import json
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from bs4 import BeautifulSoup

from sca import delivery
from sca.build.site import build_site

EASTERN = ZoneInfo("America/New_York")
SUNDAY = datetime(2026, 12, 13, 8, 15, tzinfo=EASTERN)
EDITION = {
    "date": "2026-12-13",
    "subject": "South County Agenda · Sunday Digest · December 13, 2026",
    "built_at": "2026-12-13T07:30:00-05:00",
}
HTML = "<html><body><h1>Sunday Digest</h1></body></html>"


def mock_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_budget_tiers_stay_within_30_monthly_limit():
    assert delivery.monthly_cost_usd(0) == 0.0
    assert delivery.monthly_cost_usd(100) == 0.0
    assert delivery.monthly_cost_usd(101) == 9.0
    assert delivery.monthly_cost_usd(1000) == 9.0
    assert delivery.monthly_cost_usd(5000) == 29.0
    assert delivery.monthly_cost_usd(5001) is None

    assert delivery.within_budget(500, 30.0) is True
    assert delivery.within_budget(5000, 30.0) is True
    assert delivery.within_budget(5001, 30.0) is False
    assert delivery.within_budget(150, 0.0) is False


def test_staleness_guard_skips_old_future_and_non_sunday_editions(tmp_path):
    ledger = tmp_path / "sends.json"
    calls = []
    client = mock_client(lambda req: calls.append(req) or httpx.Response(200))

    for bad in [
        {**EDITION, "date": "2026-12-06"},  # previous Sunday
        {**EDITION, "date": "2026-12-20"},  # next Sunday
        {**EDITION, "date": "2026-12-14"},  # Monday
        {**EDITION, "built_at": "2026-12-11T08:00:00-05:00"},  # > 24h old
    ]:
        result = delivery.deliver(
            bad,
            HTML,
            ledger_path=ledger,
            api_key="test-key",
            client=client,
            now=SUNDAY,
            enabled=True,
        )
        assert result["status"] == "skipped_stale"
    assert calls == []


def test_signup_and_unsubscribe_stay_with_provider_and_wire_into_site(tmp_path):
    delivery.validate_subscribe_urls(delivery.SUBSCRIBE_URL, delivery.UNSUBSCRIBE_URL)
    for bad in ("http://buttondown.com/southcountyagenda", "https://evil.example/sub"):
        with pytest.raises(ValueError):
            delivery.validate_subscribe_urls(bad, delivery.UNSUBSCRIBE_URL)

    seen = []

    def handler(request):
        seen.append((request.method, str(request.url), json.loads(request.content)))
        if request.method == "POST":
            return httpx.Response(201, json={"id": "sub-1", "type": "unactivated"})
        return httpx.Response(200, json={"id": "sub-1", "type": "unsubscribed"})

    with mock_client(handler) as client:
        added = delivery.subscribe(client, "secret-token", "reader@example.org")
        assert added == {"id": "sub-1", "type": "unactivated"}
        removed = delivery.unsubscribe(client, "secret-token", "reader@example.org")
        assert removed == {"id": "sub-1", "type": "unsubscribed"}

    assert seen[0][0] == "POST" and seen[0][1].endswith("/v1/subscribers")
    assert seen[1][0] == "PATCH" and seen[1][2] == {"type": "unsubscribed"}

    # Site hides signup link by default and shows it only when enabled.
    off_dir = tmp_path / "off"
    build_site(output=off_dir)
    assert delivery.SUBSCRIBE_URL not in (off_dir / "index.html").read_text()

    on_dir = tmp_path / "on"
    build_site(output=on_dir, email_signup=delivery.SUBSCRIBE_URL)
    page = BeautifulSoup((on_dir / "index.html").read_text(), "html.parser")
    assert delivery.SUBSCRIBE_URL in str(page.select_one(".hero .follow"))


def test_over_budget_edition_is_skipped_without_sending(tmp_path):
    ledger = tmp_path / "sends.json"
    methods = []

    def handler(request):
        methods.append(request.method)
        if request.method == "GET":
            return httpx.Response(200, json={"count": 6000})
        return httpx.Response(201, json={"id": "should-not-happen"})

    with mock_client(handler) as client:
        result = delivery.deliver(
            EDITION,
            HTML,
            ledger_path=ledger,
            api_key="test-key",
            client=client,
            now=SUNDAY,
            max_monthly_usd=30.0,
            enabled=True,
        )
    assert result["status"] == "skipped_over_budget"
    assert result["subscribers"] == 6000
    assert methods == ["GET"]
    assert not ledger.exists()


def test_successful_send_records_ledger_and_blocks_duplicate_send(tmp_path):
    ledger = tmp_path / "sends.json"
    requests = []

    def handler(request):
        requests.append((request.method, dict(request.headers)))
        if request.method == "GET":
            return httpx.Response(200, json={"count": 42})
        body = json.loads(request.content)
        assert body["status"] == "about_to_send"
        assert body["subject"] == EDITION["subject"]
        return httpx.Response(201, json={"id": "email-abc123"})

    with mock_client(handler) as client:
        first = delivery.deliver(
            EDITION,
            HTML,
            ledger_path=ledger,
            api_key="secret-key",
            client=client,
            now=SUNDAY,
            enabled=True,
        )
        assert first["status"] == "sent"
        assert first["email_id"] == "email-abc123"
        assert first["estimated_monthly_usd"] == 0.0
        assert "idempotency-key" in requests[1][1]

        # Second call for the same Sunday makes zero HTTP requests.
        second = delivery.deliver(
            EDITION,
            HTML,
            ledger_path=ledger,
            api_key="secret-key",
            client=client,
            now=SUNDAY,
            enabled=True,
        )
        assert second["status"] == "skipped_already_sent"
        assert second["email_id"] == "email-abc123"
    assert len(requests) == 2


@pytest.mark.parametrize("failure_mode", ["timeout", "server_503"])
def test_uncertain_delivery_never_triggers_resend(tmp_path, failure_mode):
    ledger = tmp_path / "sends.json"
    post_count = 0

    def handler(request):
        nonlocal post_count
        if request.method == "GET":
            return httpx.Response(200, json={"count": 25})
        post_count += 1
        if post_count == 1:
            if failure_mode == "timeout":
                raise httpx.ReadTimeout("timed out waiting for provider")
            return httpx.Response(503, text="Service Unavailable")
        return httpx.Response(201, json={"id": "duplicate-that-must-never-send"})

    with mock_client(handler) as client:
        first = delivery.deliver(
            EDITION,
            HTML,
            ledger_path=ledger,
            api_key="secret-key",
            client=client,
            now=SUNDAY,
            enabled=True,
        )
        assert first["status"] == "uncertain"
        saved = json.loads(ledger.read_text())
        assert saved["2026-12-13"]["status"] == "uncertain"

        # Rerun MUST NOT retry even though the provider would now succeed.
        retry = delivery.deliver(
            EDITION,
            HTML,
            ledger_path=ledger,
            api_key="secret-key",
            client=client,
            now=SUNDAY,
            enabled=True,
        )
        assert retry["status"] == "skipped_uncertain"
    assert post_count == 1


def test_interrupted_attempting_ledger_entry_blocks_resend(tmp_path):
    ledger = tmp_path / "sends.json"
    delivery.save_ledger(
        ledger,
        {
            "2026-12-13": {
                "status": "attempting",
                "idempotency_key": "sunday-digest-2026-12-13-abc",
            }
        },
    )
    called = False

    def handler(request):
        nonlocal called
        called = True
        return httpx.Response(200)

    with mock_client(handler) as client:
        result = delivery.deliver(
            EDITION,
            HTML,
            ledger_path=ledger,
            api_key="secret-key",
            client=client,
            now=SUNDAY,
            enabled=True,
        )
    assert result["status"] == "skipped_uncertain"
    assert called is False


def test_disabled_simulate_and_cli_roundtrip(tmp_path, monkeypatch, capsys):
    ledger = tmp_path / "sends.json"
    assert (
        delivery.deliver(EDITION, HTML, ledger_path=ledger, now=SUNDAY, enabled=False)[
            "status"
        ]
        == "skipped_disabled"
    )
    sim = delivery.deliver(
        EDITION, HTML, ledger_path=ledger, now=SUNDAY, enabled=False, simulate=True
    )
    assert sim["status"] == "simulated" and not ledger.exists()

    edition_dir = tmp_path / "2026-12-13"
    edition_dir.mkdir()
    (edition_dir / "edition.json").write_text(json.dumps(EDITION))
    (edition_dir / "email.html").write_text(HTML)

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return SUNDAY if tz else SUNDAY.replace(tzinfo=None)

    monkeypatch.setattr(delivery, "datetime", FixedDateTime)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "delivery",
            "--edition-dir",
            str(edition_dir),
            "--ledger",
            str(ledger),
            "--simulate",
        ],
    )
    delivery.main()
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "simulated"


def test_claim_blocks_a_resend_when_the_ledger_was_lost(tmp_path):
    claimed, posts = set(), []

    def claim(day):
        if day in claimed:
            return False
        claimed.add(day)
        return True

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"count": 25})
        posts.append(request)
        return httpx.Response(201, json={"id": "email-1"})

    with mock_client(handler) as client:
        # Each run starts from a fresh checkout without the other's ledger.
        results = [
            delivery.deliver(
                EDITION,
                HTML,
                ledger_path=tmp_path / run / "sends.json",
                api_key="secret-key",
                client=client,
                now=SUNDAY,
                enabled=True,
                claim=claim,
            )["status"]
            for run in ("first", "second")
        ]

        def broken(day):
            raise RuntimeError("GitHub unavailable")

        with pytest.raises(RuntimeError):
            delivery.deliver(
                EDITION,
                HTML,
                ledger_path=tmp_path / "third/sends.json",
                api_key="secret-key",
                client=client,
                now=SUNDAY,
                enabled=True,
                claim=broken,
            )
    assert results == ["sent", "skipped_uncertain"]
    assert len(posts) == 1


@pytest.mark.parametrize(
    ("code", "output", "expected"),
    [
        (0, "{}", True),
        (1, '{"message":"Reference already exists","status":"422"}', False),
        (1, '{"message":"Bad credentials","status":"401"}', None),
    ],
)
def test_claim_distinguishes_existing_tag_from_errors(
    monkeypatch, code, output, expected
):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_SHA", "abc")
    calls = []

    def run(args, **_):
        calls.append(args)
        return delivery.subprocess.CompletedProcess(args, code, output, "")

    monkeypatch.setattr(delivery.subprocess, "run", run)
    if expected is None:
        with pytest.raises(RuntimeError):
            delivery.claim_send("2026-12-13")
    else:
        assert delivery.claim_send("2026-12-13") is expected
    assert "ref=refs/tags/sunday-digest-2026-12-13" in calls[0]
