from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from sca import daily, quality
from sca.sources import ri

START = datetime(2026, 12, 14, tzinfo=quality.EASTERN)
SETTINGS = {
    "content": {"preview": True},
    "towns": {"Westerly": {"enabled": True, "coverage": []}},
}


def at(hours):
    return (START + timedelta(hours=hours)).isoformat()


class Evidence:
    """A confirmed site build every ten hours. Corrections are in each one."""

    log = ()

    def weekly_runs(self):
        return [{"id": n, "created_at": at(n * 10)} for n in range(1, 20)]

    def live_check(self, run):
        return run["created_at"] if run["id"] != 2 else None

    def corrections(self, run):
        return self.log


def doc(meeting, posted, **changes):
    return {
        "town": "Westerly",
        "body": "Westerly Town Council",
        "date": "2026-12-21",
        "first_seen": at(1),
        "first_posted": posted,
        "state": {"source": f"https://state/?MeetingID={meeting}", "time": "18:00"},
        **changes,
    }


def review(meeting, hours, ok=True):
    return {"meeting_id": meeting, "reviewed_at": at(hours), "ok": ok}


@pytest.fixture
def measure(monkeypatch):
    monkeypatch.setattr(quality, "approved", lambda r: r["ok"])

    def run(documents, reviews, corrections=(), hours=100, costs=None):
        github = Evidence()
        github.log = list(corrections)
        now = START + timedelta(hours=hours)
        return quality.evaluate(
            dict(enumerate(documents)),
            reviews,
            corrections,
            SETTINGS,
            github,
            now,
            costs=costs,
        )

    return run


def test_timeliness_runs_from_posting_to_the_confirmed_live_site(measure):
    result = measure(
        [
            doc("1", "2026-12-14T00:00"),  # approved at 8, live at 10
            doc("2", "2026-12-14T00:00"),  # approved at 15, run 2 failed, live at 30
            doc("3", "2026-12-14T00:00"),  # only a failed review
            doc("4", None),
            doc("5", at(90)),
        ],
        [
            review("1", 8),
            review("1", 60),
            review("2", 15),
            review("3", 5, ok=False),
            review("4", 5),
        ],
    )
    assert [(a["result"], a["hours"]) for a in result["agendas"]] == [
        ("on time", 10.0),
        ("late", 30.0),
        ("no preview", None),
        ("no posting time", None),
        ("pending", None),
    ]
    assert (result["due"], result["pending"], result["missing_times"]) == (4, 1, 1)
    assert result["percent"] == 25.0
    text = quality.report(result)
    assert "1 of 4 (25.0%) | at least 95% | not met" in text
    assert "Missing posting times: 1" in text


def test_only_agendas_posted_while_previews_were_on_are_counted(measure):
    result = measure(
        [
            doc("1", "2026-12-13T23:59"),
            doc("2", "2026-12-14T09:00", backfill=True),
            doc("3", "2026-12-14T09:00", body="Westerly Zoning Board"),
        ],
        [],
    )
    assert result["agendas"] == [] and result["percent"] is None
    assert "0 agendas due | at least 95% | no data yet" in quality.report(result)
    # The window moves on after four weeks.
    old = measure([doc("1", "2026-12-14T09:00")], [], hours=24 * 40)
    assert old["since"] == "2026-12-26" and old["agendas"] == []


def test_errors_and_late_corrections(measure):
    fix = {"meeting_id": "1", "reported_at": at(12), "withdrawn_at": at(13)}
    late = {"meeting_id": "2", "reported_at": at(12), "withdrawn_at": at(75)}
    reviews = [review(str(n), 5) for n in range(60)]
    result = measure([], reviews, [fix])
    assert (result["errors_per_100"], result["late_corrections"]) == (1.7, 0)
    assert "1 in 60 previews | under 2 | met" in quality.report(result)
    result = measure([], reviews, [fix, late])
    assert (result["errors_per_100"], result["late_corrections"]) == (3.3, 1)
    assert "1 of 2 | 0 | not met" in quality.report(result)


STATE_PAGE = """
<a onclick="x">Agenda filed on Dec 10 2026, 04:16PM by A Clerk</a>
<a onclick="x">Agenda filed on Dec 9 2026, 12:57PM by A Clerk</a>
<a onclick="x">Approved Minutes, Minutes filed on Dec 1 2026, 09:00AM by A Clerk</a>
"""


def test_first_posting_time_survives_revisions_and_falls_back_to_the_state():
    page = BeautifulSoup(STATE_PAGE, "html.parser")
    assert ri.first_filed(page) == "2026-12-09T12:57"
    assert ri.first_filed(BeautifulSoup("", "html.parser")) is None

    calls = []

    def get(url):
        calls.append(url)
        return STATE_PAGE.encode()

    entry = doc("7", None)
    daily.note_posting(entry, get)
    assert entry["first_posted"] == "2026-12-09T12:57"
    assert calls[0].endswith("ViewMeetingDetailByID?MeetingID=7")

    entry = doc("8", None, posted_at="2026-12-09T08:00")
    daily.note_posting(entry, get)
    entry["posted_at"] = "2026-12-11T08:00"
    daily.note_posting(entry, get)
    assert entry["first_posted"] == "2026-12-09T08:00" and len(calls) == 1


def test_operating_costs_report_unrecorded_met_and_over_budget(measure):
    unrecorded = measure([], [], costs={"budget_usd": 30, "items": []})
    assert unrecorded["monthly_cost_usd"] is None
    assert (
        "| Monthly operating cost | not recorded | under $30 | no data yet |"
        in quality.report(unrecorded)
    )
    assert "config/costs.yaml" in quality.report(unrecorded)

    under = measure(
        [],
        [],
        costs={
            "budget_usd": 30,
            "items": [
                {
                    "name": "Domain registration",
                    "annual_usd": 12.0,
                    "since": "2026-12-13",
                },
                {
                    "name": "Buttondown email",
                    "monthly_usd": 9.0,
                    "since": "2026-12-15",
                },
                {
                    "name": "Future add-on",
                    "monthly_usd": 25.0,
                    "since": "2027-01-01",
                },
                {
                    "name": "Expired service",
                    "monthly_usd": 25.0,
                    "until": "2026-12-15",
                },
            ],
        },
    )
    assert under["monthly_cost_usd"] == 10.0
    assert [i["name"] for i in under["cost_items"]] == [
        "Domain registration",
        "Buttondown email",
    ]
    text = quality.report(under)
    assert "| Monthly operating cost | $10.00 | under $30 | met |" in text
    assert "Domain registration ($1.00/mo), Buttondown email ($9.00/mo)" in text

    at_limit = measure(
        [],
        [],
        costs={"budget_usd": 30, "items": [{"name": "Email", "monthly_usd": 30.0}]},
    )
    assert at_limit["monthly_cost_usd"] == 30.0
    assert (
        "| Monthly operating cost | $30.00 | under $30 | not met |"
        in quality.report(at_limit)
    )


@pytest.mark.parametrize(
    "bad_costs",
    [
        {"budget_usd": 0, "items": []},
        {"budget_usd": True, "items": []},
        {"budget_usd": 30, "items": [{"name": "", "monthly_usd": 1}]},
        {
            "budget_usd": 30,
            "items": [{"name": "Both", "monthly_usd": 1, "annual_usd": 12}],
        },
        {"budget_usd": 30, "items": [{"name": "Neither"}]},
        {"budget_usd": 30, "items": [{"name": "Negative", "monthly_usd": -1}]},
    ],
)
def test_invalid_operating_costs_are_rejected(bad_costs):
    with pytest.raises(ValueError):
        quality.summarize_costs(bad_costs, date(2026, 12, 16))


def test_repo_costs_config_loads_cleanly():
    loaded = quality.load_costs(Path("config/costs.yaml"))
    summary = quality.summarize_costs(loaded, date(2026, 12, 16))
    assert summary["budget_usd"] == 30.0
    assert summary["monthly_cost_usd"] is None
    assert summary["items"] == []


def test_prior_revision_does_not_confirm_publication(measure):
    row = measure(
        [doc("1", at(0), sha256="new")], [dict(review("1", 8), sha256="old")]
    )["agendas"][0]
    assert row["sha256"] == "new" and row["live"] is None


def test_owner_work_requires_complete_zero_records(measure):
    def row(entries):
        result = measure([], [], hours=48, costs={"routine_owner_minutes": entries})
        return next(
            line
            for line in quality.report(result).splitlines()
            if "Routine owner work" in line
        )

    entries = {"2026-12-13": 20, "2026-12-16": 30}
    assert row(entries).endswith("| no data yet |")
    entries["2026-12-14"] = 5
    assert row(entries).endswith("5 min (1 of 2 days recorded) | 0 min | not met |")
    entries["2026-12-14"] = 0
    assert row(entries).endswith("| incomplete |")
    entries[date(2026, 12, 15)] = 0
    assert row(entries).endswith("0 min (2 of 2 days recorded) | 0 min | met |")


@pytest.mark.parametrize("value", [False, -1, 1441, 1.5, "0"])
def test_invalid_owner_minutes(value):
    with pytest.raises(ValueError):
        quality.owner_work(
            {"routine_owner_minutes": {"2026-12-14": value}}, START.date(), START.date()
        )
