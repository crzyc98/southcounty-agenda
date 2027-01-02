"""Offline tests for first-party YouTube video discussion context."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
import yaml

from sca import recaps, runner, video_context
from sca.build import council


def _sk_source(meeting_id: str = "1096217", meeting_date: str = "2026-11-23") -> dict:
    return {
        "body": "South Kingstown Town Council",
        "date": meeting_date,
        "time": "19:30",
        "meeting_id": meeting_id,
        "url": "https://opengov.sos.ri.gov/Common/DownloadMeetingFiles?FilePath=%5CMinutes%5C3943%5C2026%5C574156.pdf",
        "passages": [
            (
                "F. Michael Stach, Harbormaster/NRO, reviews an objection to CRMC "
                "Public Notice 2026-08-078 to replace and improve the existing timber pier.\n"
                "UNANIMOUSLY VOTED: to authorize the Town Manager to submit a letter to CRMC."
            ),
            (
                "11. Public Comment\n"
                "Jane Citizen, 42 Main Street, spoke about speeding on Middlebridge Road.\n"
                "Discussion ensues relative to traffic calming on Middlebridge Road."
            ),
        ],
    }


def test_parse_title_date_handles_double_spaces_and_formats():
    assert (
        video_context.parse_title_date("Narragansett Town Council - December 21,  2026")
        == "2026-12-21"
    )
    assert (
        video_context.parse_title_date("November 23, 2026 Town Council") == "2026-11-23"
    )
    assert video_context.parse_title_date("Town Council 11/02/2026") == "2026-11-02"
    assert video_context.parse_title_date("Council 2026-11-09") == "2026-11-09"
    assert video_context.parse_title_date("No date here") is None


def test_match_regular_video_filters_sessions_and_ambiguity():
    uploads = [
        {
            "video_id": "RJhUqqptidU",
            "title": "Narragansett Town Council - November 16,  2026 Executive Session",
            "published_at": "2026-11-17T02:00:00Z",
        },
        {
            "video_id": "O7Dr-PkM6Iw",
            "title": "Narragansett Town Council - November 16,  2026",
            "published_at": "2026-11-17T02:05:00Z",
        },
        {
            "video_id": "AEvfHkBxFi8",
            "title": "Narragansett Town Council - December 21,  2026 Work Session",
            "published_at": "2026-12-22T01:00:00Z",
        },
        {
            "video_id": "9dnsO1HXbeY",
            "title": "November 30, 2026 Swearing-In Ceremony",
            "published_at": "2026-12-01T01:00:00Z",
        },
    ]
    match = video_context.match_regular_video(uploads, "2026-11-16")
    assert match is not None
    assert match["video_id"] == "O7Dr-PkM6Iw"
    assert match["url"] == "https://www.youtube.com/watch?v=O7Dr-PkM6Iw"

    # Work session and swearing-in are excluded.
    assert video_context.match_regular_video(uploads, "2026-12-21") is None
    assert video_context.match_regular_video(uploads, "2026-11-30") is None

    # Duplicate regular videos on the same date are rejected as ambiguous.
    dup = [
        *uploads,
        {
            "video_id": "MC6ETzGFt4M",
            "title": "Narragansett Town Council - November 16, 2026 Part 2",
            "published_at": "2026-11-17T03:00:00Z",
        },
    ]
    assert video_context.match_regular_video(dup, "2026-11-16") is None


def test_canonical_youtube_url_and_timestamps():
    assert (
        video_context.canonical_youtube_url(
            "https://www.youtube.com/watch?v=MC6ETzGFt4M&t=90s"
        )
        == "https://www.youtube.com/watch?v=MC6ETzGFt4M"
    )
    assert (
        video_context.canonical_youtube_url("https://youtu.be/MC6ETzGFt4M")
        == "https://www.youtube.com/watch?v=MC6ETzGFt4M"
    )
    assert (
        video_context.canonical_youtube_url("https://evil.example/watch?v=MC6ETzGFt4M")
        is None
    )
    assert (
        video_context.canonical_youtube_url(
            "http://www.youtube.com/watch?v=MC6ETzGFt4M"
        )
        is None
    )
    assert (
        video_context.canonical_youtube_url("https://www.youtube.com/watch?v=short")
        is None
    )

    assert video_context.parse_timestamp("01:34:30") == 5670
    assert video_context.parse_timestamp("55:12") == 3312
    assert video_context.format_timestamp(5670) == "1:34:30"
    assert video_context.format_timestamp(3312) == "55:12"
    assert (
        video_context.timestamp_url("https://www.youtube.com/watch?v=MC6ETzGFt4M", 5670)
        == "https://www.youtube.com/watch?v=MC6ETzGFt4M&t=5670s"
    )


def test_validate_note_enforces_editorial_and_privacy_rules():
    source = _sk_source()
    body = source["body"]
    pier_passage = source["passages"][0]
    public_comment = source["passages"][1]

    good = (
        "The harbormaster presented navigation charts showing severe shoaling near "
        "the proposed pier site and raised navigation safety and shoreline access concerns."
    )
    assert video_context.validate_note(body, pier_passage, good) == good

    bad_notes = [
        "Councilors voted 5-0 to oppose the pier.",  # vote tally + outcome
        "The project costs $500,000 for timber replacement.",  # dollar amount
        "Councilors approved the harbormaster recommendation.",  # outcome verb
        "A heated debate erupted over the pier.",  # non-neutral tone
        "Staff discussed the victualling license renewal.",  # clerk jargon
        "A resident at 42 Main Street spoke about speeding.",  # street address
        "Mr. Smith raised navigation concerns.",  # titled name
        'The harbormaster said "severe shoaling" hurts boats.',  # quotes / markup
        "Councilors discussed litigation over the pier.",  # sensitive
    ]
    for bad in bad_notes:
        with pytest.raises(ValueError):
            video_context.validate_note(body, pier_passage, bad)

    # Naming a public comment speaker is rejected.
    with pytest.raises(ValueError):
        video_context.validate_note(
            body, public_comment, "Citizen spoke about speeding on Middlebridge Road."
        )


def test_build_staged_record_enforces_date_independence_and_per_item_filtering():
    source = _sk_source()
    extracted = {
        "video_url": "https://www.youtube.com/watch?v=MC6ETzGFt4M",
        "video_date_iso": "2026-11-23",
        "video_session_type": "Regular Meeting",
        "video_title_or_opening": "South Kingstown Town Council - November 23, 2026",
        "extractor": "gemini-3.5-flash",
        "items": [
            {
                "passage": 0,
                "start_time": "01:34:30",
                "end_time": "01:49:40",
                "discussion_note": (
                    "The harbormaster presented navigation charts showing shoaling "
                    "near the pier and raised navigation safety and shoreline access concerns."
                ),
                "confidence": "high",
            },
            {
                "passage": 1,
                "start_time": "01:52:10",
                "end_time": "01:56:35",
                "discussion_note": "A resident spoke about speeding on Middlebridge Road.",
                "confidence": "medium",
            },
        ],
    }
    verification = {
        "video_url": "https://www.youtube.com/watch?v=MC6ETzGFt4M",
        "video_date": "2026-11-23",
        "session_type": "Regular Meeting",
        "extractor": "gemini-3.5-flash",
        "verifier": "gemini-3.5-flash-lite (automated)",
        "checks": [
            {
                "passage": 0,
                "confirmed": True,
                "timestamp_accurate": True,
                "privacy_ok": True,
                "notes": "Matches harbormaster presentation.",
            },
            {
                "passage": 1,
                "confirmed": False,
                "timestamp_accurate": True,
                "privacy_ok": True,
                "notes": "Speaker was town staff, not a resident.",
            },
        ],
    }

    record, rejected = video_context.build_staged_record(
        source=source, extracted=extracted, verification=verification
    )
    assert len(record["items"]) == 1
    assert record["items"][0]["passage"] == 0
    assert record["items"][0]["start_seconds"] == 5670
    assert record["items"][0]["timestamp"] == "1:34:30"
    assert len(rejected) == 1
    assert rejected[0]["passage"] == 1

    # Date mismatch fails top-level staging.
    wrong_date = {**extracted, "video_date_iso": "2026-07-20"}
    with pytest.raises(ValueError, match="date"):
        video_context.build_staged_record(
            source=source, extracted=wrong_date, verification=verification
        )

    # Executive session fails top-level staging.
    exec_session = {**extracted, "video_session_type": "Executive Session"}
    with pytest.raises(ValueError, match="session"):
        video_context.build_staged_record(
            source=source, extracted=exec_session, verification=verification
        )

    # Same extractor and verifier model fails independence.
    same_model = {**verification, "verifier": "gemini-3.5-flash (automated)"}
    with pytest.raises(ValueError, match="independent"):
        video_context.build_staged_record(
            source=source, extracted=extracted, verification=same_model
        )


def test_fetch_and_gemini_clients_offline_with_mock_transport():
    yt_payload = {
        "items": [
            {
                "snippet": {
                    "title": "November 23, 2026 Town Council",
                    "publishedAt": "2026-11-24T04:00:00Z",
                },
                "contentDetails": {"videoId": "MC6ETzGFt4M"},
            }
        ]
    }

    def yt_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "fake-yt-key"
        assert request.url.params["playlistId"] == "UUOz_gL-w5KrVcyoMxojLVmw"
        return httpx.Response(200, json=yt_payload)

    with httpx.Client(transport=httpx.MockTransport(yt_handler)) as client:
        uploads = video_context.fetch_channel_uploads(
            "UCOz_gL-w5KrVcyoMxojLVmw", "fake-yt-key", client=client
        )
    assert len(uploads) == 1
    assert uploads[0]["video_id"] == "MC6ETzGFt4M"

    gemini_payload = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": json.dumps(
                                {
                                    "video_date_iso": "2026-11-23",
                                    "video_session_type": "Regular Meeting",
                                    "video_title_or_opening": "SK Town Council",
                                    "items": [
                                        {
                                            "passage": 0,
                                            "start_time": "01:34:30",
                                            "end_time": "01:49:40",
                                            "discussion_note": "The harbormaster raised navigation safety concerns near the pier.",
                                            "confidence": "high",
                                        }
                                    ],
                                }
                            )
                        }
                    ]
                }
            }
        ],
        "usageMetadata": {"promptTokenCount": 12000, "candidatesTokenCount": 150},
    }

    def gemini_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "fake-gemini-key"
        return httpx.Response(200, json=gemini_payload)

    source = _sk_source()
    draft = {
        "drafter": "claude-sonnet-5-6",
        "items": [
            {
                "passage": 0,
                "action": "approval",
                "summary": "State fisheries pier: an objection letter to the coastal agency was authorized.",
            }
        ],
    }
    with httpx.Client(transport=httpx.MockTransport(gemini_handler)) as client:
        out = video_context.extract_video_context(
            api_key="fake-gemini-key",
            youtube_url="https://www.youtube.com/watch?v=MC6ETzGFt4M",
            source=source,
            draft=draft,
            client=client,
        )
    assert out["date_matches_filing"] is True
    assert out["items"][0]["passage"] == 0


def test_council_builder_gates_video_context_behind_switch(tmp_path):
    root = tmp_path / "pilot"
    root.mkdir()
    (root / "text").mkdir()

    source = _sk_source()
    draft = {
        "drafter": "claude-sonnet-5-6",
        "items": [
            {
                "passage": 0,
                "action": "approval",
                "summary": "State fisheries pier: a letter objecting to the pier plan was authorized.",
            }
        ],
    }
    gate: dict = {}
    recaps.qualify(gate, source["body"])
    packet, _ = recaps.evaluate(gate, source, draft)
    assert packet is not None
    review = {
        "id": packet["id"],
        "reviewer": "gemini-4-neon (automated)",
        "checks": [{**fact, "confirmed": True} for fact in packet["claims"]],
    }
    _, verified = recaps.evaluate(gate, source, draft, review)
    assert verified

    state = {
        "documents": {
            "sk-1": {
                "town": "South Kingstown",
                "body": source["body"],
                "date": source["date"],
                "time": source["time"],
                "url": "https://southkingstownri.api.civicclerk.com/v1/Meetings/1/Agenda",
                "state": {
                    "source": "https://opengov.sos.ri.gov/OpenMeetingsPublic/OpenMeetingDashboard?subtopmenuId=201&EntityID=3943&MeetingID=1096217",
                    "time": source["time"],
                },
                "status": "pending",
            }
        }
    }
    (root / "state.json").write_text(json.dumps(state))
    (root / "recap-gate.json").write_text(json.dumps(gate))
    (root / "recaps.json").write_text(
        json.dumps(
            {
                "1096217": {
                    "status": "posted",
                    "check": {
                        "ok": True,
                        "body": source["body"],
                        "date": source["date"],
                        "time": source["time"],
                        "meeting_id": "1096217",
                    },
                    "source": source,
                    "draft": draft,
                }
            }
        )
    )
    (root / "video-context.json").write_text(
        json.dumps(
            {
                "1096217": {
                    "body": source["body"],
                    "date": source["date"],
                    "meeting_id": "1096217",
                    "video_url": "https://www.youtube.com/watch?v=MC6ETzGFt4M",
                    "video_date": source["date"],
                    "session_type": "Regular Meeting",
                    "extractor": "gemini-3.5-flash",
                    "verifier": "gemini-3.5-flash-lite (automated)",
                    "items": [
                        {
                            "passage": 0,
                            "start_seconds": 5670,
                            "timestamp": "1:34:30",
                            "note": "The harbormaster presented navigation charts showing severe shoaling near the proposed pier.",
                        }
                    ],
                }
            }
        )
    )

    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    now = datetime(2026, 12, 1, 12, 0, tzinfo=ZoneInfo("America/New_York"))

    # Switch OFF (default): video context must not render.
    settings["content"]["video_context"] = False
    out_off = tmp_path / "site-off"
    council.build(root=root, output=out_off, settings=settings, now=now)
    html_off = (out_off / "south-kingstown/2026-11-23-1930/index.html").read_text()
    assert "State fisheries pier:" in html_off
    assert "Watch the meeting" not in html_off
    assert "From the meeting video" not in html_off

    # Switch ON: verified watch link and per-item labeled note render.
    settings["content"]["video_context"] = True
    out_on = tmp_path / "site-on"
    council.build(root=root, output=out_on, settings=settings, now=now)
    html_on = (out_on / "south-kingstown/2026-11-23-1930/index.html").read_text()
    assert "https://www.youtube.com/watch?v=MC6ETzGFt4M" in html_on
    assert "Watch the meeting" in html_on
    assert "From the meeting video (not the official record):" in html_on
    assert "https://www.youtube.com/watch?v=MC6ETzGFt4M&amp;t=5670s" in html_on
    assert "Watch at 1:34:30" in html_on


def test_runner_allowlists_video_context_and_pending_status():
    assert "pilot/video-context.json" in runner.COUNCIL_FILES
    channels = video_context.youtube_channels()
    assert channels["South Kingstown Town Council"] == "UCOz_gL-w5KrVcyoMxojLVmw"
    assert channels["Narragansett Town Council"] == "UCaXrjLKjolyaFtqVXBLwEfg"
    pending = video_context.pending_filings()
    assert all(row["body"] in channels for row in pending)
