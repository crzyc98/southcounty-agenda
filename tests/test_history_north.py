from sca.history_north import highlights, matches


def test_north_kingstown_deferral():
    agenda = [
        {
            "page": 3,
            "text": "23 Approval of Wickford Middle School Third Party Testing\n24 Another item",
        }
    ]
    minutes = [
        {"page": 1, "text": "1. Call to Order\n8. Report\n16. License"},
        {
            "page": 17,
            "text": "23. Approval of Wickford Middle School Third Party Testing\nMotion by Councilor Page, seconded by Councilor Drew and unanimously\nVOTED: To continue the cost of testing to December 14, 2026.",
        },
    ]
    topic, decision = highlights(agenda, minutes)
    assert topic["kind"] == "agenda"
    assert decision["action"] == "deferral" and decision["page"] == 17
    assert decision["vote"] == "Unanimous"
    minutes[-1]["ocr"] = True
    assert list(highlights(agenda, minutes)) == [topic]


def test_header_date():
    units = [
        {
            "page": 1,
            "text": "NOVEMBER 23, 2026 BOOK 112 PAGE 1 Town Council of the Town of North Kingstown",
        }
    ]
    assert matches(units, "2026-11-23", "minutes")
    assert not matches(units, "2026-11-22", "minutes")
