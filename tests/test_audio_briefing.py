import json
import wave
from pathlib import Path

import pytest
import yaml

from sca import audio_briefing, digest


def _sample_edition():
    return {
        "date": "2026-12-20",
        "label": "December 20, 2026",
        "subject": "South County Agenda · Sunday Digest · December 20, 2026",
        "base_url": "https://southcountyagenda.org/",
        "url": "https://southcountyagenda.org/digest/2026-12-20/",
        "archive_url": "https://southcountyagenda.org/digest/",
        "towns": ["Narragansett", "North Kingstown"],
        "decisions": [
            {
                "town": "Narragansett",
                "body": "Narragansett Town Council",
                "date": "2026-12-21",
                "when": "Mon, Dec 21 · 7:00 PM",
                "summary": "The Town Council may approve a $60,000 WWTF generator amendment.",
                "url": "https://southcountyagenda.org/council/narragansett/2026-12-21-1900/",
                "agenda_url": "https://opengov.sos.ri.gov/example.pdf",
            }
        ],
        "deadlines": [
            {
                "town": "North Kingstown",
                "kind": "bid",
                "title": "NKGC Clubhouse improvements",
                "deadline": "Jan 8, 2027",
                "expires": "2027-01-08T10:00:00-05:00",
                "url": "https://southcountyagenda.org/towns/north-kingstown/",
            }
        ],
        "outcomes": [
            {
                "town": "North Kingstown",
                "body": "North Kingstown Town Council",
                "date": "2026-12-07",
                "action": "Approval",
                "summary": "Wilson Park playground phase one was awarded.",
                "proposed_amount": None,
                "approved_amount": "$251,340.85",
                "capped_amount": None,
                "vote": "5-0",
                "url": "https://southcountyagenda.org/council/north-kingstown/2026-12-07-1900/#recap",
                "minutes_url": "https://opengov.sos.ri.gov/minutes.pdf",
            }
        ],
        "events": [],
        "news": [],
        "news_enabled": False,
    }


def _write_wav(path: Path, seconds: float = 12.0, rate: int = 8000):
    frames = int(seconds * rate)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00" * frames)


def test_build_script_uses_only_published_copy_and_discloses_ai_voice():
    edition = _sample_edition()
    script = audio_briefing.build_script(edition)
    assert "December 20, 2026" in script
    assert "AI-generated voice" in script
    assert "southcountyagenda.org" in script
    assert "$60,000 WWTF generator amendment" in script
    assert "approved spending $251,340.85" in script
    assert len(script.split()) <= audio_briefing.MAX_WORDS

    spoken = audio_briefing.apply_pronunciation(
        "Narragansett Chariho Quonset WWTF FY2028 RIGL"
    )
    assert "Narra-gan-sett" in spoken
    assert "Chuh-rye-ho" in spoken
    assert "Kwon-set" in spoken
    assert "wastewater treatment facility" in spoken
    assert "fiscal year 2028" in spoken
    assert "Rhode Island General Laws" in spoken


def test_validate_audio_checks_size_and_duration(tmp_path):
    good = tmp_path / "good.wav"
    _write_wav(good, seconds=15.0)
    info = audio_briefing.validate_audio(good)
    assert info["duration_seconds"] == pytest.approx(15.0)
    assert info["mime_type"] == "audio/wav"

    too_short = tmp_path / "short.wav"
    _write_wav(too_short, seconds=1.0)
    with pytest.raises(ValueError, match="duration too short"):
        audio_briefing.validate_audio(too_short)

    tiny = tmp_path / "tiny.m4a"
    tiny.write_bytes(b"123")
    with pytest.raises(ValueError, match="too small"):
        audio_briefing.validate_audio(tiny)


def test_publish_archive_gates_audio_and_withholds_on_withdrawal(tmp_path):
    cfg = yaml.safe_load(Path("config/pilot.yaml").read_text())
    assert cfg["content"]["audio_briefing"] is False

    edition = _sample_edition()
    store = tmp_path / "store"
    ed_dir = store / edition["date"]
    ed_dir.mkdir(parents=True)
    (ed_dir / "edition.json").write_text(json.dumps(edition))

    # Create matching site pages so _still_published keeps every entry.
    site = tmp_path / "site"
    (site / "sitemap.xml").parent.mkdir(parents=True, exist_ok=True)
    (site / "sitemap.xml").write_text("<urlset></urlset>")
    dec_page = site / "council/narragansett/2026-12-21-1900/index.html"
    dec_page.parent.mkdir(parents=True)
    dec_page.write_text(f"<p>{edition['decisions'][0]['summary']}</p>")
    out_page = site / "council/north-kingstown/2026-12-07-1900/index.html"
    out_page.parent.mkdir(parents=True)
    out_page.write_text(f"<p>{edition['outcomes'][0]['summary']}</p>")

    wav_name = "briefing-2026-12-20.wav"
    _write_wav(ed_dir / wav_name, seconds=20.0)
    meta = {
        "date": "2026-12-20",
        "filename": wav_name,
        "mime_type": "audio/wav",
        "bytes": (ed_dir / wav_name).stat().st_size,
        "duration_seconds": 20.0,
        "duration_label": "0:20",
        "backend": "say",
        "script_sha256": audio_briefing.script_hash(edition),
        "words": 100,
        "generated_at": "2026-12-20T08:15:00-05:00",
    }
    (ed_dir / "audio.json").write_text(json.dumps(meta))

    # Disabled by default -> no audio player, no podcast.xml.
    digest.publish_archive(
        store, site, "https://southcountyagenda.org/", audio_enabled=False
    )
    html_off = (site / "digest/2026-12-20/index.html").read_text()
    assert 'id="audio-briefing"' not in html_off
    assert not (site / "digest/podcast.xml").exists()

    # Enabled -> renders player, copies audio file, writes valid podcast.xml enclosure.
    digest.publish_archive(
        store, site, "https://southcountyagenda.org/", audio_enabled=True
    )
    html_on = (site / "digest/2026-12-20/index.html").read_text()
    assert 'id="audio-briefing"' in html_on
    assert wav_name in html_on
    assert (site / "digest/2026-12-20" / wav_name).is_file()
    rss = (site / "digest/podcast.xml").read_text()
    assert (
        f'enclosure url="https://southcountyagenda.org/digest/2026-12-20/{wav_name}"'
        in rss
    )

    # Withdraw the decision summary -> filtered script hash changes -> stale audio withheld!
    dec_page.write_text("<p>Preview withdrawn.</p>")
    site2 = tmp_path / "site2"
    (site2 / "sitemap.xml").parent.mkdir(parents=True)
    (site2 / "sitemap.xml").write_text("<urlset></urlset>")
    d2 = site2 / "council/narragansett/2026-12-21-1900/index.html"
    d2.parent.mkdir(parents=True)
    d2.write_text("<p>Preview withdrawn.</p>")
    o2 = site2 / "council/north-kingstown/2026-12-07-1900/index.html"
    o2.parent.mkdir(parents=True)
    o2.write_text(f"<p>{edition['outcomes'][0]['summary']}</p>")

    digest.publish_archive(
        store, site2, "https://southcountyagenda.org/", audio_enabled=True
    )
    html_withdrawn = (site2 / "digest/2026-12-20/index.html").read_text()
    assert 'id="audio-briefing"' not in html_withdrawn
    assert not (site2 / "digest/podcast.xml").exists()
