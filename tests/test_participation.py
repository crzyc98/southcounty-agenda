import pytest

from sca.participation import instructions

SPEAK = "To speak on this item in person, register with the town clerk by "
WRITTEN = "Deliver written comments on this item to the town clerk by "
CUTOFF = "December 15, 2026 at 4:00 PM ET."
ITEM = "Budget hearing. " + SPEAK + CUTOFF


def test_registration_cutoff():
    assert instructions(ITEM, "2026-12-15") == {
        "channel": "In person",
        "registration": "Register with the town clerk",
        "deadline": "December 15, 2026 at 4:00 PM ET",
        "expires": "2026-12-15T16:00:00-05:00",
    }


def test_summer_sign_in():
    item = "7. Public hearing — To testify on this agenda item in person, sign in\nwith the town clerk by 6/9/2026 at 12 p.m. EDT."
    assert instructions(item, "2026-06-09") == {
        "channel": "In person",
        "registration": "Sign in with the town clerk",
        "deadline": "June 9, 2026 at 12:00 PM ET",
        "expires": "2026-06-09T12:00:00-04:00",
    }


def test_no_registration_only_when_explicit():
    item = "A. Budget: " + WRITTEN + "December 15, 2026 at 4 PM Eastern time."
    result = instructions(item, "2026-12-16")
    assert result["channel"] == "Deliver written comments to the town clerk"
    assert "registration" not in result
    assert instructions(item + " No registration is required.", "2026-12-16") == {
        **result,
        "registration": "No registration required",
    }


@pytest.mark.parametrize(
    "item",
    [
        "General public comment. " + SPEAK + CUTOFF,
        "Open forum. " + SPEAK + CUTOFF,
        "Livestream only. " + SPEAK + CUTOFF,
        "Budget hearing. Watch the livestream at noon.",
        "Budget hearing. No testimony accepted. " + SPEAK + CUTOFF,
        "Budget hearing cancelled. " + SPEAK + CUTOFF,
        ITEM.replace("this item", "the meeting"),
        ITEM.replace("this item", "item 3"),
        ITEM.replace("register", "you may register"),
        ITEM.replace("town clerk", "town clerk at person@example.org"),
        ITEM + " No registration required.",
        ITEM + " Residents only.",
        ITEM + " " + WRITTEN + CUTOFF,
        ITEM + " <script>alert(1)</script>",
    ],
)
def test_link_only_when_scope_or_steps_are_uncertain(item):
    assert instructions(item, "2026-12-15") is None


@pytest.mark.parametrize(
    "cutoff",
    [
        "tomorrow at noon",
        "December 15 at 4 PM ET",
        "December 15, 2026 at 4 PM",
        "December 15, 2026 at 4 PM EDT",
        "December 16, 2026 at 4 PM ET",
        "November 1, 2026 at 1:30 AM ET",
        "March 8, 2026 at 2:30 AM ET",
        "February 29, 2026 at 12 AM ET",
        "12/15/2026 at 4:60 PM ET",
    ],
)
def test_link_only_with_unclear_or_impossible_cutoff(cutoff):
    assert instructions("Budget. " + SPEAK + cutoff, "2026-12-15") is None
