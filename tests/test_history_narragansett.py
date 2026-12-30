import json

import pytest

from sca import history_narragansett as hn
from sca import history_review as hr
from sca import recaps
from sca.minutes import narragansett_history as parser

BY = "Motion by Councilor Lawler, seconded by Councilor Kopech to"
NEW = "(Motion – J. Durkin/Second – D. Vignali; Vote: {})"


def unit(text, page=1, **extra):
    return {"page": page, "text": text, **extra}


@pytest.mark.parametrize(
    "text,action,tally",
    [
        (f"7. {BY} approve a truck. So unanimously voted.", "approval", "Unanimous"),
        (
            (
                f"G.2 {BY} award the bid. Motion so voted with 3 in favor; "
                "Councilors Pugh and Ferrandi opposed."
            ),
            "approval",
            "3 in favor",
        ),
        (
            (
                f"9. {BY} introduce, read, pass, and accept as a First Reading an "
                "ordinance. So unanimously voted."
            ),
            "first_reading",
            "Unanimous",
        ),
        (
            "E.1 A MOTION TO APPROVE a lease and AUTHORIZE the Town Manager to sign.\n"
            "APPROVED AND AUTHORIZED " + NEW.format("3-1, R. Torrealday opposed"),
            "approval",
            "3-1",
        ),
    ],
)
def test_reads_each_layout(text, action, tally):
    assert parser.classify(text) == action
    assert parser.extract_vote(text)["tally"] == tally


@pytest.mark.parametrize(
    "text",
    [
        f"7. {BY} approve a truck.",
        f"7. {BY} deny the petition. So unanimously voted.",
        f"7. {BY} approve a truck. Motion failed. So unanimously voted.",
        f"7. {BY} approve a truck. Motion so voted with 2 in favor; Councilor A opposed.",
        (
            f"7. {BY} approve a truck. Amended motion {BY[7:]} table this. "
            "Amended motion so unanimously voted."
        ),
        (
            f"7. {BY} approve a truck. So unanimously voted. {BY} rescind it. "
            "So unanimously voted."
        ),
        "E.1 A MOTION TO APPROVE a lease.\nCONTINUED " + NEW.format("5-0"),
        "E.1 A MOTION TO APPROVE a lease.\nAPPROVED " + NEW.format("2-3"),
        "E.1 A MOTION TO APPROVE a lease.\nAPPROVED AS AMENDED " + NEW.format("5-0"),
        "E.1 A MOTION TO APPROVE the minutes.\nAPPROVED " + NEW.format("5-0"),
    ],
)
def test_unclear_or_routine_motions_are_left_out(text):
    assert parser.classify(text) is None


def test_item_keeps_its_pages_and_drops_later_remarks():
    first = f"8. {BY} approve a\nfence. Staff answered questions."
    second = "Town Council Meeting Minutes\nMay 1, 2023\nBook 62, Page 61\n"
    units = [
        unit(first),
        unit(second + "Motion so unanimously voted.\nThe meeting paused.", 2),
    ]
    ((page, vote_page, text),) = parser.passages(units)
    assert (page, vote_page) == (1, 2)
    assert text.endswith("Motion so unanimously voted.") and "Book" not in text
    later = f"\n{BY} reconsider the fence. So unanimously voted."
    assert not list(parser.passages([units[0], unit(units[1]["text"] + later, 2)]))


def test_unreadable_page_breaks_an_item():
    units = [
        unit(f"8. {BY} approve a"),
        unit("lost", 2, ocr=True),
        unit("fence. So unanimously voted.", 3),
    ]
    assert not list(parser.passages(units))


@pytest.mark.parametrize("count,expected", [(2, 2), (3, 0)])
def test_consent_vote_needs_a_matching_count(count, expected):
    text = (
        f"CONSENT AGENDA:\n{BY} approve the consent agenda as presented "
        f"({count} items). So unanimously voted.\n1. A MOTION TO APPROVE a pump.\n"
        "2. A MOTION TO AWARD the bid for paint.\nNEW BUSINESS:"
    )
    found = list(parser.passages([unit(text)]))
    assert len(found) == expected
    assert all(parser.extract_vote(t)["consent"] for _, _, t in found)


def test_header_must_name_the_council_and_day():
    head = "NARRAGANSETT TOWN COUNCIL\nREGULAR MEETING\nJUNE 03, 2024 MINUTES"
    assert hn.matches([unit(head)], "2024-06-03", "minutes")
    assert not hn.matches([unit(head)], "2024-06-13", "minutes")
    assert not hn.matches([unit(head)], "2024-06-03", "agenda")
    votes = head.replace("REGULAR MEETING", "EXECUTIVE SESSION VOTES")
    assert not hn.matches([unit(votes)], "2024-06-03", "minutes")


def test_archive_layout_uses_the_same_review_gate():
    assert hn.BODY not in recaps.FORMATS
    text = f"7. {BY} approve a truck. So unanimously voted."
    job = {"filing": "1", "date": "2023-05-01", "time": "19:00", "url": "u"}
    job |= {"sha256": "a", "page": 1, "vote_page": 1, "text": text}
    job |= {"action": "approval", "body": hn.BODY}
    source, draft = hr.packet(job, "Public works: a truck purchase was approved.")
    state = json.loads(recaps.STATE.read_text())
    packet, facts = recaps.evaluate(state, source, draft)
    assert packet["source"]["body"] == hn.BODY and not facts
    review = {
        "id": packet["id"],
        "reviewer": hr.CHECKER,
        "checks": [dict(c, confirmed=True) for c in packet["claims"]],
    }
    assert recaps.evaluate(state, source, draft, review)[1] == packet["claims"]


def test_denials_never_reach_review_as_approvals():
    text = "7. {} approve the committee recommendation{}. So unanimously voted."
    assert hn.candidates([unit(text.format(BY, ""))])
    assert not hn.candidates([unit(text.format(BY, " and deny a waiver"))])
