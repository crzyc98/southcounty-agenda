"""Seasonal beach passes and parking pilot (#43)."""

import copy
import json
import re
from datetime import date
from pathlib import Path

import yaml
from bs4 import BeautifulSoup

from sca import beaches
from sca.build import council


def _settings(*, enabled=True):
    settings = copy.deepcopy(yaml.safe_load(Path("config/pilot.yaml").read_text()))
    settings["content"]["beach_passes"] = enabled
    return settings


def test_beach_passes_switch_is_off_by_default():
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    assert settings["content"]["beach_passes"] is False


def test_rejects_missing_end_dates_and_retires_ended_seasons():
    settings = _settings()
    records = [
        # Active 2027 season pass.
        {
            "town": "Narragansett",
            "facility": "Narragansett Town Beach",
            "name": "Resident Season Pass",
            "eligibility": "Town residents and property taxpayers",
            "fee_usd": 45,
            "start_date": "2027-05-24",
            "end_date": "2027-09-06",
            "purchase_url": "https://www.narragansettri.gov/beach-passes",
            "source_url": "https://www.narragansettri.gov/beach-fees",
        },
        # Ended 2026 season pass -> retired automatically on 2027-06-15.
        {
            "town": "Narragansett",
            "facility": "Narragansett Town Beach",
            "name": "2026 Non-Resident Parking Pass",
            "eligibility": "Non-residents",
            "fee_usd": 150,
            "start_date": "2026-05-25",
            "end_date": "2026-09-07",
            "purchase_url": "https://www.narragansettri.gov/beach-passes-2026",
        },
        # Missing end_date -> strictly rejected!
        {
            "town": "Narragansett",
            "facility": "Narragansett Town Beach",
            "name": "Undated Pass",
            "eligibility": "Residents",
            "fee_usd": 30,
            "start_date": "2027-05-24",
            "purchase_url": "https://www.narragansettri.gov/beach-passes",
        },
        # End date before start date -> rejected invalid!
        {
            "town": "Narragansett",
            "facility": "Narragansett Town Beach",
            "name": "Inverted Dates Pass",
            "eligibility": "Residents",
            "fee_usd": 30,
            "start_date": "2027-09-06",
            "end_date": "2027-05-24",
            "purchase_url": "https://www.narragansettri.gov/beach-passes",
        },
        # Another town ignored when pilot_town is Narragansett.
        {
            "town": "South Kingstown",
            "facility": "South Kingstown Town Beach",
            "name": "Resident Pass",
            "eligibility": "Residents",
            "fee_usd": 40,
            "start_date": "2027-05-24",
            "end_date": "2027-09-06",
            "purchase_url": "https://www.southkingstownri.gov/beach",
        },
    ]

    mid_season = beaches.collect(
        records, settings, today=date(2027, 6, 15), pilot_town="Narragansett"
    )
    assert mid_season["pilot_town"] == "Narragansett"
    assert len(mid_season["passes"]) == 1
    assert mid_season["passes"][0]["name"] == "Resident Season Pass"
    assert mid_season["passes"][0]["fee_display"] == "$45"
    assert mid_season["retired"] == 1
    assert mid_season["gaps"] == {
        "rejected_missing_end_date": 1,
        "rejected_invalid": 1,
    }

    # The day after end_date, the 2027 pass retires automatically too.
    post_season = beaches.collect(
        records, settings, today=date(2027, 9, 7), pilot_town="Narragansett"
    )
    assert post_season["passes"] == []
    assert post_season["retired"] == 2


def test_council_build_renders_beach_passes_only_when_enabled(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"documents": {}}))
    (tmp_path / "beach-passes.json").write_text(
        json.dumps(
            [
                {
                    "town": "Narragansett",
                    "facility": "Narragansett Town Beach",
                    "name": "Resident Season Pass",
                    "eligibility": "Town residents and property taxpayers",
                    "fee_usd": 45,
                    "start_date": "2027-05-24",
                    "end_date": "2027-09-06",
                    "purchase_url": "https://www.narragansettri.gov/beach-passes",
                },
                {
                    "town": "Narragansett",
                    "facility": "Narragansett Town Beach",
                    "name": "No End Date Pass",
                    "eligibility": "Residents",
                    "fee_usd": 20,
                    "start_date": "2027-05-24",
                    "purchase_url": "https://www.narragansettri.gov/beach-passes",
                },
            ]
        )
    )

    off_out = tmp_path / "off"
    council.build(tmp_path, off_out, date(2027, 6, 15), _settings(enabled=False))
    assert not (off_out / "beaches").exists()

    on_out = tmp_path / "on"
    council.build(tmp_path, on_out, date(2027, 6, 15), _settings(enabled=True))
    raw = (on_out / "beaches/index.html").read_text()
    page = BeautifulSoup(raw, "html.parser")
    assert "Resident Season Pass — $45" in page.text
    assert "Town residents and property taxpayers" in page.text
    assert "No End Date Pass" not in page.text
    assert "1 entry was rejected because no end date was published" in page.text
    assert page.select_one('a[href="https://www.narragansettri.gov/beach-passes"]')
    assert page.select_one(".beach-card")["data-expires"].startswith(
        "2027-09-07T00:00:00"
    )
    assert page.select_one(".beach-card").has_attr("hidden")
    assert page.select_one("#beach-status").has_attr("data-expiry-status")
    assert "visibilitychange" in raw and "pageshow" in raw
    assert not re.search(
        r"github|crzyc|pages\.dev|author|generator", raw, re.IGNORECASE
    )
    assert not re.search(r"\bofficial\b", page.text, re.IGNORECASE)
    assert "Unofficial" in page.footer.text
