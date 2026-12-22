import json
import time
from pathlib import Path

import pytest

from sca import archive_index


def _seed_workspace(tmp_path: Path):
    pilot = tmp_path / "pilot"
    data = tmp_path / "data"
    (pilot / "text").mkdir(parents=True)
    (pilot / "minutes").mkdir(parents=True)
    (data / "2026-12-21").mkdir(parents=True)

    sha1 = "1" * 64
    (pilot / "text" / f"{sha1}.json").write_text(
        json.dumps(
            {
                "text": "Narragansett Town Council Agenda",
                "items": [
                    "1. Scarborough WWTF Standby Generator Replacement with Wright-Pierce ($60,000).",
                    "2. Petition ZBR-26-42 dimensional variance for 44 Lafayette Avenue.",
                    "3. FY2028 School and Town Budget Work Session.",
                ],
                "method": "pdf_text",
            }
        )
    )
    (pilot / "state.json").write_text(
        json.dumps(
            {
                "documents": {
                    "doc1": {
                        "town": "Narragansett",
                        "body": "Narragansett Town Council",
                        "date": "2026-12-21",
                        "time": "19:00",
                        "url": "https://example.org/narragansett-agenda.pdf",
                        "sha256": sha1,
                        "state": {
                            "source": "https://opengov.sos.ri.gov/?MeetingID=1097461",
                            "time": "19:00",
                        },
                        "preview": {"tags": ["budget", "zoning"]},
                    }
                }
            }
        )
    )
    (pilot / "minutes" / "1095326.json").write_text(
        json.dumps(
            {
                "sha256": "2" * 64,
                "source": {
                    "body": "Narragansett Town Council",
                    "date": "2026-11-02",
                    "time": "19:00",
                    "meeting_id": "1095326",
                    "url": "https://example.org/minutes-nov.pdf",
                    "passages": [
                        "Approved FY2028 capital planning schedule by a 5-0 vote.",
                        "Continued Petition ZBR-26-42 to December.",
                    ],
                },
            }
        )
    )
    (pilot / "overviews.json").write_text(
        json.dumps(
            {
                "1097146": {
                    "sha256": "3" * 64,
                    "source": {
                        "body": "North Kingstown Town Council",
                        "date": "2026-12-14",
                        "meeting_id": "1097146",
                        "url": "https://example.org/nk-overview.pdf",
                        "passages": [
                            "Council reviewed Wickford harbor dredging and stormwater permits."
                        ],
                    },
                }
            }
        )
    )
    (data / "2026-12-21" / "meetings.json").write_text(
        json.dumps(
            [
                {
                    "town": "Hopkinton",
                    "body": "Hopkinton Town Council",
                    "date": "2026-12-21",
                    "time": "18:30",
                    "source": "https://opengov.sos.ri.gov/?MeetingID=1097448",
                    "agenda_url": "https://example.org/hopkinton.pdf",
                    "agenda_text": "Crandall Field stormwater design RFQ award to BETA up to $100,000.",
                    "cancelled": False,
                }
            ]
        )
    )
    return pilot, data


def test_sync_incremental_update_prune_and_verify(tmp_path):
    pilot, data = _seed_workspace(tmp_path)
    db = tmp_path / "cache" / "archive.sqlite"

    first = archive_index.sync_index(
        db_path=db, pilot_root=pilot, data_root=data, embedder_kind="local"
    )
    assert (first["added"], first["updated"], first["skipped"], first["removed"]) == (
        4,
        0,
        0,
        0,
    )
    assert first["integrity"]["ok"] is True
    assert first["integrity"]["documents"] == 4
    assert first["integrity"]["chunks"] == 7

    # Second run skips all unchanged hashes.
    second = archive_index.sync_index(
        db_path=db, pilot_root=pilot, data_root=data, embedder_kind="local"
    )
    assert (
        second["added"],
        second["updated"],
        second["skipped"],
        second["removed"],
    ) == (
        0,
        0,
        4,
        0,
    )

    # Revise one agenda sha256 and remove the overview -> 1 updated, 1 removed, 2 skipped.
    sha_new = "9" * 64
    (pilot / "text" / f"{sha_new}.json").write_text(
        json.dumps({"text": "Revised agenda", "items": ["1. Revised stormwater item"]})
    )
    state = json.loads((pilot / "state.json").read_text())
    state["documents"]["doc1"]["sha256"] = sha_new
    (pilot / "state.json").write_text(json.dumps(state))
    (pilot / "overviews.json").write_text("{}")

    third = archive_index.sync_index(
        db_path=db, pilot_root=pilot, data_root=data, embedder_kind="local"
    )
    assert (third["added"], third["updated"], third["skipped"], third["removed"]) == (
        0,
        1,
        2,
        1,
    )
    assert third["integrity"]["ok"] is True
    assert third["integrity"]["documents"] == 3


def test_hybrid_search_and_phase6_cited_retrieval(tmp_path):
    pilot, data = _seed_workspace(tmp_path)
    db = tmp_path / "archive.sqlite"
    archive_index.sync_index(
        db_path=db, pilot_root=pilot, data_root=data, embedder_kind="local"
    )

    t0 = time.perf_counter()
    hits = archive_index.search(
        "Scarborough standby generator Wright-Pierce", db_path=db
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert elapsed_ms < 1000
    assert hits and hits[0]["town"] == "Narragansett"
    assert "Wright-Pierce" in hits[0]["excerpt"]
    assert hits[0]["source_url"] == "https://opengov.sos.ri.gov/?MeetingID=1097461"

    # Town filter isolates Hopkinton.
    hop = archive_index.search("stormwater", db_path=db, town="Hopkinton")
    assert len(hop) == 1 and hop[0]["town"] == "Hopkinton"

    # Development tracking strictly by canonical ID (#40).
    dev = archive_index.retrieve_development("zbr-26-42", db_path=db)
    assert dev["application_id"] == "ZBR-26-42"
    assert dev["count"] == 2
    assert [a["kind"] for a in dev["appearances"]] == ["minutes", "agenda"]
    assert dev["gaps"] == []

    missing_dev = archive_index.retrieve_development("PB-2026-999", db_path=db)
    assert missing_dev["count"] == 0 and missing_dev["gaps"]

    # Budget history by fiscal year (#41) distinguishes proposals vs minutes outcomes.
    bud = archive_index.retrieve_budget("FY2028", db_path=db, town="Narragansett")
    assert bud["count"] == 2
    assert {r["record_status"] for r in bud["records"]} == {
        "minutes_outcome",
        "agenda_or_proposal",
    }

    # Topic retrieval (#39) surfaces month-count gap (< 3 distinct months).
    top = archive_index.retrieve_topic("zoning", db_path=db)
    assert top["count"] >= 1
    assert any("calendar month" in g for g in top["gaps"])


def test_indexes_real_repo_archive_under_100ms_query(tmp_path):
    db = tmp_path / "real.sqlite"
    stats = archive_index.sync_index(db_path=db, embedder_kind="local")
    assert stats["integrity"]["ok"] is True
    assert stats["integrity"]["documents"] >= 10

    t0 = time.perf_counter()
    hits = archive_index.search("Ocean Road Beautification", db_path=db)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert elapsed_ms < 100
    assert any(h["town"] == "Narragansett" for h in hits)


def test_optional_packets_dir_and_invalid_inputs(tmp_path):
    pilot, data = _seed_workspace(tmp_path)
    packets = tmp_path / "packets"
    packets.mkdir()
    fixture = Path(__file__).parent / "fixtures/recreation.pdf"
    (packets / "recreation-packet.pdf").write_bytes(fixture.read_bytes())

    db = tmp_path / "pkt.sqlite"
    stats = archive_index.sync_index(
        db_path=db,
        pilot_root=pilot,
        data_root=data,
        packets_dir=packets,
        embedder_kind="local",
    )
    assert stats["added"] == 5
    hits = archive_index.search("Recreation", db_path=db, kind="packet")
    assert hits and hits[0]["kind"] == "packet"

    with pytest.raises(ValueError, match="Unrecognized development"):
        archive_index.retrieve_development("Main Street", db_path=db)
    with pytest.raises(ValueError, match="Expected fiscal year"):
        archive_index.retrieve_budget("2027", db_path=db)
