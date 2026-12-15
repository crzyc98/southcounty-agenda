import json
from datetime import datetime

import pytest

from sca import recaps
from sca.daily import EASTERN, load, save
from sca.minutes import collect, narragansett, north_kingstown, south_kingstown
from sca.sources import pdf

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
    monkeypatch.setattr(collect.pdf, "extract", lambda data, meeting, **_: MINUTES)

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


NARRAGANSETT = """Town Council Meeting Minutes
November 2, 2026
Book 64, Page 32
A. ANNOUNCEMENTS/PRESENTATIONS
A.1 Proclamation - Parks & Recreation Director
A.2 Town Manager's Update – Manager J. Tierney noted the following: Early voting ended.
A.3 Town Council Update – n/a
O PEN FORUM/PUBLIC COMMENT
A resident stated that the beach is crowded.
B. PUBLIC HEARING/DECISION
B.1 A MOTION TO HOLD a public hearing on a license.
HELD (Motion – J. Durkin/Second – J. Colonies; Vote: 5-0)
MOTION TO CONTINUE THE PUBLIC HEARING TO NOVEMBER 16, 2026
CONTINUED (Motion – D. Vignali/Second – J. Colonies; Vote: 5-0)
B.2 A MOTION TO APPROVE the license.
A MOTION TO AMEND to add earlier closing hours.
AMENDED (Motion – R. Torrealday/Second – D. Vignali; Vote: 3-2, J. Colonies and J. Durkin opposed)
APPROVED (Motion – D. Vignali/Second – R. Torrealday; Vote:
3-2, J. Colonies and J. Durkin opposed)
C. CONSENT AGENDA
APPROVED AS PRESENTED (2 ITEMS) (Motion – J. Durkin/Second – D. Vignali; Vote: 5-0)
C.1 A MOTION TO APPROVE utility poles on Congdon St.
Narragansett Town Hall, 25 Fifth Avenue, Narragansett, RI 02882 (401)789-1044
C.2 A MOTION TO APPROVE real estate abatements of $602.62.
NEW BUSINESS
D. TOWN CLERK
D.1 A MOTION TO REAPPOINT two individuals.
REAPPOINTED TWO MEMBERS
(Motion – R. Torrealday/Second – J. Durkin; Vote: 5-0)
D.2 A MOTION TO APPROVE a purchase.
FAILED (Motion – R. Torrealday/Second – J. Durkin; Vote: 2-3)
DISCLOSURE OF EXECUTIVE SESSION VOTES (if any)
A MOTION TO APPROVE THE SETTLEMENT.
(Motion - D. Vignali/Second - J. Colonies; Vote: 5-0)
ADJOURNMENT
TIME: 8:07 PM (Motion – D. Vignali/Second – R. Torrealday; Vote: 5-0)
"""


def test_narragansett_layout():
    items = narragansett.split(NARRAGANSETT)
    assert {item[:3]: narragansett.classify(item) for item in items} == {
        "A.2": "discussion",
        "B.1": "deferral",
        "B.2": "approval",
        "C.1": "approval",
        "C.2": "approval",
        "D.1": "approval",
        "D.2": None,
    }
    votes = {item[:3]: narragansett.extract_vote(item) for item in items}
    assert votes["B.1"]["mover"] == "D. Vignali"
    assert votes["B.2"] == {
        "tally": "3-2",
        "mover": "D. Vignali",
        "seconder": "R. Torrealday",
        "individual": ["J. Colonies and J. Durkin opposed"],
    }
    assert "SETTLEMENT" not in "".join(items)
    # A pulled consent item changes the count, so nothing is assumed approved.
    pulled = narragansett.split(NARRAGANSETT.replace("(2 ITEMS)", "(3 ITEMS)"))
    assert [narragansett.classify(i) for i in pulled if i[0] == "C"] == [None, None]


def test_narragansett_lost_or_unreadable_motion_is_never_approved():
    motion = "D.2 A MOTION TO APPROVE a purchase.\nAPPROVED (Motion – A. B/Second – C. D; Vote: {})"
    assert narragansett.classify(motion.format("3-2")) == "approval"
    assert narragansett.classify(motion.format("2-3")) is None
    assert narragansett.classify(motion.format("unclear")) is None


SOUTH_KINGSTOWN = """REGULAR SESSION
NOVEMBER 9, 2026
3. ROLL CALL
Roll Call is taken.
New Business 12A is brought forward.
12A. The Town Manager reviews the choice of a chief.
UNANIMOUSLY VOTED: to affirm the appointment of the Chief of Police.
8. CONSENT AGENDA
UNANIMOUSLY VOTED: to approve the Consent Agenda as indicated by (CA) on same.
(CA) A. UNANIMOUSLY VOTED: to authorize an award of bid in the amount of $12,513.00.
3

REGULAR SESSION
NOVEMBER 9, 2026
(CA) B. a Farm Retail Sales License for the year.
10. PUBLIC COMMENTS – 30 Minutes
A. A resident comments on the election.
11. PUBLIC HEARINGS
A. A Public Hearing is held.
UNANIMOUSLY VOTED: to close the Public Hearing.
VOTED: to adopt the ordinance.
Council Member Wegimont votes no.
12. NEW BUSINESS
B. UNANIMOUSLY VOTED: to continue to a future meeting the sign plan.
13. TOWN MANAGER’S REPORT
A. The Town Manager reviews winter rates.
UNANIMOUSLY VOTED: to continue the meeting past 11:00 PM.
15. COMMUNICATIONS
A. UNANIMOUSLY VOTED: that a letter is received.
"""


def test_south_kingstown_layout():
    items = south_kingstown.split(SOUTH_KINGSTOWN)
    assert [(i.split(".")[0], south_kingstown.classify(i)) for i in items] == [
        ("12A", "approval"),
        ("(CA) A", "approval"),
        ("(CA) B", None),
        ("A", "approval"),
        ("B", "deferral"),
        ("A", "discussion"),
    ]
    # Closing the hearing was unanimous. The decision was not.
    assert south_kingstown.extract_vote(items[3])["tally"] is None
    assert south_kingstown.extract_vote(items[3])["individual"] == [
        "Council Member Wegimont: votes no"
    ]
    assert south_kingstown.extract_vote(items[5]) is None
    assert south_kingstown.classify("B. VOTED: to adopt it.\nThe motion fails.") is None


def test_south_kingstown_title_case_headings():
    # The layout used since November 23, 2026 reads the same as the old one.
    text = SOUTH_KINGSTOWN
    for old, new in (
        ("3. ROLL CALL", "3. Roll Call"),
        ("8. CONSENT AGENDA", "8. Consent Agenda"),
        ("10. PUBLIC COMMENTS – 30 Minutes", "10. Public Comments"),
        ("11. PUBLIC HEARINGS", "11. Public Hearings"),
        ("12. NEW BUSINESS", "12. New Business"),
        ("13. TOWN MANAGER’S REPORT", "13. Town Manager’s Report"),
        ("15. COMMUNICATIONS", "15. Communications"),
    ):
        assert old in text
        text = text.replace(old, new)
    items = south_kingstown.split(text)
    assert items == south_kingstown.split(SOUTH_KINGSTOWN)

    # A numbered list inside an item is not a new section.
    listed = text.replace(
        "VOTED: to adopt the ordinance.",
        "VOTED: to adopt the ordinance.\n1. Fences\n2. Signs and Lighting",
    )
    assert len(south_kingstown.split(listed)) == len(items)


def test_minutes_may_hold_tables_of_codes_but_not_scrambled_text():
    table = "80 Data Center " + "N " * 13
    assert pdf.garbled(table) and not pdf.garbled(table, tables=True)
    assert pdf.garbled("T o w n C o u n c i l m e e t", tables=True)


def test_attachments_filed_as_minutes_are_not_the_minutes():
    page = collect.BeautifulSoup(
        detail("Presentation - A1, Minutes filed on Oct 27", "Minutes filed on Oct 26"),
        "html.parser",
    )
    assert collect.minutes_link(page)[0] == "Minutes filed on Oct 26"
