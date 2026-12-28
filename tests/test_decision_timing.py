from datetime import date

from sca.decision_timing import measure


def report(*events):
    rows = {}
    links = {}
    for i, (day, action, extras) in enumerate(events):
        version = str(i)
        decision = action != "scheduled_hearing"
        rows[version] = {
            "town": "North Kingstown",
            "meeting_date": day,
            "meeting_id": day,
            "application_id": "PB-2026-01",
            "source": "minutes" if decision else "agenda",
            "action": action,
            "decision_date": day if decision else None,
            "filed_at": "2025-01-01",
        }
        links[version] = {
            "issuer": "Planning Board",
            "application_id": "PB-2026-01",
            "identity_url": "https://example.org/application",
            "verified": True,
            **extras,
        }
    return measure(
        {"current": {v: v for v in rows}, "versions": rows},
        links,
        start=date(2026, 1, 1),
        end=date(2026, 12, 31),
    )


def test_repeat_hearings_and_deferrals():
    data = report(
        (
            "2026-01-03",
            "scheduled_hearing",
            {
                "application_filed_on": "2025-12-31",
                "filing_url": "https://example.org/file",
            },
        ),
        ("2026-01-03", "deferral", {}),
        ("2026-01-03", "deferral", {}),
        ("2026-01-07", "scheduled_hearing", {}),
        ("2026-01-07", "approval", {"final": True}),
    )
    (case,) = data["cases"]
    assert case["underway_at_start"] and case["days_from_filing"] == 7
    assert case["days_from_first_observation"] == 4
    assert case["repeat_scheduled_hearings"] == 1
    assert data["eligible_case_meetings"] == 2 and data["deferral_rate"] == 0.5


def test_missing_minutes_different_issuers_and_unverified_identity():
    data = report(
        ("2026-01-03", "scheduled_hearing", {}),
        ("2026-01-07", "denial", {"issuer": "Other", "final": True}),
        ("2026-01-09", "approval", {"verified": False}),
    )
    assert data["unlinked_rows"] == 1
    assert len(data["cases"]) == 2
    assert all(c["days_from_filing"] is None for c in data["cases"])
    assert {c["status"] for c in data["cases"]} == {"no_verified_disposition", "denial"}


def test_conflicting_identity_urls_have_no_rate():
    data = report(
        ("2026-01-03", "deferral", {}),
        (
            "2026-01-04",
            "approval",
            {"final": True, "identity_url": "https://example.org/other"},
        ),
    )
    assert len(data["ambiguous"]) == 1 and not data["cases"]
    assert data["eligible_case_meetings"] == 0 and data["deferral_rate"] is None


def test_reused_id_has_no_rate():
    data = report(
        ("2026-01-03", "withdrawal", {"final": True}),
        ("2026-01-07", "scheduled_hearing", {}),
    )
    assert data["ambiguous"] and not data["cases"] and data["deferral_rate"] is None
