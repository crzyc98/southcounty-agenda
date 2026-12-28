import copy
import json
import re
import sys
from datetime import date
from pathlib import Path

import pytest
import yaml
from bs4 import BeautifulSoup
from panel_helpers import evidence

from sca import recaps
from sca.build.council import build as build_council
from sca.minutes import narragansett, north_kingstown, south_kingstown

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
    assert len([c for c in packet["claims"] if c["field"] != "parsed_vote"]) == sum(
        len(item) - 1 for item in items
    )
    assert any(c["field"] == "parsed_vote" for c in packet["claims"])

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


def test_disagreement_withholds_only_that_recap():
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

    # A reviewer rejecting any claim withdraws this recap, not the whole format.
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
    assert body in state
    assert recaps.evaluate(state, source, draft) == (packet, [])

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


def test_vote_extraction_comes_directly_from_minutes():
    nk_cases = load_controls("North Kingstown Town Council")
    assert north_kingstown.extract_vote(nk_cases["deferral"]) == {
        "tally": "Unanimous",
        "mover": "Page",
        "seconder": "Drew",
        "individual": [],
    }
    assert north_kingstown.extract_vote(nk_cases["approval"]) is None
    recusal = (
        "9. License Transfer\n"
        "Motion by Councilor Drew, seconded by Councilor McCoy and was\n"
        "VOTED: To approve the transfer.\n"
        "President Mancini recused himself from the vote."
    )
    assert north_kingstown.extract_vote(recusal) == {
        "tally": None,
        "mover": "Drew",
        "seconder": "McCoy",
        "individual": ["President Mancini: recused himself from the vote"],
    }

    narr_cases = load_controls("Narragansett Town Council")
    assert narragansett.extract_vote(narr_cases["approval"]) == {
        "tally": "5-0",
        "mover": "J. Durkin",
        "seconder": "R. Torrealday",
        "individual": [],
    }

    sk_cases = load_controls("South Kingstown Town Council")
    assert south_kingstown.extract_vote(sk_cases["approval"]) == {
        "tally": "Unanimous",
        "mover": None,
        "seconder": None,
        "individual": [],
    }
    split_vote = (
        "VOTED: to refer a proposed ordinance amendment to the Planning Board.\n"
        "Council Member Wegimont votes no."
    )
    assert south_kingstown.extract_vote(split_vote) == {
        "tally": None,
        "mover": None,
        "seconder": None,
        "individual": ["Council Member Wegimont: votes no"],
    }


def test_proposed_and_approved_amounts_are_distinguished_and_enforced():
    body = "North Kingstown Town Council"
    state = {}
    recaps.qualify(state, body)
    nk_cases = load_controls(body)
    # Deferral passage carrying a proposed cost figure.
    deferred_cost = (
        "23. Approval of Testing\n"
        "Motion by Councilor Page, seconded by Councilor Drew and unanimously\n"
        "VOTED: To continue the proposed $20,137.79 award to the Dec. 14, 2026 meeting."
    )
    source = {
        "body": body,
        "date": "2026-11-23",
        "meeting_id": "1096248",
        "url": "https://opengov.sos.ri.gov/Common/DownloadMeetingFiles?FilePath=nk.pdf",
        "passages": [nk_cases["discussion"], deferred_cost, nk_cases["approval"]],
    }

    # Claiming approved_amount on a deferral is rejected.
    with pytest.raises(ValueError, match="Approved amount requires an approval action"):
        recaps.claims(
            body,
            source["passages"],
            {
                "drafter": "claude-sonnet-4-5",
                "items": [
                    {
                        "passage": 1,
                        "action": "deferral",
                        "approved_amount": "$20,137.79",
                    }
                ],
            },
        )

    draft = {
        "drafter": "claude-sonnet-4-5",
        "items": [
            {
                "passage": 1,
                "action": "deferral",
                "proposed_amount": "$20,137.79",
                "vote": "unanimously",
                "summary": "The testing award was continued to Dec. 14, 2026.",
            },
            {
                "passage": 2,
                "action": "approval",
                "approved_amount": "$251,340.85",
                "summary": "Phase 1 of the Wilson Park grant project was awarded.",
            },
        ],
    }
    packet, verified = recaps.evaluate(state, source, draft)
    assert packet is not None and verified == []
    review = approve_packet(packet)
    doc = {
        "town": "North Kingstown",
        "body": body,
        "date": "2026-11-23",
        "time": "19:00",
        "url": "https://www.northkingstownri.gov/AgendaCenter/ViewFile/Agenda/_11232026-1",
        "state": {"source": "https://opengov.sos.ri.gov/x?MeetingID=1096248"},
    }
    record = {
        "check": {
            "ok": True,
            "body": body,
            "date": "2026-11-23",
            "meeting_id": "1096248",
        },
        "source": source,
        "draft": draft,
        "review": review,
    }
    recap = recaps.public_recap(doc, record, state, meeting_id="1096248")
    assert recap["status"] == "verified"
    assert recap["items"][0]["proposed_amount"] == "$20,137.79"
    assert recap["items"][0]["approved_amount"] is None
    assert recap["items"][0]["vote"] == "Unanimous · Motion: Page / Second: Drew"
    assert recap["items"][1]["approved_amount"] == "$251,340.85"
    assert recap["items"][1]["proposed_amount"] is None
    assert recap["items"][1]["vote"] is None


def test_verified_captions_support_discussion_only():
    body = "Narragansett Town Council"
    good = {
        "captions": {
            "verified": True,
            "url": "https://www.youtube.com/watch?v=JgXwQExgY5E",
            "notes": [
                {
                    "line": "Members discussed drainage repairs near the playground.",
                    "evidence": "drainage repairs near the playground",
                }
            ],
        }
    }
    parsed = recaps.verified_captions(good, body)
    assert parsed == {
        "url": "https://www.youtube.com/watch?v=JgXwQExgY5E",
        "notes": ["Members discussed drainage repairs near the playground."],
    }

    for bad_captions in [
        # Unverified captions are never shown.
        {**good["captions"], "verified": False},
        # Outcome language in captions is rejected.
        {
            **good["captions"],
            "notes": [
                {
                    "line": "The council approved the playground contract.",
                    "evidence": "approved the playground contract",
                }
            ],
        },
        # Vote tallies in captions are rejected.
        {
            **good["captions"],
            "notes": [
                {
                    "line": "Members spoke before the 5-0 tally.",
                    "evidence": "5-0 tally",
                }
            ],
        },
        # Sensitive text in captions is rejected.
        {
            **good["captions"],
            "notes": [
                {
                    "line": "Members discussed pending litigation.",
                    "evidence": "pending litigation",
                }
            ],
        },
    ]:
        assert recaps.verified_captions({"captions": bad_captions}, body) is None


def _council_fixture(tmp_path, recap_record=None, *, qualify_body=True, enabled=True):
    settings = copy.deepcopy(yaml.safe_load(Path("config/pilot.yaml").read_text()))
    settings["content"]["recap"] = enabled
    body = "Narragansett Town Council"
    agenda_url = (
        "https://opengov.sos.ri.gov/Common/DownloadMeetingFiles?FilePath=narr.pdf"
    )
    items = ["1. CALL TO ORDER", "I.1 Seasonal Trash Receptacle Rubbish Removal"]
    preview = {
        "source_version": "abcdef0123456789",
        "overview": [
            "Councilors may extend the seasonal trash removal contract for one year."
        ],
        "evidence": ["Seasonal Trash Receptacle Rubbish Removal"],
        "items": [
            {"line": items[0], "evidence": items[0], "kind": "title_only"},
            {
                "line": "A one-year contract extension for seasonal trash removal is listed.",
                "evidence": "Seasonal Trash Receptacle Rubbish Removal",
                "kind": "summary",
            },
        ],
        "terms": {"contract extension": "An added year under an existing agreement."},
        "tags": ["roads"],
        "generated_on": "2026-11-01",
        "label": "AI-generated preview. May contain errors.",
    }
    doc = {
        "town": "Narragansett",
        "body": body,
        "date": "2026-11-02",
        "time": "19:00",
        "url": agenda_url,
        "sha256": "abcdef0123456789",
        "versions": [{"sha256": "abcdef0123456789", "seen": "2026-11-01T10:00:00"}],
        "state": {
            "source": "https://opengov.sos.ri.gov/OpenMeetingsPublic/OpenMeetingDashboard?subtopmenuId=201&EntityID=2104&MeetingID=1095326",
            "time": "19:00",
        },
        "status": "reviewed",
        "preview": preview,
    }
    root = tmp_path / "pilot"
    (root / "text").mkdir(parents=True)
    evidence(root, doc)
    (root / "state.json").write_text(json.dumps({"documents": {agenda_url: doc}}))
    (root / "text/abcdef0123456789.json").write_text(json.dumps({"items": items}))
    gate_state = {}
    if qualify_body:
        recaps.qualify(gate_state, body)
    (root / "recap-gate.json").write_text(json.dumps(gate_state))
    if recap_record is not None:
        (root / "recaps.json").write_text(json.dumps({"1095326": recap_record}))
    out = tmp_path / "out"
    build_council(root, out, date(2026, 11, 20), settings, digest=True)
    page = BeautifulSoup(
        (out / "narragansett/2026-11-02-1900/index.html").read_text(), "html.parser"
    )
    return page, gate_state


def _preview_snapshot(page):
    return (
        page.select_one(".ai .label").text,
        [li.text for li in page.select(".ai li")],
        [el.text for el in page.select(".item-summary")],
        [
            (dt.text, dd.text)
            for dt, dd in zip(
                page.select("dl.terms dt"), page.select("dl.terms dd"), strict=True
            )
        ],
    )


def test_council_page_renders_pending_mismatched_and_approved_without_rewriting_preview(
    tmp_path,
):
    body = "Narragansett Town Council"
    baseline_page, _ = _council_fixture(tmp_path / "base", recap_record=None)
    baseline_preview = _preview_snapshot(baseline_page)
    assert baseline_page.select_one("#recap") is None

    # 1. Pending case with verified board + session shows "Minutes not yet posted"
    #    plus discussion-only verified captions, without altering the preview.
    pending_record = {
        "status": "pending",
        "check": {
            "ok": True,
            "body": body,
            "date": "2026-11-02",
            "meeting_id": "1095326",
        },
        "captions": {
            "verified": True,
            "url": "https://www.youtube.com/watch?v=JgXwQExgY5E",
            "notes": [
                {
                    "line": "Councilors discussed year-two barrel pickup pricing.",
                    "evidence": "year-two barrel pickup pricing",
                }
            ],
        },
    }
    pending_page, _ = _council_fixture(tmp_path / "pending", pending_record)
    assert _preview_snapshot(pending_page) == baseline_preview
    recap_el = pending_page.select_one("#recap")
    assert "Minutes not yet posted" in recap_el.text
    assert "Minutes index" in recap_el.text
    assert "Discussion notes from verified captions" in recap_el.text
    assert "year-two barrel pickup pricing" in recap_el.text

    # 2. Mismatched board/session never claims "Minutes not yet posted"; links to index only.
    for bad_check in [
        {
            "ok": True,
            "body": "Narragansett Planning Board",
            "date": "2026-11-02",
            "meeting_id": "1095326",
        },
        {"ok": True, "body": body, "date": "2026-11-02", "meeting_id": "9999999"},
        {"ok": False, "body": body, "date": "2026-11-02", "meeting_id": "1095326"},
    ]:
        mismatch_page, _ = _council_fixture(
            tmp_path
            / f"mismatch-{bad_check['ok']}-{bad_check['meeting_id']}-{bad_check['body'][:4]}",
            {**pending_record, "check": bad_check},
        )
        assert _preview_snapshot(mismatch_page) == baseline_preview
        mismatch_el = mismatch_page.select_one("#recap")
        assert "Minutes not yet posted" not in mismatch_el.text
        assert "Check the minutes index" in mismatch_el.text
        assert mismatch_el.select_one(".captions") is None

    # 3. Approved verified recap appears beneath the original preview with cited minutes,
    #    approved spending, and parser-extracted vote, without rewriting the preview.
    source = {
        **sample_source(body),
        "date": "2026-11-02",
        "meeting_id": "1095326",
        "url": "https://opengov.sos.ri.gov/Common/DownloadMeetingFiles?FilePath=narr-min.pdf",
    }
    draft = {
        "drafter": "claude-sonnet-4-5",
        "items": [
            {
                "passage": 1,
                "action": "deferral",
                "vote": "5-0",
                "summary": "The public hearing was continued to Nov. 16, 2026.",
            },
            {
                "passage": 2,
                "action": "approval",
                "approved_amount": "$50,387.50",
                "vote": "5-0",
                "summary": "The seasonal trash removal contract was extended for one year.",
            },
        ],
    }
    # Build packet against the qualified gate state to create the independent review.
    gate_copy = {}
    recaps.qualify(gate_copy, body)
    # Wait: generation is unique per qualify(); pass review after reading actual gate_state.
    approved_dir = tmp_path / "approved"
    # Pre-seed gate_state once so review binds to the exact generation on disk.
    packet, _ = recaps.evaluate(gate_copy, source, draft)
    review = approve_packet(packet)
    approved_record = {
        "status": "posted",
        "check": {
            "ok": True,
            "body": body,
            "date": "2026-11-02",
            "meeting_id": "1095326",
        },
        "source": source,
        "draft": draft,
        "review": review,
    }
    # Write the matching gate_state directly via _council_fixture, then rebuild with matching generation.
    _, _ = _council_fixture(approved_dir, approved_record, qualify_body=False)
    (approved_dir / "pilot/recap-gate.json").write_text(json.dumps(gate_copy))
    settings = copy.deepcopy(yaml.safe_load(Path("config/pilot.yaml").read_text()))
    settings["content"]["recap"] = True
    build_council(
        approved_dir / "pilot",
        approved_dir / "out",
        date(2026, 11, 20),
        settings,
        digest=True,
    )
    approved_page = BeautifulSoup(
        (approved_dir / "out/narragansett/2026-11-02-1900/index.html").read_text(),
        "html.parser",
    )
    assert _preview_snapshot(approved_page) == baseline_preview
    # Recap sits below the preview section in document order.
    sections = [
        s.find("h2").text
        for s in approved_page.select("main > section")
        if s.find("h2")
    ]
    assert sections.index("What happened") > sections.index("Item by item")
    recap_el = approved_page.select_one("#recap")
    assert "Approved spending: $50,387.50" in recap_el.text
    assert "Vote: 5-0 · Motion: J. Durkin / Second: R. Torrealday" in recap_el.text
    assert recap_el.select_one("a.btn.main")["href"] == source["url"]
    assert not recap_el.select("a.notice-link")
    # The council lists lead a held meeting with its recap, never "No preview yet".
    for listing in ("out/index.html", "out/narragansett/index.html"):
        text = BeautifulSoup((approved_dir / listing).read_text(), "html.parser").text
        assert "What happened · AI recap" in text
        assert "No preview yet" not in text
    assert not re.search(r"\bofficial\b", approved_page.text, re.IGNORECASE)

    # 4. Unqualified format or recap kill switch reverts cleanly without rewriting preview.
    unqual_page, _ = _council_fixture(
        tmp_path / "unqual", approved_record, qualify_body=False
    )
    assert _preview_snapshot(unqual_page) == baseline_preview
    assert "Check the minutes index" in unqual_page.select_one("#recap").text
    assert "Approved spending" not in unqual_page.text

    disabled_page, _ = _council_fixture(
        tmp_path / "disabled", approved_record, enabled=False
    )
    assert _preview_snapshot(disabled_page) == baseline_preview
    assert disabled_page.select_one("#recap") is None


def test_rendered_vote_and_summary_must_both_be_reviewed():
    body = "Narragansett Town Council"
    state = {}
    recaps.qualify(state, body)
    source = sample_source(body)
    item = {
        "passage": 2,
        "action": "approval",
        "summary": "The contract was extended.",
    }
    draft = {"drafter": "writer", "items": [item]}
    packet, _ = recaps.evaluate(state, source, draft)
    fields = {claim["field"]: claim["value"] for claim in packet["claims"]}
    assert fields["summary"] == item["summary"]
    assert fields["parsed_vote"] == "5-0 · Motion: J. Durkin / Second: R. Torrealday"
    for field in ("summary", "parsed_vote"):
        review = approve_packet(packet)
        review["checks"] = [c for c in review["checks"] if c["field"] != field]
        assert recaps.evaluate(state, source, draft, review)[1] == []
    for prose in ("The council voted 7–0.", "It cost $123.", "The vote was unanimous."):
        item["summary"] = prose
        assert recaps.evaluate(state, source, draft) == (None, [])


def test_south_kingstown_contract_number_is_not_a_vote():
    text = "VOTED: to approve contract 2026-42."
    assert south_kingstown.extract_vote(text) is None
    assert south_kingstown.extract_vote(text + " Vote: 4-1")["tally"] == "4-1"


@pytest.mark.parametrize(
    "subject",
    [None, "a project and deferred the decision", "a 4 to 1 vote", "spending $45,000"],
)
def test_caption_cannot_supply_decisions_or_money(subject):
    record = {
        "captions": {
            "verified": True,
            "url": "https://www.youtube.com/watch?v=JgXwQExgY5E",
            "notes": [{"line": f"Members discussed {subject}.", "evidence": subject}],
        }
    }
    assert recaps.verified_captions(record, "North Kingstown Town Council") is None


def test_recap_groups_state_a_shared_consent_vote_once():
    def item(action, vote):
        return {"action": action, "vote": vote}

    consent = f"{recaps.CONSENT_VOTE} · Unanimous · Motion: Page / Second: Drew"
    items = [
        item("approval", "Unanimous"),
        item("approval", consent),
        item("discussion", None),
        item("deferral", consent),
        item("no_objection", consent),
    ]
    groups = recaps.grouped(items)
    assert [(g["title"], len(g["items"])) for g in groups] == [
        ("Decided", 1),
        ("Passed together on the consent agenda", 2),
        ("Postponed or not final yet", 1),
        ("Discussed, no vote", 1),
    ]
    assert [g["key"] for g in groups] == ["decided", "consent", "later", "talk"]
    assert groups[1]["note"] == "Unanimous · Motion: Page / Second: Drew"
    assert all(i["vote"] is None for i in groups[1]["items"])
    # A deferral keeps its own vote line and the saved items are untouched.
    assert groups[2]["items"][0]["vote"] == consent
    assert items[1]["vote"] == consent

    items[4]["vote"] = f"{recaps.CONSENT_VOTE} · 4-1"
    mixed = recaps.grouped(items)[1]
    assert mixed["note"] is None
    assert [i["vote"] for i in mixed["items"]] == [consent, items[4]["vote"]]


def test_a_recap_from_draft_minutes_is_labelled_and_kept_out_of_the_email():
    body = "Narragansett Town Council"
    state = {}
    recaps.qualify(state, body)
    source = {**sample_source(body), "draft": True}
    assert recaps.LABEL != recaps.DRAFT_LABEL and "draft" in recaps.DRAFT_LABEL
    item = {"passage": 2, "action": "approval", "summary": "The contract was extended."}
    packet, _ = recaps.evaluate(state, source, {"drafter": "writer", "items": [item]})
    assert packet["source"]["draft"] is True


def test_saved_recap_gate_signatures_match_current_parsers():
    gate = json.loads(recaps.STATE.read_text())
    for body, entry in gate.items():
        assert body in recaps.FORMATS | recaps.HISTORY_FORMATS
        assert entry["signature"] == recaps.signature(body), (
            f"{body} recap gate is stale after a parser change; requalify before merging"
        )
