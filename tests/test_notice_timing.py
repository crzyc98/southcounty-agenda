from bs4 import BeautifulSoup

from sca.notice_timing import summary, timing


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
