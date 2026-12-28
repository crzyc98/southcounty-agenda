import json

import pytest
from bs4 import BeautifulSoup

from sca.coverage_audit import write_private
from sca.notice_timing import minutes_kind, summary, timestamps, timing


def test_state_filing_hours_across_dst_and_revisions():
    page = BeautifulSoup(
        """
    <input id="HdnAnualStr" value="No"><input id="HdnIspublicAnnouncementnotice" value="No">
    <input id="HdnEmergencyStr" value="No"><input id="HdnMeetingTimeChange" value="1">
    <a onclick="DownloadMeetingFiles()">Agenda filed on Mar  9 2026, 09:00AM</a>
    <a onclick="DownloadMeetingFiles()">Agenda filed on Mar  7 2026, 10:00AM</a>
    <a onclick="DownloadMeetingFiles()">DRAFT, Minutes filed on Mar 10 2026, 10:00AM</a>
    <a onclick="DownloadMeetingFiles()">Approved, Minutes filed on Mar 12 2026, 10:00AM</a>
    """,
        "html.parser",
    )
    record = {
        "town": "Test",
        "date": "2026-03-09",
        "time": "10:00",
        "filing": "1",
        "cancelled": False,
    }
    result = timing(record, page)
    assert result["cohort"] == "rescheduled"
    assert result["notice_hours"] == 47
    assert result["revision_lead_hours"] == [1]
    assert result["draft_hours"] == 24 and result["final_hours"] == 72
    assert timing({**record, "time": "14:00+00:00"}, page) == result
    page.select_one("#HdnEmergencyStr")["value"] = "Yes"
    for link in page.select("a"):
        link.decompose()
    missing = timing({**record, "retrieved_at": "2026-03-01T00:00:00Z"}, page)
    assert missing["cohort"] == "emergency" and missing["notice_hours"] is None
    totals = summary([result, missing])
    assert totals["no_minutes_listed"] == 1
    assert totals["notice_hours"] == {"n": 1, "missing": 1, "median": 47, "p90": 47}
    assert timing({**record, "cancelled": True}, page) is None


@pytest.mark.parametrize(
    ("label", "kind"),
    [
        ("", "final"),
        ("APPROVED ,", "final"),
        ('"approved",', "final"),
        ("Final Approved Minutes,", "final"),
        ("Approved Meeting Minutes,", "final"),
        ("February 21, 2023 Approved Minutes ,", "final"),
        ("Approved - 5.28.26,", "final"),
        ("DRAFT,", "draft"),
        ("REVISED DRAFT,", "draft"),
        ("Draft meeting minutes,", "draft"),
        ("Draft minutes not yet approved,", "draft"),
        ("Unofficial Minutes,", "draft"),
        ("Draft Votes,", "unknown"),
        ("CANCELLED,", "unknown"),
        ("Amended,", "unknown"),
        ("Meeting Schedule,", "unknown"),
        ("Approved draft,", "unknown"),
    ],
)
def test_minutes_labels_seen_in_state_filings(label, kind):
    assert minutes_kind(label) == kind
    page = BeautifulSoup(
        f"<a onclick='DownloadMeetingFiles()'>{label} "
        "Minutes filed on Mar 10 2026, 10:00AM</a>",
        "html.parser",
    )
    assert [k for k, v in timestamps(page).items() if v] == [kind]


def test_private_report_is_replaced_atomically(tmp_path):
    target = tmp_path / "report.json"
    write_private(target, {"n": 1})
    assert target.stat().st_mode & 0o777 == 0o600
    with pytest.raises(TypeError):
        write_private(target, {"n": object()})
    assert json.loads(target.read_text()) == {"n": 1}
    assert list(tmp_path.iterdir()) == [target]
