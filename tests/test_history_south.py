import json

import pytest

from sca import history_review as hr
from sca import history_south as hs
from sca import recaps
from sca.minutes import south_kingstown_history as parser

HEAD = (
    "REGULAR SESSION\nMAY 12, 2025\nAt a REGULAR SESSION of the Town Council of the "
    "Town of South Kingstown, County of\nWashington"
)


def unit(text, page=1, **extra):
    return {"page": page, "text": text, **extra}


@pytest.mark.parametrize(
    "text,action,tally,individual",
    [
        (
            "A. UNANIMOUSLY VOTED: to authorize a new truck.",
            "approval",
            "Unanimous",
            [],
        ),
        (
            "A. UNANIMOUSLY VOTED: to table to June 9, 2025, a noise rule.",
            "deferral",
            "Unanimous",
            [],
        ),
        (
            "B. VOTED: to authorize a new truck. Council Member Bergner votes no.",
            "approval",
            None,
            ["Council Member Bergner: votes no"],
        ),
        (
            (
                "C. A Public Hearing is held.\nUNANIMOUSLY VOTED: to close the Public "
                "Hearing.\nUNANIMOUSLY VOTED: to adopt amendments to the Zoning Ordinance."
            ),
            "approval",
            "Unanimous",
            [],
        ),
    ],
)
def test_reads_one_clear_decision(text, action, tally, individual):
    assert parser.classify(text) == action
    vote = parser.extract_vote(text)
    assert (vote["tally"], vote["individual"]) == (tally, individual)


@pytest.mark.parametrize(
    "text",
    [
        "A. The Manager reviews a truck.",
        "A. UNANIMOUSLY VOTED: to reject all bids.",
        "A. UNANIMOUSLY VOTED: to refer the matter to the Planning Board.",
        "A. UNANIMOUSLY VOTED: to close the Public Hearing.",
        "A. UNANIMOUSLY VOTED: to continue past 11:00 PM.",
        "A. VOTED: to authorize a truck.",
        "A. VOTED: to authorize a truck. Two members vote no.",
        "A. UNANIMOUSLY VOTED: to authorize a truck. Council Member Rose votes no.",
        "A. The motion fails. UNANIMOUSLY VOTED: to authorize a truck.",
        (
            "A. UNANIMOUSLY VOTED: to authorize a truck.\n"
            "UNANIMOUSLY VOTED: to authorize a plow."
        ),
    ],
)
def test_unclear_decisions_are_left_out(text):
    assert parser.classify(text) is None


def test_item_keeps_its_pages_and_stops_at_the_next_item():
    units = [
        unit("9. NEW BUSINESS\nA. The Director reviews a truck.\n4"),
        unit(
            "REGULAR SESSION\nMAY 12, 2025\nUNANIMOUSLY VOTED: to authorize a truck.\n"
            "New Business Item 9C is brought forward.\nCrews were thanked.\n"
            "B. UNANIMOUSLY VOTED: to authorize a plow.\n"
            "UNANIMOUSLY VOTED: to adjourn at 9:35 PM.",
            2,
        ),
    ]
    first, second = parser.passages(units)
    assert first[:2] == (1, 2)
    assert first[2].endswith("authorize a truck.") and "SESSION" not in first[2]
    assert second == (2, 2, "B. UNANIMOUSLY VOTED: to authorize a plow.")


def test_items_run_together_are_left_out():
    text = (
        "A. The Manager reviews a truck in\nB. The Chief reviews a plow.\n"
        "UNANIMOUSLY VOTED: to authorize a plow."
    )
    assert not list(parser.passages([unit(text)]))


def test_list_inside_a_motion_stays_with_it():
    text = (
        "D. UNANIMOUSLY VOTED: to authorize a permit on these conditions:\n"
        "A. The road is swept."
    )
    ((_, _, found),) = parser.passages([unit(text)])
    assert found == text


def test_unreadable_page_breaks_an_item():
    units = [
        unit("A. The Director reviews a truck."),
        unit("lost", 2, ocr=True),
        unit("UNANIMOUSLY VOTED: to authorize a truck.", 3),
    ]
    assert not list(parser.passages(units))


def test_header_must_name_this_council_alone_and_the_day():
    assert hs.matches([unit(HEAD)], "2025-05-12", "minutes")
    assert not hs.matches([unit(HEAD)], "2025-05-13", "minutes")
    assert not hs.matches([unit(HEAD)], "2025-05-12", "agenda")
    joint = HEAD.replace("At a REGULAR", "At a JOINT")
    assert not hs.matches([unit(joint)], "2025-05-12", "minutes")


@pytest.mark.parametrize(
    "motion",
    [
        "authorize the Town Assessor to abate taxes",
        "authorize the Town Clerk to advertise for Order of Notice a hearing",
        "grant a Victualling License to a cafe",
        "authorize the report and deny the waiver",
        "adopt a proclamation recognizing a coach",
    ],
)
def test_routine_personal_and_denied_items_are_not_candidates(motion):
    assert not hs.candidates([unit(f"A. UNANIMOUSLY VOTED: to {motion}.")])
    assert hs.candidates([unit("A. UNANIMOUSLY VOTED: to authorize a truck.")])


def test_archive_items_need_the_independent_review():
    assert hs.BODY not in recaps.FORMATS
    text = "A. UNANIMOUSLY VOTED: to authorize a new truck."
    job = {"filing": "1", "date": "2023-05-01", "time": "19:00", "url": "u"}
    job |= {"sha256": "a", "page": 1, "vote_page": 1, "text": text}
    job |= {"action": "approval", "body": hs.BODY}
    source, draft = hr.packet(job, "Public works: a truck purchase was approved.")
    state = json.loads(recaps.STATE.read_text())
    packet, facts = recaps.evaluate(state, source, draft)
    assert packet["source"]["body"] == hs.BODY and not facts
    review = {
        "id": packet["id"],
        "reviewer": hr.CHECKER,
        "checks": [dict(c, confirmed=True) for c in packet["claims"]],
    }
    assert recaps.evaluate(state, source, draft, review)[1] == packet["claims"]
