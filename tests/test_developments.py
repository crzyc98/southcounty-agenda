"""Development tracking strictly by stable application ID (#40)."""

import copy
import json
import re
from datetime import date
from pathlib import Path

import yaml
from bs4 import BeautifulSoup

from sca import developments
from sca.build import council


def _settings(*, enabled=True):
    settings = copy.deepcopy(yaml.safe_load(Path("config/pilot.yaml").read_text()))
    settings["content"]["developments"] = enabled
    return settings


def test_developments_switch_is_off_by_default():
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    assert settings["content"]["developments"] is False


def test_matches_only_by_stable_id_and_never_merges_similar_names_or_towns():
    settings = _settings()
    records = [
        {
            "town": "South Kingstown",
            "body": "South Kingstown Planning Board",
            "date": "2026-10-15",
            "url": "https://example.org/sk/oct.pdf",
            "application_id": "pb-2026-014",
            "stage": "conceptual",
            "summary": "Harbor View Estates major land development",
            "recap_url": "https://example.org/sk/oct-minutes.pdf",
        },
        {
            "town": "South Kingstown",
            "body": "South Kingstown Planning Board",
            "date": "2026-12-10",
            "url": "https://example.org/sk/dec.pdf",
            "application_id": "PB-2026-014",
            "stage": "final",  # skipped preliminary -> stage gap
            "summary": "Harbor View Estates major land development",
        },
        # Similar project name, DIFFERENT application ID -> must stay separate.
        {
            "town": "South Kingstown",
            "body": "South Kingstown Planning Board",
            "date": "2026-12-10",
            "url": "https://example.org/sk/dec-b.pdf",
            "application_id": "PB-2026-019",
            "stage": "preliminary",
            "summary": "Harbor View Estates Phase II major land development",
        },
        # Same ID in a DIFFERENT town -> must stay separate.
        {
            "town": "North Kingstown",
            "body": "North Kingstown Planning Commission",
            "date": "2026-12-15",
            "url": "https://example.org/nk/dec.pdf",
            "application_id": "PB-2026-014",
            "stage": "preliminary",
            "summary": "Wickford Village parcel",
        },
        # Missing application ID -> never matched, counted in gaps.
        {
            "town": "South Kingstown",
            "body": "South Kingstown Planning Board",
            "date": "2026-12-10",
            "url": "https://example.org/sk/no-id.pdf",
            "item_text": "Harbor View Estates major land development continuation",
        },
        # Sensitive zoning enforcement item with ID -> excluded.
        {
            "town": "South Kingstown",
            "body": "South Kingstown Zoning Board of Review",
            "date": "2026-12-16",
            "url": "https://example.org/sk/enf.pdf",
            "application_id": "ZBR-26-04",
            "item_text": "Zoning enforcement notice of violation ZBR-26-04",
        },
    ]

    result = developments.collect(records, settings, today=date(2026, 12, 20))
    keys = {(d["town"], d["application_id"]) for d in result["developments"]}
    assert keys == {
        ("South Kingstown", "PB-2026-014"),
        ("South Kingstown", "PB-2026-019"),
        ("North Kingstown", "PB-2026-014"),
    }
    assert result["gaps"] == {
        "missing_id": 1,
        "skipped_sensitive": 1,
        "skipped_unverified": 0,
    }

    sk_014 = next(
        d
        for d in result["developments"]
        if (d["town"], d["application_id"]) == ("South Kingstown", "PB-2026-014")
    )
    assert len(sk_014["appearances"]) == 2
    assert any("Intermediate review stage" in g for g in sk_014["gaps"])
    assert any("2026-12-10" in g for g in sk_014["gaps"])


def test_long_time_gap_and_missing_id_extraction_from_documents(tmp_path):
    settings = _settings()
    (tmp_path / "text").mkdir()
    (tmp_path / "text/v1.json").write_text(
        json.dumps(
            {
                "items": [
                    "1. Public Hearing: Application #2026-08 Major Land Development",
                    "2. Conceptual review: Coastal Commons major land development",
                    "3. Call to Order",
                ]
            }
        )
    )
    (tmp_path / "text/v2.json").write_text(
        json.dumps(
            {
                "items": [
                    "1. Continued Hearing: Application No. 2026-08",
                ]
            }
        )
    )
    docs = {
        "u1": {
            "town": "Narragansett",
            "body": "Narragansett Planning Board",
            "date": "2026-06-01",
            "url": "https://example.org/n1.pdf",
            "sha256": "v1",
        },
        "u2": {
            "town": "Narragansett",
            "body": "Narragansett Planning Board",
            "date": "2026-12-01",
            "url": "https://example.org/n2.pdf",
            "sha256": "v2",
        },
    }
    raw = developments.from_documents(docs, tmp_path, settings)
    result = developments.collect(raw, settings, today=date(2026, 12, 16))
    assert len(result["developments"]) == 1
    entry = result["developments"][0]
    assert entry["application_id"] == "APP-2026-08"
    assert len(entry["appearances"]) == 2
    assert any("183-day gap" in g for g in entry["gaps"])
    assert result["gaps"]["missing_id"] == 1


def test_council_build_renders_developments_page_only_when_enabled(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"documents": {}}))
    (tmp_path / "developments.json").write_text(
        json.dumps(
            [
                {
                    "town": "South Kingstown",
                    "body": "South Kingstown Planning Board",
                    "date": "2026-12-10",
                    "url": "https://example.org/sk/dec.pdf",
                    "application_id": "PB-2026-014",
                    "stage": "preliminary",
                    "summary": "Mixed-use site plan",
                },
                {
                    "town": "South Kingstown",
                    "body": "South Kingstown Planning Board",
                    "date": "2026-12-10",
                    "url": "https://example.org/sk/noid.pdf",
                    "item_text": "Major land development without printed code",
                },
            ]
        )
    )

    off_out = tmp_path / "off"
    council.build(tmp_path, off_out, date(2026, 12, 16), _settings(enabled=False))
    assert not (off_out / "developments").exists()

    on_out = tmp_path / "on"
    council.build(tmp_path, on_out, date(2026, 12, 16), _settings(enabled=True))
    raw = (on_out / "developments/index.html").read_text()
    page = BeautifulSoup(raw, "html.parser")
    assert "PB-2026-014" in page.text
    assert "1 development item had no printed application identifier" in page.text
    assert not re.search(
        r"github|crzyc|pages\.dev|author|generator", raw, re.IGNORECASE
    )
    assert not re.search(r"\bofficial\b", page.text, re.IGNORECASE)
    assert "Unofficial" in page.footer.text


def test_real_agenda_ids_with_pdf_hyphen_spaces_and_summary_privacy():
    # Real PDF text from Narragansett Zoning Board includes a space after a hyphen.
    assert (
        developments.extract_id(
            "appealing the issuance of Permit Number B-25- 1095 by the Building Official"
        )
        == "PERMIT-B-25-1095"
    )
    assert (
        developments.extract_id(
            "appealing the issuance of Permit Number B-25- 1096 by the Building Official"
        )
        == "PERMIT-B-25-1096"
    )
    assert (
        developments.extract_id("Continuation of Petition ZBR-26-35: variance request")
        == "ZBR-26-35"
    )
    assert (
        developments.extract_id(
            "Coastal Resources Management Council Application Number 2026-07-017"
        )
        == "APP-2026-07-017"
    )
    assert (
        developments.extract_id("Energy Facility Siting Board Docket No. SB-2026-02")
        == "SB-2026-02"
    )

    settings = _settings()
    records = [
        # Two different 2025 permits with hyphen spaces must never collide.
        {
            "town": "Narragansett",
            "body": "Narragansett Zoning Board",
            "date": "2026-12-17",
            "url": "https://example.org/narr/zbr.pdf",
            "item_text": "Appeal of Permit Number B-25- 1095",
            "summary": "Appeal regarding 40 Newton Avenue (Plat G, Lot 2)",
        },
        {
            "town": "Narragansett",
            "body": "Narragansett Zoning Board",
            "date": "2026-12-17",
            "url": "https://example.org/narr/zbr.pdf",
            "item_text": "Appeal of Permit Number B-25- 1096",
            "summary": "Accessory structure permit appeal",
        },
        # Sensitive summary alongside non-sensitive item_text must still be excluded.
        {
            "town": "South Kingstown",
            "body": "South Kingstown Zoning Board of Review",
            "date": "2026-12-16",
            "url": "https://example.org/sk/zbr.pdf",
            "item_text": "Petition ZBR-26-99 review",
            "summary": "Zoning enforcement notice of violation",
        },
    ]
    result = developments.collect(records, settings, today=date(2026, 12, 20))
    by_id = {d["application_id"]: d for d in result["developments"]}
    assert set(by_id) == {"PERMIT-B-25-1095", "PERMIT-B-25-1096"}
    assert result["gaps"]["skipped_sensitive"] == 1
    # Board summary with private street address/plat-lot is stripped.
    assert by_id["PERMIT-B-25-1095"]["appearances"][0]["summary"] == ""
    assert (
        by_id["PERMIT-B-25-1096"]["appearances"][0]["summary"]
        == "Accessory structure permit appeal"
    )
