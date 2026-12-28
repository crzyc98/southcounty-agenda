import json

import httpx
import pytest

from sca import local_triage as lt


def test_loopback_config_rejects_non_loopback_hosts():
    cfg = lt.LoopbackMLXConfig(base_url="http://127.0.0.1:8080")
    assert cfg.base_url == "http://127.0.0.1:8080"
    assert lt.LoopbackMLXConfig(base_url="http://localhost:11434").base_url

    for bad in (
        "http://0.0.0.0:8080",
        "http://192.168.1.5:8080",
        "https://example.com",
    ):
        with pytest.raises(ValueError, match="loopback only"):
            lt.LoopbackMLXConfig(base_url=bad)


def test_health_check_handles_up_and_down_servers():
    cfg = lt.LoopbackMLXConfig()

    def ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": cfg.model}]})

    with httpx.Client(transport=httpx.MockTransport(ok_handler)) as client:
        res = lt.check_health(cfg, client=client)
    assert res["healthy"] is True and cfg.model in res["models"]

    def fail_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with httpx.Client(transport=httpx.MockTransport(fail_handler)) as client:
        down = lt.check_health(cfg, client=client)
    assert down["healthy"] is False and "ConnectError" in down["reason"]


def test_deduplicate_triage_and_escalation_handoff():
    items = [
        lt.TriageItem(
            id="1",
            title="Routine notice",
            text="Town clerk posted standard office hours and holiday schedule for December.",
        ),
        lt.TriageItem(
            id="2",
            title="Exact duplicate",
            text="Town clerk posted standard office hours and holiday schedule for December.",
        ),
        lt.TriageItem(
            id="3",
            title="Low confidence item",
            text="Ambiguous municipal memorandum referencing prior zoning appeal.",
        ),
        lt.TriageItem(
            id="4",
            title="Executive session",
            text="Recess to Executive Session under RIGL 42-46-5(a)(1) personnel matter.",
        ),
        lt.TriageItem(
            id="5",
            title="Editorial summary",
            text="Draft reader-facing summary of the Town Council budget hearing.",
        ),
    ]

    responses = {
        "Routine notice": {
            "category": "routine_notice",
            "confidence": 0.95,
            "sensitive": False,
            "entities": ["Town Clerk"],
            "rationale": "Routine administrative notice.",
        },
        "Low confidence item": {
            "category": "agenda_item",
            "confidence": 0.61,
            "sensitive": False,
            "entities": [],
            "rationale": "Unclear meeting stage.",
        },
        "Executive session": {
            "category": "agenda_item",
            "confidence": 0.94,
            "sensitive": True,
            "entities": [],
            "rationale": "Personnel executive session.",
        },
        "Editorial summary": {
            "category": "reader_facing",
            "confidence": 0.97,
            "sensitive": False,
            "entities": ["Town Council"],
            "rationale": "Reader-facing copy.",
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["reasoning_effort"] == "none"
        sent = body["response_format"]["json_schema"]["schema"]
        assert sent["properties"]["category"]["enum"] == list(lt.ALLOWED_CATEGORIES)
        user_msg = body["messages"][1]["content"]
        for title, payload in responses.items():
            if f"Title: {title}\n" in user_msg:
                return httpx.Response(
                    200,
                    json={"choices": [{"message": {"content": json.dumps(payload)}}]},
                )
        return httpx.Response(500)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        out = lt.triage_batch(items, client=client)

    assert out["summary"]["total"] == 5
    assert out["summary"]["deduplicated"] == 1
    assert out["summary"]["resolved_locally"] == 1
    assert out["summary"]["escalated"] == 3
    assert out["summary"]["estimated_cloud_call_reduction_pct"] == 40.0

    by_id = {r["id"]: r for r in out["results"]}
    assert all(r["publishable"] is False for r in out["results"])
    assert by_id["1"]["escalate"] is False
    assert by_id["2"]["duplicate_of"] == "1" and by_id["2"]["escalate"] is False
    assert by_id["3"]["escalate"] is True and any(
        "low_confidence" in r for r in by_id["3"]["escalation_reasons"]
    )
    assert by_id["4"]["escalate"] is True and any(
        "sensitive" in r for r in by_id["4"]["escalation_reasons"]
    )
    assert by_id["5"]["escalate"] is True and "handoff_packet" in by_id["5"]


def test_local_server_failure_or_bad_schema_degrades_straight_to_escalation():
    item = lt.TriageItem(id="x", title="Notice", text="Standard agenda text here.")

    def bad_json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "not valid json"}}]},
        )

    with httpx.Client(transport=httpx.MockTransport(bad_json_handler)) as client:
        out = lt.triage_batch([item], client=client)
    res = out["results"][0]
    assert res["escalate"] is True
    assert any("local_fallback" in r for r in res["escalation_reasons"])
    assert res["handoff_packet"]["excerpt"] == item.text
