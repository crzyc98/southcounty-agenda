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
        "discussion",  # public comment, kept as one passage
        "approval",
        "first_reading",
        "approval",
    ]
    assert others == 1  # the personnel report
    assert north_kingstown.extract_vote(passages[4])["mover"] == "Page"


def test_a_passage_with_an_unfamiliar_motion_is_never_a_discussion():
    text = (
        "8. Forest Act\nMr. Mancini stated concerns. He then abstained from the vote."
    )
    assert north_kingstown.classify(text) is None
    with pytest.raises(ValueError, match="Recognized"):
        collect.decisions(BODY, f"1. Call to Order\nx\n2. Forest Act\n{text}")


def test_final_minutes_win_and_a_lone_draft_is_marked(tmp_path, monkeypatch):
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
            "DRAFT, Minutes filed on Nov 23", "draft, Minutes filed on Nov 12"
        ),
        "/457/Town-Council": b"<html></html>",
        "Minutes": b"pdf",
    }
    monkeypatch.setattr(collect.pdf, "extract", lambda data, meeting, **_: MINUTES)

    def get(url):
        return next(v for k, v in pages.items() if k in url)

    waiting, problems = collect.collect(SETTINGS, get, NOW, tmp_path)
    assert problems == []
    assert [row["filing"] for row in waiting] == ["1", "2"]
    records = load(tmp_path / "recaps.json", {})
    assert records["3"]["status"] == "pending"
    # Only drafts are filed for meeting 1, so the newest one is used and marked.
    early = load(tmp_path / "minutes/1.json", {})["source"]
    assert early["draft"] is True and "Minutes%5C0.pdf" in early["url"]
    assert "9" not in records
    documents = load(tmp_path / "state.json", {})["documents"]
    assert len(documents) == 4
    source = load(tmp_path / "minutes/2.json", {})["source"]
    assert source["time"] == "19:00" and "Minutes%5C0.pdf" in source["url"]
    assert "draft" not in source

    # A published recap leaves the queue. Revised minutes withdraw it.
    records["2"] = {"status": "posted", "source": source}
    save(tmp_path / "recaps.json", records)
    left = collect.collect(SETTINGS, get, NOW, tmp_path)[0]
    assert [row["filing"] for row in left] == ["1"]
    pages["Minutes"] = b"revised"
    assert len(collect.collect(SETTINGS, get, NOW, tmp_path)[0]) == 2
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


CONSENT_MINUTES = """NOVEMBER 23, 2026 BOOK 112 PAGE
1
1. Call to Order
The meeting was called to order.
I. REPORTS
2. Report by the Town Manager
Town Manager Mollis gave the following report:
[image text] Flock Cameras
[image text] A potential motion to intervene may require an Executive Session
[image text] Human Services $737,7097
Councilor Drew asked about road work and the changes in personnel at the state.
II PUBLIC HEARING
3. Public Comment
Jennifer Lima, 4 Hickory Drive East, stated that she supports the resolution.
Bill Pennoyer spoke about a ceremony. He welcomed the community to attend.
III. CONSENT AGENDA
Motion by Councilor Page, seconded by Councilor Drew and unanimously
VOTED: To approve Consent Agenda Item Numbers 4 through 6 as presented with the
exception of Agenda Item Number 6.
4. Award of Grant
VOTED: To award the Wilson Park project in the amount of $251,340.85.
5. Request for approval of Resolution amending the Personnel Rules & Regulations
A resolution was passed as follows:
WHEREAS, no employee shall continue after becoming a candidate.
6. Approval of Testing
Motion by Councilor Page, seconded by Councilor Drew and unanimously
VOTED: To continue the award to the December 14, 2026 meeting.
IV. NEW BUSINESS
7. Water Quality Certification
Motion by Councilor Page, seconded by Councilor Drew and unanimously
VOTED: That no substantive objection be filed to the certification.
8. Personnel matter
Mr. Mollis explained the matter.
V. ADJOURNMENT
"""


def test_reports_policy_consent_votes_and_objections_are_kept():
    passages, others = collect.decisions(BODY, CONSENT_MINUTES)
    assert [(p.split(".")[0], north_kingstown.classify(p)) for p in passages] == [
        ("2", "discussion"),  # slides mention a motion and a closed session
        ("3", "discussion"),
        ("4", "approval"),
        ("5", "approval"),  # rules for all staff are policy, not a personnel matter
        ("6", "deferral"),
        ("7", "no_objection"),
    ]
    assert others == 1  # item 8 is still withheld
    votes = [recaps.format_vote(north_kingstown.extract_vote(p)) for p in passages]
    shared = (
        "Voted on with the consent agenda · Unanimous · Motion: Page / Second: Drew"
    )
    assert votes == [
        None,
        None,
        shared,
        shared,
        *["Unanimous · Motion: Page / Second: Drew"] * 2,
    ]
    assert "Consent agenda motion:" not in passages[4]  # excepted from the motion
    assert north_kingstown.speakers(passages[1]) == ["Jennifer Lima", "Bill Pennoyer"]


def test_an_unclear_consent_motion_is_attached_to_nothing():
    text = CONSENT_MINUTES.replace("Item Numbers 4 through 6", "the items listed")
    passages, _ = collect.decisions(BODY, text)
    assert not any("Consent agenda motion:" in p for p in passages)


def draft_for(passages, index, action, summary, **extra):
    item = {"passage": index, "action": action, "summary": summary, **extra}
    return recaps.claims(BODY, passages, {"drafter": "claude-test", "items": [item]})


def test_public_comment_and_image_text_limits():
    passages, _ = collect.decisions(BODY, CONSENT_MINUTES)
    ok = "At public comment, residents backed a resolution and invited people to a ceremony."
    assert draft_for(passages, 1, "discussion", ok)
    for bad in (
        "At public comment, Jennifer Lima backed the resolution.",
        "At public comment, Mr. Pennoyer invited people to a ceremony.",
        "A resident of 4 Hickory Drive East backed the resolution.",
    ):
        with pytest.raises(ValueError, match="public comment"):
            draft_for(passages, 1, "discussion", bad)
    assert draft_for(passages, 0, "discussion", "The town manager reported on cameras.")
    with pytest.raises(ValueError, match="image"):
        draft_for(
            passages, 0, "discussion", "Human services spending reached 737,7097."
        )
    with pytest.raises(ValueError, match="Uncited"):
        draft_for(
            passages, 0, "discussion", "The manager reported.", amount="$737,7097"
        )
    facts = draft_for(passages, 2, "approval", "The park project was awarded.")
    assert facts[-1]["value"].startswith("Voted on with the consent agenda")


def test_recap_lines_are_short_plain_and_lead_with_the_subject():
    passages, _ = collect.decisions(BODY, CONSENT_MINUTES)
    assert draft_for(passages, 2, "approval", "The council president opened bids.")
    for bad, reason in (
        ("Councilors awarded the park project.", "subject"),
        ("The council awarded the park project.", "subject"),
        ("The park project was a sole-source award.", "plain word"),
        ("Victualling licenses were renewed.", "plain word"),
        ("The park project was awarded. " + "x" * 140, "Invalid recap summary"),
    ):
        with pytest.raises(ValueError, match=reason):
            draft_for(passages, 2, "approval", bad)


def test_a_ceiling_is_shown_only_as_a_capped_amount():
    passage = (
        "4. Lease financing\nA resolution was passed as follows:\n"
        "the total amount financed shall not exceed\n$203,550.60 without further action."
        " A fee of $500.00 applies."
    )
    draft = {
        "passage": 0,
        "action": "approval",
        "summary": "The lease financing was approved.",
    }
    facts = recaps.claims(
        BODY,
        [passage],
        {"drafter": "x", "items": [{**draft, "capped_amount": "$203,550.60"}]},
    )
    assert {"passage": 0, "field": "capped_amount", "value": "$203,550.60"} in facts
    for wrong in ({"capped_amount": "$500.00"}, {"capped_amount": "$1.00"}):
        with pytest.raises(ValueError):
            recaps.claims(
                BODY, [passage], {"drafter": "x", "items": [{**draft, **wrong}]}
            )


NK_ORG_MINUTES = """DECEMBER 7, 2026 BOOK 112 PAGE
1
1. Call to Order
The Regular Meeting was called to order by President Mancini.
4. Public Comment
There was no Public Comment.
I. NEW BUSINESS
5. Approval of Minutes
Motion by Councilor Drew, seconded by Councilor Page and unanimously
VOTED: To approve the minutes of November 23, 2026.
7. Administration of Oath of Office to the Town Council Elect
Senator Valverde administered the Oath of Office to the newly certified Town Council.
10. Election of Town Council President
Motion by Councilor Page, seconded by Councilor Drew and unanimously
VOTED: To elect Councilor Gregory A. Mancini as President of the North Kingstown Town Council
by the following Roll Call Vote:
Councilor Drew - Aye
Councilor Page - Aye
Councilor Plavicki - Aye
Councilor Weinstein - Aye
Councilor Mancini - Aye
12. Election of Town Council President Pro-Tem
Motion by Councilor Drew, seconded by Councilor Weinstein and unanimously
VOTED: To elect Councilor Kimberly Ann Page as President Pro-Tem of the North Kingstown Town Council
by the following Roll Call Vote:
Councilor Drew - Aye
Councilor Page - Aye
Councilor Plavicki - Aye
Councilor Weinstein - Aye
President Mancini - Aye
18. Appointment of Bond Counsel
Motion by Councilor Page, seconded by Councilor Drew and unanimously
VOTED: That the law firm of Taft & McSally LLP is hereby reappointed as Bond Counsel for the Town of North Kingstown.
II. ADJOURNMENT
The meeting adjourned at 6:24 p.m.
"""

NARRAGANSETT_ORG_MINUTES = """Town Council Meeting Minutes
November 30, 2026
Book 64, Page 73
ORGANIZATIONAL ACTIONS
SWEARING IN OF TOWN COUNCIL MEMBERS
Clerk S. Masson administered the oath of office.
ELECTION OF TOWN COUNCIL PRESIDENT
Councilor R. Friday nominated Councilor J. Pugh.
COUNCILOR R. FRIDAY NOMINATED COUNCILOR J. PUGH
Roll Call Vote:
M. Brady – Aye, T. Callahan – Aye, R. Friday – Aye, J. Pugh – Aye, L. Weisz-Nesshoever – Aye
ELECTION OF TOWN COUNCIL PRESIDENT TEMPORE
Councilor R. Friday nominated Councilor T. Callahan.
COUNCILOR R. FRIDAY NOMINATED COUNCILOR T. CALLAHAN
Roll Call Vote:
M. Brady – Aye, T. Callahan – Aye, R. Friday – Aye, J. Pugh – Aye, L. Weisz-Nesshoever – Aye
OPEN FORUM/PUBLIC COMMENT
A resident addressed the Council.
ADJOURNMENT
TIME: 6:12PM (Motion – T. Callahan/Second – M. Brady; Vote: 5-0)
"""

SK_ORG_MINUTES = """REGULAR SESSION
NOVEMBER 30, 2026
1. A. PLEDGE OF ALLEGIANCE TO THE FLAG
The Pledge of Allegiance is given.
B. LAND ACKNOWLEDGEMENT STATEMENT
The Land Acknowledgement Statement is read.
2. SWEARING IN CEREMONY
A. Town Council
The newly-elected members of the Town Council are sworn in.
B. School Committee
The newly elected members of the School Committee are sworn in.
C. Nomination and Election of Officers of the Town Council for the 2026-2028 Term
A. Nomination and Election of President
A vote is taken on the nomination of Deborah D. Bergner for the office of President of the Town Council, and the motion fails by a vote of 4 to 1.
Council Member Bergner votes in favor.
A vote is taken on the nomination of Rory H. McEntee for the office of President of the Town Council, and it is
VOTED: to elect Rory H. McEntee as President of the Town Council for the ensuing term of two years, until November 2028.
Council Member Bergner votes against.
B. Nomination and Election of Vice-President
A roll call vote is taken on the nomination of Council Member Deborah D. Bergner for the office of Vice President of the Town Council, and the motion fails by a vote of 4 to 1.
Alley – nay Bergner – aye Marran – nay McEntee – nay Wegimont - nay
A roll call vote is taken on the nomination of Council Member Michael K. Marran for the office of Vice President of the Town Council, and it is
VOTED: to elect Michael K. Marran as Vice President of the Town Council for the ensuing term of two years, until November 2028.
Alley – aye Bergner – nay Marran – aye McEntee – aye Wegimont - aye
UNANIMOUSLY VOTED: to adjourn at 8:13 PM.
"""


def test_organizational_meetings_are_read_for_all_three_councils():
    nk_passages, nk_others = collect.decisions(BODY, NK_ORG_MINUTES)
    assert nk_others == 0
    assert [p.split(".")[0] for p in nk_passages] == ["10", "12", "18"]
    assert [north_kingstown.classify(p) for p in nk_passages] == ["approval"] * 3
    assert (
        recaps.format_vote(north_kingstown.extract_vote(nk_passages[0]))
        == "Unanimous · Motion: Page / Second: Drew"
    )
    split_nk = (
        "10. Election of Town Council President\n"
        "Motion by Councilor Page, seconded by Councilor Drew and was VOTED: To elect "
        "Councilor Mancini as President by the following Roll Call Vote:\n"
        "Councilor Drew - Aye\nCouncilor Page - Aye\nCouncilor Plavicki - Aye\n"
        "Councilor Weinstein - Nay\nCouncilor Mancini - Aye"
    )
    assert north_kingstown.classify(split_nk) == "approval"
    assert north_kingstown.extract_vote(split_nk) == {
        "tally": "4-1",
        "mover": "Page",
        "seconder": "Drew",
        "individual": ["Councilor Weinstein: Nay"],
    }
    lost_nk = split_nk.replace("Councilor Drew - Aye", "Councilor Drew - Nay").replace(
        "Councilor Page - Aye", "Councilor Page - Nay"
    )
    assert north_kingstown.classify(lost_nk) is None

    narr_passages, narr_others = collect.decisions(
        "Narragansett Town Council", NARRAGANSETT_ORG_MINUTES
    )
    assert narr_others == 0
    assert [p.splitlines()[0] for p in narr_passages] == [
        "ELECTION OF TOWN COUNCIL PRESIDENT",
        "ELECTION OF TOWN COUNCIL PRESIDENT TEMPORE",
    ]
    assert [narragansett.classify(p) for p in narr_passages] == ["approval", "approval"]
    assert narragansett.extract_vote(narr_passages[0]) == {
        "tally": "5-0",
        "mover": None,
        "seconder": None,
        "individual": [],
    }
    split_narr = narr_passages[0].replace("T. Callahan – Aye", "T. Callahan – Nay")
    assert narragansett.classify(split_narr) == "approval"
    assert narragansett.extract_vote(split_narr) == {
        "tally": "4-1",
        "mover": None,
        "seconder": None,
        "individual": ["T. Callahan: Nay"],
    }
    lost_narr = split_narr.replace("M. Brady – Aye", "M. Brady – Nay").replace(
        "R. Friday – Aye", "R. Friday – Nay"
    )
    assert narragansett.classify(lost_narr) is None

    sk_passages, sk_others = collect.decisions(
        "South Kingstown Town Council", SK_ORG_MINUTES
    )
    assert sk_others == 0
    assert [p.splitlines()[0] for p in sk_passages] == [
        "A. Nomination and Election of President",
        "B. Nomination and Election of Vice-President",
    ]
    assert [south_kingstown.classify(p) for p in sk_passages] == [
        "approval",
        "approval",
    ]
    assert south_kingstown.extract_vote(sk_passages[0]) == {
        "tally": None,
        "mover": None,
        "seconder": None,
        "individual": ["Council Member Bergner: votes against"],
    }
    assert south_kingstown.extract_vote(sk_passages[1]) == {
        "tally": "4-1",
        "mover": None,
        "seconder": None,
        "individual": ["Bergner: nay"],
    }
    # A failed nomination without a winning election vote is never an approval.
    assert (
        south_kingstown.classify(
            "A. Nomination and Election of President\n"
            "A vote is taken on the nomination of Deborah D. Bergner, and the motion fails by a vote of 4 to 1."
        )
        is None
    )
    # Two discussion-only items do not satisfy the short-meeting exception.
    two_discussions = (
        "1. Call to Order\nx\n2. Report A\nMr. Mollis stated updates.\n"
        "3. Report B\nMr. Mollis explained updates.\n"
    )
    with pytest.raises(ValueError, match="Recognized"):
        collect.decisions(BODY, two_discussions)


def test_parser_only_change_keeps_verified_recap_when_extracted_source_is_identical(
    tmp_path, monkeypatch
):
    save(
        tmp_path / "state.json",
        {"documents": {"a": {"body": BODY, "state": {"source": SOURCE}}}, "towns": {}},
    )
    listed = (
        '<tr><td><span onclick="ViewMeetingDetails(2)">'
        '<div id="hdnDateSeq">20261123000000</div></span></td><td>07:00PM</td></tr>'
    )
    pages = {
        "EntityID=2296": f'<table id="YesterDayEntitiesSummary"><tbody>{listed}</tbody></table>'.encode(),
        "MeetingID=2": detail("Minutes filed on Dec 8"),
        "/457/Town-Council": b"<html></html>",
        "Minutes": b"pdf-bytes-v1",
    }
    extracted = MINUTES
    monkeypatch.setattr(collect.pdf, "extract", lambda data, meeting, **_: extracted)

    def get(url):
        return next(v for k, v in pages.items() if k in url)

    waiting, problems = collect.collect(SETTINGS, get, NOW, tmp_path)
    assert problems == []
    assert [row["filing"] for row in waiting] == ["2"]

    source = load(tmp_path / "minutes/2.json", {})["source"]
    posted = {"status": "posted", "source": source, "draft": {"drafter": "x"}}
    save(tmp_path / "recaps.json", {"2": posted})

    # Parser hash changes (e.g. ruff format), PDF bytes and extracted source stay identical.
    monkeypatch.setattr(collect, "version_of", lambda parser, data: "parser-v2-hash")
    waiting, problems = collect.collect(SETTINGS, get, NOW, tmp_path)
    assert problems == []
    assert waiting == []
    assert load(tmp_path / "recaps.json", {})["2"] == posted
    saved = load(tmp_path / "minutes/2.json", {})
    assert saved["sha256"] == "parser-v2-hash"
    assert saved["pdf_sha256"]

    # Parser hash changes again AND extracted source actually changes -> recap withdrawn.
    extracted = MINUTES.replace("$251,340.85", "$260,000.00")
    monkeypatch.setattr(collect, "version_of", lambda parser, data: "parser-v3-hash")
    waiting, problems = collect.collect(SETTINGS, get, NOW, tmp_path)
    assert problems == []
    assert [row["filing"] for row in waiting] == ["2"]
    assert load(tmp_path / "recaps.json", {})["2"] == {"check": {"ok": False}}

    # Re-publish, then parser change causes extraction failure -> recap withdrawn.
    source_v3 = load(tmp_path / "minutes/2.json", {})["source"]
    save(tmp_path / "recaps.json", {"2": {"status": "posted", "source": source_v3}})

    def fail_extract(data, meeting, **_):
        raise ValueError("Unfamiliar layout")

    monkeypatch.setattr(collect.pdf, "extract", fail_extract)
    monkeypatch.setattr(collect, "version_of", lambda parser, data: "parser-v4-hash")
    waiting, problems = collect.collect(SETTINGS, get, NOW, tmp_path)
    assert waiting == []
    assert len(problems) == 1
    assert load(tmp_path / "recaps.json", {})["2"] == {"check": {"ok": False}}
    assert not (tmp_path / "minutes/2.json").exists()
