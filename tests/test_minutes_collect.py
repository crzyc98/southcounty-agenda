import json
from datetime import datetime

import pytest

from sca import recaps
from sca.daily import EASTERN, load, save
from sca.minutes import collect, north_kingstown

BODY = "North Kingstown Town Council"
NOW = datetime(2026, 12, 14, 12, tzinfo=EASTERN)
SETTINGS = {"towns": {"North Kingstown": {"enabled": True}}}
SOURCE = collect.dashboard(2296) + "&MeetingID=1097146"
MINUTES = """NOVEMBER 23, 2026 BOOK 112 PAGE
1
1. Call to Order
The meeting was called to order.
I. REPORTS
2. Report on sewer work
Mr. Mollis stated that the work continues.
3. Public Comment
A resident stated a concern.
III. CONSENT AGENDA
4. Award of Grant
VOTED: To award the Wilson Park project in the amount of $251,340.85, as follows:
1. Surface
2. Shade structure
5. First Reading - Amendment to Chapter 21
VOTED: That this shall constitute the First Reading of an Ordinance.
7. Resolution on protections
Councilor Page spoke about it.
A motion was made by Councilor Page, seconded by Councilor Drew and unanimously voted to
adopt the following resolution:
WHEREAS, juvenile records are protected by state law.
6. Report on personnel
Mr. Mollis explained the litigation.
V. ADJOURNMENT
The meeting adjourned.
"""


def detail(*labels):
    links = "".join(
        f"<a onclick=\"DownloadMeetingFiles('\\\\Minutes\\\\{i}.pdf')\">{label}</a>"
        for i, label in enumerate(labels)
    )
    agenda = "<a onclick=\"DownloadMeetingFiles('\\\\Notices\\\\1.pdf')\">Agenda filed on</a>"
    return (agenda + links).encode()


def test_split_and_classify_real_layout():
    items = north_kingstown.split(MINUTES)
    assert [item.split(".")[0] for item in items] == ["1", "2", "3", "4", "5", "7", "6"]
    assert "2. Shade structure" in items[3]
    assert "ADJOURNMENT" not in items[-1]
    passages, others = collect.decisions(BODY, MINUTES)
    assert [north_kingstown.classify(p) for p in passages] == [
        "discussion",
        "approval",
        "first_reading",
        "approval",
    ]
    assert others == 1  # the personnel report
    assert north_kingstown.extract_vote(passages[3])["mover"] == "Page"


def test_a_passage_with_an_unfamiliar_motion_is_never_a_discussion():
    text = (
        "8. Forest Act\nMr. Mancini stated concerns. He then abstained from the vote."
    )
    assert north_kingstown.classify(text) is None
    with pytest.raises(ValueError, match="Recognized"):
        collect.decisions(BODY, f"1. Call to Order\nx\n2. Forest Act\n{text}")


def test_only_the_newest_final_minutes_are_used(tmp_path, monkeypatch):
    save(
        tmp_path / "state.json",
        {"documents": {"a": {"body": BODY, "state": {"source": SOURCE}}}, "towns": {}},
    )
    listed = "".join(
        f'<tr><td><span onclick="ViewMeetingDetails({mid})"><div id="hdnDateSeq">{day}000000'
        "</div></span></td><td>07:00PM</td></tr>"
        for mid, day in ((3, 20261207), (2, 20261123), (1, 20261109), (9, 20250101))
    )
    pages = {
        "EntityID=2296": f'<table id="YesterDayEntitiesSummary"><tbody>{listed}</tbody></table>'.encode(),
        "MeetingID=3": detail(),
        "MeetingID=2": detail(
            "Minutes filed on Dec 8", "draft , Minutes filed on Dec 3"
        ),
        "MeetingID=1": detail(
            "DRAFT, Minutes filed on Nov 23", "Minutes filed on Nov 12"
        ),
        "Minutes": b"pdf",
    }
    monkeypatch.setattr(collect.pdf, "extract", lambda data, meeting: MINUTES)

    def get(url):
        return next(v for k, v in pages.items() if k in url)

    waiting, problems = collect.collect(SETTINGS, get, NOW, tmp_path)
    assert problems == []
    assert [row["filing"] for row in waiting] == ["2"]
    records = load(tmp_path / "recaps.json", {})
    assert records["3"]["status"] == "pending"
    assert records["1"] == {"check": {"ok": False}}
    assert "9" not in records
    documents = load(tmp_path / "state.json", {})["documents"]
    assert len(documents) == 4
    source = load(tmp_path / "minutes/2.json", {})["source"]
    assert source["time"] == "19:00" and "Minutes%5C0.pdf" in source["url"]

    # A published recap leaves the queue. Revised minutes withdraw it.
    records["2"] = {"status": "posted", "source": source}
    save(tmp_path / "recaps.json", records)
    assert collect.collect(SETTINGS, get, NOW, tmp_path)[0] == []
    pages["Minutes"] = b"revised"
    assert len(collect.collect(SETTINGS, get, NOW, tmp_path)[0]) == 1
    assert load(tmp_path / "recaps.json", {})["2"] == {"check": {"ok": False}}

    # An outage keeps what was saved and reports the problem.
    before = json.dumps(load(tmp_path / "recaps.json", {}))
    pages["EntityID=2296"] = b"<html></html>"
    assert collect.collect(SETTINGS, get, NOW, tmp_path)[1]
    assert json.dumps(load(tmp_path / "recaps.json", {})) == before


def test_resolution_clauses_do_not_make_a_decision_sensitive():
    assert not recaps.sensitive_passage(BODY, "7. Policy\nWHEREAS, juvenile records")
    assert recaps.sensitive_passage(BODY, "7. Litigation update\nWHEREAS, x")
