"""Budget tracking by dated public version (#41)."""

import copy
import json
import re
from datetime import date
from pathlib import Path

import yaml
from bs4 import BeautifulSoup

from sca import budgets
from sca.build import council


def _settings(*, enabled=True):
    settings = copy.deepcopy(yaml.safe_load(Path("config/pilot.yaml").read_text()))
    settings["content"]["budgets"] = enabled
    return settings


def test_budgets_switch_follows_the_owner_decision():
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    assert settings["content"]["budgets"] is True


def test_distinguishes_proposals_from_adopted_and_exposes_missing_versions():
    settings = _settings()
    records = [
        # North Kingstown FY2027: proposal + adopted, but revision 2 skipped!
        {
            "town": "North Kingstown",
            "fiscal_year": "FY2027",
            "version_id": "nk-fy27-v1",
            "revision": 1,
            "stage": "proposed",
            "label": "Town Manager Proposed Budget",
            "dated": "2026-03-02",
            "source_url": "https://www.northkingstownri.gov/fy27-proposed.pdf",
            "total_usd": 115200000,
        },
        {
            "town": "North Kingstown",
            "fiscal_year": "FY2027",
            "version_id": "nk-fy27-v3",
            "revision": 3,
            "stage": "adopted",
            "label": "Town Council Adopted Budget",
            "dated": "2026-05-06",
            "source_url": "https://www.northkingstownri.gov/fy27-adopted.pdf",
            "total_usd": 114850000,
        },
        # Narragansett FY2027: proposal only (no adopted version yet!).
        {
            "town": "Narragansett",
            "fiscal_year": "FY2027",
            "version_id": "narr-fy27-v1",
            "stage": "proposed",
            "dated": "2026-03-16",
            "source_url": "https://www.narragansettri.gov/fy27-proposed.pdf",
            "total_usd": 78500000,
        },
        # South Kingstown FY2027: adopted only (missing proposal!).
        {
            "town": "South Kingstown",
            "fiscal_year": "FY2027",
            "version_id": "sk-fy27-adopted",
            "stage": "adopted",
            "dated": "2026-05-12",
            "source_url": "https://www.southkingstownri.gov/fy27-adopted.pdf",
            "total_usd": 99100000,
        },
        # Invalid records: undated, unlinked, unknown stage -> rejected.
        {
            "town": "Westerly",
            "fiscal_year": "FY2027",
            "version_id": "missing-date",
            "stage": "proposed",
            "source_url": "https://www.westerlyri.gov/fy27.pdf",
        },
        {
            "town": "Westerly",
            "fiscal_year": "FY2027",
            "version_id": "missing-link",
            "stage": "proposed",
            "dated": "2026-04-01",
        },
        {
            "town": "Westerly",
            "fiscal_year": "FY2027",
            "version_id": "bad-stage",
            "stage": "rumored",
            "dated": "2026-04-01",
            "source_url": "https://www.westerlyri.gov/fy27.pdf",
        },
    ]

    result = budgets.collect(records, settings)
    assert result["gaps"]["rejected"] == 3
    assert "Westerly" in result["gaps"]["uncovered_enabled_towns"]

    by_town = {c["town"]: c for c in result["cycles"]}
    nk = by_town["North Kingstown"]
    assert nk["proposed_total_usd"] == 115200000.0
    assert nk["adopted_total_usd"] == 114850000.0
    assert nk["delta_usd"] == -350000.0
    assert nk["missing_versions"] == ["Missing revision(s): 2"]

    narr = by_town["Narragansett"]
    assert narr["proposed_total_usd"] == 78500000.0
    assert narr["adopted_total_usd"] is None  # proposal is NEVER treated as adopted
    assert "Adopted budget not recorded yet" in narr["missing_versions"]

    sk = by_town["South Kingstown"]
    assert sk["adopted_total_usd"] == 99100000.0
    assert "No proposed budget version recorded" in sk["missing_versions"]


def test_council_build_renders_budgets_only_when_enabled(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"documents": {}}))
    (tmp_path / "budgets.json").write_text(
        json.dumps(
            [
                {
                    "town": "North Kingstown",
                    "fiscal_year": "FY2027",
                    "version_id": "nk-fy27-v1",
                    "stage": "proposed",
                    "label": "Manager Proposed",
                    "dated": "2026-03-02",
                    "source_url": "https://www.northkingstownri.gov/fy27-proposed.pdf",
                    "total_usd": 115200000,
                }
            ]
        )
    )

    off_out = tmp_path / "off"
    council.build(tmp_path, off_out, date(2026, 12, 16), _settings(enabled=False))
    assert not (off_out / "budgets").exists()

    on_out = tmp_path / "on"
    council.build(tmp_path, on_out, date(2026, 12, 16), _settings(enabled=True))
    raw = (on_out / "budgets/index.html").read_text()
    page = BeautifulSoup(raw, "html.parser")
    version = page.select_one(".items li").text
    assert "Proposed: $115,200,000" in version and "March 2, 2026" in version
    assert "Adopted budget not recorded yet" in page.text
    assert page.select_one(
        'a[href="https://www.northkingstownri.gov/fy27-proposed.pdf"]'
    )
    assert not re.search(
        r"github|crzyc|pages\.dev|author|generator", raw, re.IGNORECASE
    )
    assert not re.search(r"\bofficial\b", page.text, re.IGNORECASE)
    assert "Unofficial" in page.footer.text
