"""Member voting histories from verified roll-call minutes and dated rosters (#42)."""

import copy
import json
import re
from datetime import date
from pathlib import Path

import yaml
from bs4 import BeautifulSoup

from sca import voting
from sca.build import council


def _settings(*, enabled=True):
    settings = copy.deepcopy(yaml.safe_load(Path("config/pilot.yaml").read_text()))
    settings["content"]["voting"] = enabled
    return settings


ROSTER = [
    {
        "town": "Narragansett",
        "body": "Narragansett Town Council",
        "start": "2024-11-18",
        "end": "2026-11-29",
        "members": [
            "Jesse Pugh",
            "Thomas Q. Callahan",
            "Mark A. Brady",
            "Rupert Friday",
            "Lilly Weisz-Nesshoever",
        ],
    }
]


def test_voting_switch_is_off_by_default():
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    assert settings["content"]["voting"] is False


def test_ambiguous_names_and_absent_or_incomplete_votes_stay_explicit():
    ambiguous_roster = [
        "John Smith",
        "Jane Smith",
        "Mark A. Brady",
        "Rupert Friday",
        "Jesse Pugh",
    ]
    assert voting.match_member("Smith", ambiguous_roster) == (None, "ambiguous")
    assert voting.match_member("J. Smith", ambiguous_roster) == (None, "ambiguous")
    assert voting.match_member("Jane Smith", ambiguous_roster) == (
        "Jane Smith",
        "matched",
    )
    assert voting.match_member("Councilor M. Brady", ambiguous_roster) == (
        "Mark A. Brady",
        "matched",
    )
    assert voting.match_member("Unknown Person", ambiguous_roster) == (
        None,
        "unmatched",
    )

    # Ambiguous dissenter leaves every unresolved member explicitly unknown.
    resolved, amb, unm = voting._resolve_roll_call(
        {"tally": "4-1", "individual": ["J. Smith: Nay"]}, ambiguous_roster
    )
    assert amb == ["J. Smith"] and unm == []
    assert all(v == "unknown" for v in resolved.values())

    # Absent member named on a 4-0 vote resolves the 4 ayes and 1 absent cleanly.
    resolved_absent, amb, unm = voting._resolve_roll_call(
        {"tally": "4-0", "individual": ["J. Pugh: Absent"]}, ambiguous_roster
    )
    assert not amb and not unm
    assert resolved_absent["Jesse Pugh"] == "absent"
    assert sum(v == "aye" for v in resolved_absent.values()) == 4

    # 4-0 vote WITHOUT naming the absent member leaves all 5 explicitly unknown!
    resolved_missing, _, _ = voting._resolve_roll_call(
        {"tally": "4-0", "individual": []}, ambiguous_roster
    )
    assert all(v == "unknown" for v in resolved_missing.values())


def test_extracts_from_final_minutes_skips_drafts_and_requires_dated_roster():
    settings = _settings()
    # Narragansett parser extracts roll-call tallies and individual dissent/absent lines.
    split_passage = (
        "B.1 Coastal lease.\n"
        "APPROVED (Motion – Brady/Second – Friday; Vote: 4-1, Councilor Callahan voted no)"
    )
    incomplete_passage = (
        "B.2 Dock permit.\nAPPROVED (Motion – Brady/Second – Friday; Vote: 4-0)"
    )
    records = {
        "1": {
            "status": "posted",
            "source": {
                "body": "Narragansett Town Council",
                "date": "2026-11-02",
                "url": "https://example.org/narr/nov2-minutes.pdf",
                "passages": [split_passage, incomplete_passage],
            },
            "draft": {
                "items": [
                    {"passage": 0, "summary": "Coastal lease approval"},
                    {"passage": 1, "summary": "Dock permit approval"},
                ]
            },
        },
        # Draft minutes must be excluded until final minutes are filed.
        "2": {
            "status": "posted",
            "source": {
                "body": "Narragansett Town Council",
                "date": "2026-11-16",
                "draft": True,
                "url": "https://example.org/narr/nov16-draft.pdf",
                "passages": [split_passage],
            },
        },
        # Date outside any dated roster -> skipped and counted in gaps.
        "3": {
            "status": "posted",
            "source": {
                "body": "Narragansett Town Council",
                "date": "2026-12-07",
                "url": "https://example.org/narr/dec7-minutes.pdf",
                "passages": [split_passage],
            },
        },
    }

    result = voting.collect(
        records,
        ROSTER,
        settings,
        gate_state={"Narragansett Town Council": {"qualified": True}},
    )
    assert result["gaps"]["draft_minutes_skipped"] == 1
    assert result["gaps"]["missing_roster"] == 1
    assert result["gaps"]["unknown_votes"] == 5  # 5 unknowns on the unnamed 4-0 vote

    (narr,) = result["bodies"]
    by_name = {m["name"]: m for m in narr["members"]}
    assert by_name["Thomas Q. Callahan"]["nay"] == 1
    assert by_name["Thomas Q. Callahan"]["unknown"] == 1
    assert by_name["Jesse Pugh"]["aye"] == 1
    assert by_name["Jesse Pugh"]["unknown"] == 1
    callahan_votes = {v["passage"]: v for v in by_name["Thomas Q. Callahan"]["votes"]}
    assert callahan_votes[1]["summary"] == "Coastal lease approval"
    assert callahan_votes[2]["summary"] == "Dock permit approval"


def test_council_build_renders_voting_page_only_when_enabled(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"documents": {}}))
    (tmp_path / "rosters.json").write_text(json.dumps(ROSTER))
    (tmp_path / "recap-gate.json").write_text(
        json.dumps({"Narragansett Town Council": {"qualified": True}})
    )
    (tmp_path / "recaps.json").write_text(
        json.dumps(
            {
                "1": {
                    "status": "posted",
                    "source": {
                        "body": "Narragansett Town Council",
                        "date": "2026-11-02",
                        "url": "https://example.org/narr/nov2-minutes.pdf",
                        "passages": [
                            (
                                "B.1 Budget transfer.\n"
                                "APPROVED (Motion – Brady/Second – Friday; "
                                "Vote: 4-1, Councilor Callahan voted no)"
                            )
                        ],
                    },
                    "draft": {"items": [{"passage": 0, "summary": "Budget transfer"}]},
                }
            }
        )
    )

    off_out = tmp_path / "off"
    council.build(tmp_path, off_out, date(2026, 12, 16), _settings(enabled=False))
    assert not (off_out / "voting").exists()

    on_out = tmp_path / "on"
    council.build(tmp_path, on_out, date(2026, 12, 16), _settings(enabled=True))
    raw = (on_out / "voting/index.html").read_text()
    page = BeautifulSoup(raw, "html.parser")
    assert "Thomas Q. Callahan" in page.text
    assert "Aye: 0 · Nay: 1" in page.text
    assert page.select_one('a[href="https://example.org/narr/nov2-minutes.pdf"]')
    assert not re.search(
        r"github|crzyc|pages\.dev|author|generator", raw, re.IGNORECASE
    )
    assert not re.search(r"\bofficial\b", page.text, re.IGNORECASE)
    assert "Unofficial" in page.footer.text


def test_real_parser_phrasings_across_all_three_priority_councils():
    settings = _settings()
    rosters = [
        *ROSTER,
        {
            "town": "North Kingstown",
            "body": "North Kingstown Town Council",
            "start": "2024-11-01",
            "end": "2026-12-06",
            "members": [
                "Gregory A. Mancini",
                "Linnea M. Drew",
                "Kimberly Ann Page",
                "Katherine Anderson McCoy",
                "Lawrence Hill Ross",
            ],
        },
        {
            "town": "South Kingstown",
            "body": "South Kingstown Town Council",
            "start": "2026-11-30",
            "end": None,
            "members": [
                "Rory H. McEntee",
                "Michael K. Marran",
                "Deborah D. Bergner",
                "Patricia A. Alley",
                "Jay G. Wegimont",
            ],
        },
    ]
    records = {
        "narr": {
            "status": "posted",
            "source": {
                "body": "Narragansett Town Council",
                "date": "2026-11-02",
                "url": "https://example.org/narr.pdf",
                "passages": [
                    (
                        "B.2 License.\nAPPROVED (Motion – J. Pugh/Second – R. Friday; "
                        "Vote: 3-2, M. Brady and T. Callahan opposed)"
                    )
                ],
            },
            "draft": {"items": [{"passage": 0, "summary": "License terms"}]},
        },
        "nk": {
            "status": "posted",
            "source": {
                "body": "North Kingstown Town Council",
                "date": "2026-11-09",
                "url": "https://example.org/nk.pdf",
                "passages": [
                    (
                        "16. Grant award.\nMotion by Councilor Drew, seconded by Councilor Hill Ross "
                        "and was VOTED: To award the grant.\nCouncilor Page recused herself from the vote."
                    ),
                    (
                        "18. Contract.\nMotion by Councilor Drew, seconded by Councilor McCoy "
                        "and was VOTED: To approve the contract.\nPresident Mancini recused himself from the vote."
                    ),
                    (
                        "19. Routine item.\nMotion by Councilor Page, seconded by Councilor Drew "
                        "and unanimously VOTED: To approve the item."
                    ),
                ],
            },
            "draft": {
                "items": [
                    {"passage": 0, "summary": "Grant award"},
                    {"passage": 1, "summary": "Contract"},
                    {"passage": 2, "summary": "Routine item"},
                ]
            },
        },
        "sk": {
            "status": "posted",
            "source": {
                "body": "South Kingstown Town Council",
                "date": "2026-11-30",
                "url": "https://example.org/sk.pdf",
                "passages": [
                    (
                        "A. Nomination and Election of President\n"
                        "VOTED: to elect Rory H. McEntee as President of the Town Council.\n"
                        "Council Member Bergner votes against."
                    ),
                    (
                        "B. Ordinance.\nVOTED: to adopt the ordinance.\n"
                        "Council Member Wegimont votes no."
                    ),
                ],
            },
            "draft": {
                "items": [
                    {"passage": 0, "summary": "Council president election"},
                    {"passage": 1, "summary": "Ordinance adoption"},
                ]
            },
        },
    }
    gate_state = {
        body: {"qualified": True}
        for body in (
            "Narragansett Town Council",
            "North Kingstown Town Council",
            "South Kingstown Town Council",
        )
    }
    result = voting.collect(records, rosters, settings, gate_state=gate_state)
    assert result["gaps"]["ambiguous_names"] == []
    assert result["gaps"]["unmatched_names"] == []
    by_body = {
        b["body"]: {m["name"]: m for m in b["members"]} for b in result["bodies"]
    }

    # Narragansett 3-2 multi-name dissent resolves all 5 members cleanly.
    narr = by_body["Narragansett Town Council"]
    assert narr["Mark A. Brady"]["nay"] == 1
    assert narr["Thomas Q. Callahan"]["nay"] == 1
    assert narr["Jesse Pugh"]["aye"] == 1
    assert narr["Rupert Friday"]["aye"] == 1
    assert narr["Lilly Weisz-Nesshoever"]["aye"] == 1
    assert narr["Mark A. Brady"]["votes"][0]["summary"] == "License terms"

    # North Kingstown recusals map to abstain; bare "Unanimous" without count stays unknown.
    nk = by_body["North Kingstown Town Council"]
    assert nk["Kimberly Ann Page"]["abstain"] == 1
    assert nk["Kimberly Ann Page"]["unknown"] == 2
    assert nk["Gregory A. Mancini"]["abstain"] == 1
    assert nk["Gregory A. Mancini"]["unknown"] == 2
    assert nk["Linnea M. Drew"]["unknown"] == 3

    # South Kingstown "Council Member X votes against / votes no" matches cleanly.
    sk = by_body["South Kingstown Town Council"]
    assert sk["Deborah D. Bergner"]["nay"] == 1
    assert sk["Deborah D. Bergner"]["unknown"] == 1
    assert (
        sk["Deborah D. Bergner"]["votes"][1]["summary"] == "Council president election"
    )
    assert sk["Jay G. Wegimont"]["nay"] == 1
    assert sk["Jay G. Wegimont"]["unknown"] == 1
    assert sk["Rory H. McEntee"]["unknown"] == 2
