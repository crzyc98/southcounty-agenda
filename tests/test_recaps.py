import json
import sys

import pytest

from sca import recaps

FORMAT_SPECS = [
    (
        "North Kingstown Town Council",
        [
            {"passage": 0, "action": "discussion"},
            {"passage": 1, "action": "deferral", "vote": "unanimously"},
            {"passage": 2, "action": "approval", "amount": "$251,340.85"},
        ],
    ),
    (
        "Narragansett Town Council",
        [
            {"passage": 0, "action": "discussion"},
            {"passage": 1, "action": "deferral", "vote": "5-0"},
            {"passage": 2, "action": "approval", "amount": "$50,387.50", "vote": "5-0"},
        ],
    ),
    (
        "South Kingstown Town Council",
        [
            {"passage": 0, "action": "discussion"},
            {"passage": 1, "action": "deferral", "vote": "UNANIMOUSLY VOTED"},
            {
                "passage": 2,
                "action": "approval",
                "amount": "$2,687.00",
                "vote": "UNANIMOUSLY VOTED",
            },
        ],
    ),
]


def load_controls(body):
    name, _ = recaps.FORMATS[body]
    return json.loads((recaps.FIXTURES / f"{name}.json").read_text())


def sample_source(body, *, version="v1"):
    cases = load_controls(body)
    return {
        "body": body,
        "date": "2026-11-23",
        "version": version,
        "url": f"https://example.org/{body.lower().replace(' ', '-')}-{version}.pdf",
        "passages": [cases["discussion"], cases["deferral"], cases["approval"]],
    }


def approve_packet(packet, reviewer="gemini-4-neon (automated)"):
    return {
        "id": packet["id"],
        "reviewer": reviewer,
        "checks": [dict(claim, confirmed=True) for claim in packet["claims"]],
    }


@pytest.mark.parametrize("body", sorted(recaps.FORMATS))
@pytest.mark.parametrize("label", sorted(recaps.CASES))
def test_every_registered_format_passes_separate_controls(body, label):
    cases = load_controls(body)
    _, module = recaps.FORMATS[body]
    assert module.classify(cases[label]) == label


@pytest.mark.parametrize("body", sorted(recaps.FORMATS))
def test_parsers_reject_other_town_formats_and_ambiguous_or_blank_text(body):
    _, module = recaps.FORMATS[body]
    for blank in ("", "   ", None, 42):
        assert module.classify(blank) is None
    for other_body in recaps.FORMATS:
        if other_body == body:
            continue
        for text in load_controls(other_body).values():
            assert module.classify(text) is None
    own = load_controls(body)
    assert module.classify(own["deferral"] + "\n" + own["approval"]) is None


def test_unqualified_and_unregistered_bodies_stay_links_only():
    body = "North Kingstown Town Council"
    source = sample_source(body)
    draft = {
        "drafter": "claude-sonnet-4-5",
        "items": [{"passage": 0, "action": "discussion"}],
    }
    assert recaps.evaluate({}, source, draft) == (None, [])
    unknown = {**source, "body": "Exeter Town Council"}
    assert recaps.evaluate({}, unknown, draft) == (None, [])


@pytest.mark.parametrize("body,items", FORMAT_SPECS)
def test_independent_model_verifies_every_action_amount_and_vote(body, items):
    state = {}
    recaps.qualify(state, body)
    source = sample_source(body)
    draft = {"drafter": "claude-sonnet-4-5", "items": items}

    packet, verified = recaps.evaluate(state, source, draft)
    assert packet is not None and verified == []
    assert len(packet["claims"]) == sum(len(item) - 1 for item in items)

    # Same-model reviewer or missing automated role cannot release facts.
    same = approve_packet(packet, reviewer="claude-sonnet-4-5 (automated)")
    assert recaps.evaluate(state, source, draft, same) == (packet, [])
    unmarked = approve_packet(packet, reviewer="gemini-4-neon")
    assert recaps.evaluate(state, source, draft, unmarked) == (packet, [])

    # Incomplete or non-boolean confirmation cannot release facts.
    partial = {
        **approve_packet(packet),
        "checks": approve_packet(packet)["checks"][:-1],
    }
    assert recaps.evaluate(state, source, draft, partial) == (packet, [])
    truthy = {
        **approve_packet(packet),
        "checks": [dict(c, confirmed=1) for c in packet["claims"]],
    }
    assert recaps.evaluate(state, source, draft, truthy) == (packet, [])

    # Independent automated verification releases all checked facts and caches them.
    review = approve_packet(packet)
    packet2, verified2 = recaps.evaluate(state, source, draft, review)
    assert packet2 == packet
    assert verified2 == packet["claims"]
    assert recaps.evaluate(state, source, draft) == (packet, packet["claims"])

    # A new source version requires fresh independent verification.
    revised = sample_source(body, version="v2")
    packet3, verified3 = recaps.evaluate(state, revised, draft, review)
    assert packet3 is not None and packet3["id"] != packet["id"] and verified3 == []


def test_disagreement_revokes_qualification_until_requalified():
    body = "Narragansett Town Council"
    state = {}
    recaps.qualify(state, body)
    source = sample_source(body)
    draft = {
        "drafter": "claude-sonnet-4-5",
        "items": [
            {"passage": 2, "action": "approval", "amount": "$50,387.50", "vote": "5-0"}
        ],
    }

    packet, verified = recaps.evaluate(state, source, draft)
    assert packet is not None and verified == []

    # First verify one clean run so we can prove requalification discards old approvals.
    clean_review = approve_packet(packet)
    assert recaps.evaluate(state, source, draft, clean_review) == (
        packet,
        packet["claims"],
    )

    # A reviewer rejecting any claim immediately revokes qualification (links only).
    disagreement = {
        "id": packet["id"],
        "reviewer": "gemini-4-neon (automated)",
        "checks": [
            {**packet["claims"][0], "confirmed": True},
            {**packet["claims"][1], "confirmed": False},
            {**packet["claims"][2], "confirmed": True},
        ],
    }
    assert recaps.evaluate(state, source, draft, disagreement) == (None, [])
    assert body not in state

    # Links only persists even on clean input until requalified.
    assert recaps.evaluate(state, source, draft) == (None, [])

    # Requalification issues a new generation and discards old reviews.
    recaps.qualify(state, body)
    new_packet, new_verified = recaps.evaluate(state, source, draft, clean_review)
    assert new_packet is not None and new_packet["id"] != packet["id"]
    assert new_verified == []

    fresh_review = approve_packet(new_packet)
    assert recaps.evaluate(state, source, draft, fresh_review) == (
        new_packet,
        new_packet["claims"],
    )


def test_format_drift_in_unselected_passage_revokes_qualification():
    body = "South Kingstown Town Council"
    state = {}
    recaps.qualify(state, body)
    source = sample_source(body)
    source["passages"].append("Item 9: Council moved forward by voice acclaim.")
    draft = {
        "drafter": "claude-sonnet-4-5",
        "items": [{"passage": 0, "action": "discussion"}],
    }

    assert recaps.evaluate(state, source, draft) == (None, [])
    assert body not in state
    # Even a valid document stays links-only until requalified.
    assert recaps.evaluate(state, sample_source(body), draft) == (None, [])


def test_signature_mismatch_revokes_qualification():
    body = "North Kingstown Town Council"
    state = {}
    recaps.qualify(state, body)
    state[body]["signature"] = "stale-signature"
    draft = {
        "drafter": "claude-sonnet-4-5",
        "items": [{"passage": 0, "action": "discussion"}],
    }
    assert recaps.evaluate(state, sample_source(body), draft) == (None, [])
    assert body not in state


def test_claims_rejects_uncited_values_wrong_actions_and_sensitive_passages():
    body = "North Kingstown Town Council"
    cases = load_controls(body)
    passages = [cases["discussion"], cases["deferral"], cases["approval"]]

    for bad_item in [
        # Wrong action: claiming approval on a deferral passage.
        {"passage": 1, "action": "approval"},
        # Partial amount inside $251,340.85 must not match.
        {"passage": 2, "action": "approval", "amount": "$251,340"},
        {"passage": 2, "action": "approval", "amount": "$51,340.85"},
        # Malformed amount format.
        {"passage": 2, "action": "approval", "amount": "251,340.85"},
        # Uncited vote tally.
        {"passage": 1, "action": "deferral", "vote": "5-0"},
        # Boolean index is not an int citation.
        {"passage": True, "action": "deferral"},
        # Out-of-range citation.
        {"passage": 9, "action": "approval"},
        # Unexpected field.
        {"passage": 0, "action": "discussion", "note": "extra"},
    ]:
        with pytest.raises(ValueError):
            recaps.claims(
                body, passages, {"drafter": "claude-sonnet-4-5", "items": [bad_item]}
            )

    # Repeated citation of the same passage is rejected.
    with pytest.raises(ValueError, match="repeated"):
        recaps.claims(
            body,
            passages,
            {
                "drafter": "claude-sonnet-4-5",
                "items": [
                    {"passage": 0, "action": "discussion"},
                    {"passage": 0, "action": "discussion"},
                ],
            },
        )

    # Sensitive passage cannot produce recap claims.
    sensitive = [
        "10. Executive Session\nVOTED: To approve litigation settlement of $50,000."
    ]
    with pytest.raises(ValueError, match="Unsupported outcome"):
        recaps.claims(
            body,
            sensitive,
            {
                "drafter": "claude-sonnet-4-5",
                "items": [{"passage": 0, "action": "approval"}],
            },
        )


def test_cli_qualify_and_check_roundtrip(tmp_path, monkeypatch, capsys):
    state_file = tmp_path / "recap-gate.json"
    monkeypatch.setattr(recaps, "STATE", state_file)

    body = "Narragansett Town Council"
    source_file = tmp_path / "source.json"
    draft_file = tmp_path / "draft.json"
    review_file = tmp_path / "review.json"
    source_file.write_text(json.dumps(sample_source(body)))
    draft_file.write_text(
        json.dumps(
            {
                "drafter": "claude-sonnet-4-5",
                "items": [
                    {
                        "passage": 2,
                        "action": "approval",
                        "amount": "$50,387.50",
                        "vote": "5-0",
                    }
                ],
            }
        )
    )

    monkeypatch.setattr(sys, "argv", ["recaps", "qualify", body])
    recaps.main()
    assert f"Qualified {body}" in capsys.readouterr().out

    monkeypatch.setattr(
        sys, "argv", ["recaps", "check", str(source_file), str(draft_file)]
    )
    recaps.main()
    pending = json.loads(capsys.readouterr().out)
    assert pending["packet"] is not None and pending["verified"] == []

    review_file.write_text(json.dumps(approve_packet(pending["packet"])))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "recaps",
            "check",
            str(source_file),
            str(draft_file),
            "--review",
            str(review_file),
        ],
    )
    recaps.main()
    checked = json.loads(capsys.readouterr().out)
    assert checked["verified"] == pending["packet"]["claims"]
