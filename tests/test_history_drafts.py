import pytest

from sca.history_drafts import highlights, matches

MOTION = "F.1 A MOTION TO APPROVE the purchase of road salt for $77.17 per ton."
VOTE = "APPROVED (Motion - A/Second - B; Vote: 4-1)"


def page(text):
    return {"page": 3, "text": text, "ocr": True}


def test_proposal_and_vote():
    a, m = highlights(
        [page(MOTION + "\nADJOURNMENT\nOther info.")], [page(MOTION + "\n" + VOTE)]
    )
    assert (
        a["text"] == "Proposed to approve the purchase of road salt for $77.17 per ton."
    )
    assert "vote" not in a
    assert m["vote"] == "4-1" and m["page"] == 3 and m["ocr"]
    assert m["text"].startswith("Approved")


@pytest.mark.parametrize(
    "body",
    [
        MOTION,
        MOTION + "\n" + VOTE.replace("APPROVED", "TABLED"),
        MOTION.replace("77", "88") + "\n" + VOTE,
        MOTION + "\nAmended to remove the cap.\n" + VOTE,
        MOTION + "\n" + VOTE + "\n" + VOTE,
        MOTION + "\n" + MOTION + "\n" + VOTE,
        MOTION + "\nG.1 A MOTION TO APPROVE something else.\n" + VOTE,
    ],
)
def test_ambiguous_outcome(body):
    assert [x["kind"] for x in highlights([page(MOTION)], [page(body)])] == ["agenda"]


def test_conflicting_header():
    text = "Town Council Minutes December 7, 2025 Narragansett Town Council December 7, 2026"
    assert not matches([page(text)], "2026-12-07", "minutes")
    assert matches([page(text.replace("2025", "2026"))], "2026-12-07", "minutes")
