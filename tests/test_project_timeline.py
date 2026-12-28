from sca.project_timeline import DOCKET, SUBJECT, render


def test_private_timeline_requires_consistent_official_records():
    first = {
        "date": "2026-12-01",
        "subject": SUBJECT,
        "page": 2,
        "version": 1,
        "url": "https://www.northkingstownri.gov/AgendaCenter/1",
    }
    second = {
        **first,
        "date": "2026-12-15",
        "url": "https://www.northkingstownri.gov/AgendaCenter/2",
    }

    def preview(rows):
        return render({"repeated_state_dockets": {DOCKET: rows}})

    html = preview([first, second])
    assert html.count("#page=2") == 2 and "outcome remain unknown" in html
    for rows in (
        [],
        [first],
        [first, {**second, "subject": "Different project"}],
        [first, {**second, "url": "https://example.org"}],
    ):
        assert "Timeline unavailable" in preview(rows)


def test_deferral_requires_current_verified_minutes():
    from sca.project_timeline import outcome

    row = {"date": "2026-12-01", "meeting": "1", "sha256": "v1"}
    minutes = {
        "body": "North Kingstown Planning Commission",
        "date": row["date"],
        "status": "verified",
        "draft_minutes": False,
        "action": "deferral",
        "docket": DOCKET,
        "minutes_url": "https://www.northkingstownri.gov/Minutes/1",
    }
    verified = {("1", "v1"): minutes}
    assert outcome(row, verified)["label"] == "Deferred"
    assert outcome({**row, "sha256": "v2"}, verified) is None
    for change in (
        {"draft_minutes": True},
        {"docket": "other"},
        {"status": "pending"},
        {"date": "2026-12-15"},
    ):
        assert outcome(row, {("1", "v1"): {**minutes, **change}}) is None
