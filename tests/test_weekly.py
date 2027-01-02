import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest

from sca import weekly
from sca.summaries import build, fingerprint


def test_saturday_rollover():
    assert weekly.next_monday(date(2026, 12, 26)) == date(2026, 12, 28)
    assert weekly.next_monday(date(2026, 12, 31)) == date(2027, 1, 4)


def test_refresh_covers_the_coming_week_from_sunday():
    assert weekly.expected_monday(date(2026, 12, 26)) == date(2026, 12, 21)
    assert weekly.expected_monday(date(2026, 12, 27)) == date(2026, 12, 28)
    assert weekly.expected_monday(date(2026, 12, 28)) == date(2026, 12, 28)
    assert weekly.expected_monday(date(2027, 1, 2)) == date(2026, 12, 28)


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
    # Only the search index and the public weekly exports may be served.
    public = tmp_path / "public"
    published = {p.relative_to(public).as_posix() for p in public.rglob("*.json")}
    assert published == {"search.json", "meetings.json"} | {
        f"archive/{p.parent.name}/meetings.json"
        for p in Path("data").glob("????-??-??/summaries.json")
    }
    assert "warnings=" in (tmp_path / "outputs").read_text()


def test_site_builds_once_the_accuracy_gate_passes(tmp_path, monkeypatch):
    monkeypatch.setenv("MODE", "test")
    monkeypatch.setenv("SITE_URL", "https://example.org/")
    monkeypatch.setenv("PUBLISH_DIR", str(tmp_path / "public"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "report"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "outputs"))
    # The real settings, as if pilot/accuracy.json recorded a pass.
    monkeypatch.setattr(weekly.accuracy, "load", lambda *_: {"passed_on": "2027-01-11"})
    weekly.main()
    assert (tmp_path / "public/index.html").is_file()


def test_council_pages_publish_only_after_the_gate(tmp_path, monkeypatch):
    monkeypatch.setenv("MODE", "test")
    monkeypatch.setenv("SITE_URL", "https://example.org/")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "report"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "outputs"))
    assert not weekly.council_gate_passed(tmp_path)
    for launched in (False, True):
        public = tmp_path / str(launched)
        monkeypatch.setenv("PUBLISH_DIR", str(public))
        monkeypatch.setattr(
            weekly,
            "council_gate_passed",
            lambda launched=launched: launched,
        )
        weekly.main()
        assert (public / "council/index.html").exists() == launched
        assert ("council/index.html" in (public / "index.html").read_text()) == launched
        archive_page = (public / "archive/2026-12-14/index.html").read_text()
        for clock in ("1730", "1800"):
            target = f"council/westerly/2026-12-14-{clock}/index.html"
            assert (f"../../{target}" in archive_page) == launched
            assert (public / target).is_file() == launched
            if launched:
                page = (public / target).read_text()
                assert "PM · 45 Broad Street" in page
                assert "AI preview" in page
    assert "../index.html" in (public / "council/index.html").read_text()


def test_refresh_updates_the_current_week_only(tmp_path, monkeypatch):
    monkeypatch.setenv("SITE_URL", "https://example.org/")
    monkeypatch.setenv("PUBLISH_DIR", str(tmp_path / "public"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "report"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "outputs"))
    monkeypatch.setenv("MODE", "refresh")
    calls = []

    def refresh(folder, client, now):
        calls.append((folder.name, now))
        return ["queued", "source conflict", "validation error"]

    monkeypatch.setattr(weekly, "refresh", refresh)
    monkeypatch.setattr(weekly, "council_gate_passed", lambda **_: False)
    monkeypatch.setattr(weekly, "warnings", lambda _: [])
    monkeypatch.setattr(
        weekly,
        "read",
        lambda *_: {
            "midweek": {"1": "version"},
            "meetings": {
                "1": {"status": "review", "error": "Summary pending editorial review."},
                "2": {"status": "review", "error": "Excerpt missing from agenda"},
            },
        },
    )

    class Clock(weekly.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromisoformat(moment).replace(tzinfo=tz)

    monkeypatch.setattr(weekly, "datetime", Clock)
    latest = date.fromisoformat(
        max(Path("data").glob("????-??-??/summaries.json")).parent.name
    )
    midweek = f"{(latest + timedelta(days=2)).isoformat()}T06:41"
    moment = midweek
    weekly.main()
    assert calls == [(latest.isoformat(), midweek)]
    # Source problems still alert while queued drafts await the subscription task.
    assert "warnings=2\n" in (tmp_path / "outputs").read_text()
    assert "3 source or review warnings" in (tmp_path / "report").read_text()
    # The saved week is over and Saturday's build left nothing, so collect this
    # week. The stub saves no files, which stops the run before it publishes.
    following = (latest + timedelta(days=7)).isoformat()
    moment = f"{following}T06:41"
    with pytest.raises(RuntimeError, match="newer digest"):
        weekly.main()
    assert calls[1:] == [(following, moment)]


@pytest.mark.parametrize("moment", ["2026-12-27T06:41", "2026-12-28T19:00"])
def test_refresh_publishes_a_recovered_week(tmp_path, monkeypatch, moment):
    root = Path.cwd()
    for name in ("config", "templates"):
        (tmp_path / name).symlink_to(root / name)
    shutil.copytree(
        root / "data/2026-12-21",
        tmp_path / "data/2026-12-21",
        ignore=shutil.ignore_patterns("raw"),
    )
    monkeypatch.chdir(tmp_path)
    for name, value in {
        "MODE": "refresh",
        "SITE_URL": "https://example.org/",
        "PUBLISH_DIR": "public",
        "GITHUB_STEP_SUMMARY": "report",
        "GITHUB_OUTPUT": "outputs",
    }.items():
        monkeypatch.setenv(name, value)
    text = "The planning board will hold a public hearing."
    row = {
        "town": "Exeter",
        "body": "Exeter Planning Board",
        "date": "2026-12-29",
        "time": "18:00",
        "source": "https://example.org/?MeetingID=1",
        "agenda_url": "https://example.org/1.pdf",
        "agenda_text": text,
        "location": None,
    }

    def collect(monday, folder, client, now):
        folder.mkdir(exist_ok=True)
        (folder / "meetings.json").write_text(json.dumps([row]))
        (folder / "failures.json").write_text("[]")
        return 1, 0

    class Clock(weekly.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromisoformat(moment).replace(tzinfo=tz)

    editions = []
    monkeypatch.setattr(weekly, "datetime", Clock)
    monkeypatch.setattr(weekly, "collect", collect)
    monkeypatch.setattr(
        weekly,
        "enrich",
        lambda folder, *_: (folder / "agendas.json").write_text("[]"),
    )
    monkeypatch.setattr(weekly, "save_upcoming", lambda *_: [])
    monkeypatch.setattr(weekly, "council_gate_passed", lambda **_: False)
    monkeypatch.setattr(
        weekly, "sunday_edition", lambda *_: editions.append(1) or ("Built", [])
    )
    weekly.main()
    outputs = Path("outputs").read_text()
    assert "week=2026-12-28\n" in outputs and "warnings=0\n" in outputs
    assert "December 28, 2026" in Path("public/index.html").read_text()
    sunday = moment.startswith("2026-12-27")
    assert ("Waiting for previews" in Path("report").read_text()) == sunday
    # The Sunday edition is built only once the first previews are in.
    folder = Path("data/2026-12-28")
    draft = {
        "fingerprint": fingerprint(row),
        "flags": ["hearing"],
        "bullets": [text],
        "evidence": [text],
    }
    build(folder, now=moment, drafts={"1": draft})
    assert not editions
    weekly.main()
    assert len(editions) == sunday


def test_conflicting_dates_keep_notice_links_in_warning(monkeypatch):
    reports = {
        "failures.json": [],
        "summaries.json": {
            "meetings": {"1": {"source": "official", "status": "unavailable"}}
        },
        "agendas.json": [
            {
                "body": "Library",
                "source": "official",
                "platform": None,
                "errors": [{"error": "First date in document differs"}],
            }
        ],
    }
    monkeypatch.setattr(weekly, "read", lambda folder, name: reports[name])
    assert weekly.warnings(None) == [
        "Library: First date in document differs — summary withheld. Check official filing official"
    ]


DATE_CONFLICT = "First date in document 'January 26' differs from 2026-12-21"
FILING = "https://opengov.sos.ri.gov/OpenMeetingsPublic/OpenMeetingDashboard?MeetingID=1097430"
DATE_WARNING = (
    f"Library: {DATE_CONFLICT} — summary withheld. Check official filing {FILING}"
)


@pytest.mark.parametrize(
    "flags, errors, expected",
    [
        ({"annual_calendar": True}, [DATE_CONFLICT], []),
        ({"annual_calendar": False}, [DATE_CONFLICT], [DATE_WARNING]),
        ({}, [DATE_CONFLICT], [DATE_WARNING]),
        ({"annual_calendar": True}, [DATE_CONFLICT, "HTTP 503"], ["Library: HTTP 503"]),
    ],
)
def test_only_annual_calendar_date_conflicts_are_expected(
    monkeypatch, flags, errors, expected
):
    meeting = {"source": FILING, "body": "Library"}
    reports = {
        "failures.json": [],
        "meetings.json": [{**meeting, **flags}],
        "agendas.json": [
            {**meeting, "platform": None, "errors": [{"error": e} for e in errors]}
        ],
        "summaries.json": {
            "meetings": {
                "1097430": {
                    **meeting,
                    "status": "unavailable",
                    "error": "No verified text.",
                }
            }
        },
    }
    monkeypatch.setattr(weekly, "read", lambda folder, name: reports[name])
    assert weekly.warnings(None) == expected


def test_push_correction_verification_is_scoped_to_corrections_file():
    import yaml

    workflow = yaml.safe_load(Path(".github/workflows/weekly.yml").read_text())
    steps = workflow["jobs"]["digest"]["steps"]
    verify = next(
        s
        for s in steps
        if s.get("name")
        == "Verify published correction pages match the withdrawal build"
    )
    condition = verify["if"]
    assert "github.event_name == 'push'" in condition
    assert "pilot/corrections.json" in condition
    assert "added" in condition and "modified" in condition


def test_merged_midweek_previews_publish_without_the_correction_check():
    import yaml

    workflow = yaml.safe_load(Path(".github/workflows/weekly.yml").read_text())
    # YAML 1.1 reads the bare key `on` as true.
    push = workflow[True]["push"]
    assert push["branches"] == ["main"]
    assert push["paths"] == [
        "pilot/corrections.json",
        "pilot/reviews.json",
        "pilot/recaps.json",
        "pilot/budget-guides.json",
        "data/*/summaries.json",
        "data/history.json",
    ]
    job = workflow["jobs"]["digest"]
    assert "github.event_name == 'push' && 'publish_saved'" in job["env"]["MODE"]
    (verify,) = [s for s in job["steps"] if "correction pages" in s.get("name", "")]
    assert "summaries.json" not in verify["if"]
