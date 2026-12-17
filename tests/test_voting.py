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
                    {"passage": 1, "summary": "Coastal lease approval"},
                    {"passage": 2, "summary": "Dock permit approval"},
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
                    "draft": {"items": [{"passage": 1, "summary": "Budget transfer"}]},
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
