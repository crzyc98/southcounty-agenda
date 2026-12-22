"""Local Sunday audio briefing generator strictly from verified digest copy (#224).

Builds a deterministic ~3-5 minute spoken script solely from already-published
Sunday digest records, applies a South County pronunciation lexicon for local
TTS synthesis (`mlx_audio` on Mac Studio or macOS `say` + `afconvert`), and
binds every audio file to the exact script hash so withdrawn previews or recaps
automatically withhold stale audio.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from datetime import datetime
from email.utils import format_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
MAX_WORDS = 850  # ~5 minutes at ~160 wpm
MIN_AUDIO_BYTES = 1024
MIN_DURATION_SECONDS = 5.0
MAX_DURATION_SECONDS = 480.0
DEFAULT_MLX_VOICE = "af_heart"
DEFAULT_MLX_MODEL = "mlx-community/Kokoro-82M-bf16"

# Applied only to TTS synthesis input, never mutating the displayed transcript.
PRONUNCIATION_LEXICON: tuple[tuple[str, str], ...] = (
    (r"\bNarragansett\b", "Narra-gan-sett"),
    (r"\bChariho\b", "Chuh-rye-ho"),
    (r"\bQuonset\b", "Kwon-set"),
    (r"\bMatunuck\b", "Muh-tuh-nuck"),
    (r"\bWickford\b", "Wick-ferd"),
    (r"\bPeace\s+Dale\b", "Peace Dale"),
    (r"\bAshaway\b", "Ash-uh-way"),
    (r"\bShannock\b", "Shan-uck"),
    (r"\bTomaquag\b", "Tom-uh-kwog"),
    (r"\bNinigret\b", "Nin-ih-gret"),
    (r"\bWWTF\b", "wastewater treatment facility"),
    (r"\bRIGL\b", "Rhode Island General Laws"),
    (r"\bR\.I\.G\.L\.\b", "Rhode Island General Laws"),
    (r"\bRIDOT\b", "Rhode Island Department of Transportation"),
    (r"\bRIDEM\b", "Rhode Island Department of Environmental Management"),
    (r"\bCRMC\b", "Coastal Resources Management Council"),
    (r"\bCIP\b", "Capital Improvement Program"),
    (r"\bRFQ\b", "request for qualifications"),
    (r"\bRFP\b", "request for proposals"),
    (r"\bFY\s?(20\d{2})\b", r"fiscal year \1"),
)


def _clean(text: str | None) -> str:
    return " ".join(str(text or "").split())


def _join_list(items: list[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return ", ".join(items[:-1]) + f", and {items[-1]}"


def _ensure_period(text: str) -> str:
    cleaned = _clean(text)
    if not cleaned:
        return ""
    return cleaned if cleaned[-1] in ".!?" else cleaned + "."


def build_script(edition: dict, *, max_words: int = MAX_WORDS) -> str:
    """Build a deterministic spoken briefing strictly from published edition data.

    Adds no new facts, speculation, or private names. Respects the proposed vs.
    approved spending distinction on outcomes and caps total words to keep the
    briefing around 5 minutes.
    """
    towns = [_clean(t) for t in edition.get("towns", ()) if _clean(t)]
    label = _clean(edition.get("label"))
    if not towns or not label:
        raise ValueError("Sunday edition requires covered towns and a dated label")

    decisions = list(edition.get("decisions", ()))
    deadlines = list(edition.get("deadlines", ()))
    outcomes = list(edition.get("outcomes", ()))
    events = list(edition.get("events", ()))
    if not (decisions or deadlines or outcomes or events):
        raise ValueError("Sunday edition has no published entries to read")

    intro = (
        f"This is the South County Agenda Sunday audio briefing for {label}, "
        f"covering {_join_list(towns)}. "
        "This briefing uses an AI-generated voice reading only published "
        "summaries from southcountyagenda.org. Check the official source links "
        "on the site before attending."
    )
    outro = (
        "For full agendas, official notices, and minutes links, visit "
        "southcountyagenda.org."
    )

    body_sections: list[tuple[str, list[str]]] = []

    if decisions:
        lines: list[str] = []
        for item in decisions:
            town = _clean(item.get("town"))
            body = _clean(item.get("body"))
            when = _clean(item.get("when"))
            summary = _clean(item.get("summary"))
            lead = f"{town}, {body}" if town and town not in body else (body or town)
            if summary:
                lines.append(_ensure_period(f"In {lead} on {when}: {summary}"))
            else:
                lines.append(
                    _ensure_period(
                        f"{lead} meets on {when}; the official agenda link is on the site"
                    )
                )
        body_sections.append(("Upcoming decisions.", lines))

    if deadlines:
        lines = []
        for item in deadlines:
            town = _clean(item.get("town"))
            kind = _clean(item.get("kind") or "deadline")
            title = _clean(item.get("title"))
            due = _clean(item.get("deadline"))
            lines.append(_ensure_period(f"{town} {kind}: {title}, due {due}"))
        body_sections.append(("Open deadlines.", lines))

    if outcomes:
        lines = []
        for item in outcomes:
            town = _clean(item.get("town"))
            body = _clean(item.get("body"))
            summary = _clean(item.get("summary"))
            lead = f"{town}, {body}" if town and town not in body else (body or town)
            extras = []
            if item.get("approved_amount"):
                extras.append(f"approved spending {_clean(item['approved_amount'])}")
            elif item.get("capped_amount"):
                extras.append(f"approved up to {_clean(item['capped_amount'])}")
            elif item.get("proposed_amount"):
                extras.append(f"proposed cost {_clean(item['proposed_amount'])}")
            if item.get("vote"):
                extras.append(f"vote {_clean(item['vote'])}")
            suffix = f" ({'; '.join(extras)})" if extras else ""
            lines.append(_ensure_period(f"In {lead}: {summary}{suffix}"))
        body_sections.append(("Verified outcomes from approved minutes.", lines))

    if events:
        lines = []
        for item in events[:4]:
            town = _clean(item.get("town"))
            title = _clean(item.get("title"))
            when = _clean(item.get("when"))
            lines.append(_ensure_period(f"{town}: {title}, {when}"))
        body_sections.append(("Community events.", lines))

    budget = max_words - len(intro.split()) - len(outro.split())
    if budget < 20:
        raise ValueError("max_words is too small for the required disclosures")

    paragraphs: list[str] = [intro]
    used = 0
    for heading, lines in body_sections:
        selected: list[str] = []
        heading_words = len(heading.split())
        if used + heading_words >= budget:
            break
        for line in lines:
            w = len(line.split())
            needed = w + (heading_words if not selected else 0)
            if used + needed > budget:
                break
            selected.append(line)
            used += needed
        if selected:
            paragraphs.append(f"{heading} " + " ".join(selected))

    paragraphs.append(outro)
    return "\n\n".join(paragraphs)


def script_hash(edition: dict, *, max_words: int = MAX_WORDS) -> str:
    """Stable SHA-256 of the deterministic script for this published edition."""
    return hashlib.sha256(
        build_script(edition, max_words=max_words).encode("utf-8")
    ).hexdigest()


def apply_pronunciation(script: str) -> str:
    """Apply South County local pronunciation replacements for TTS input."""
    spoken = script
    for pattern, replacement in PRONUNCIATION_LEXICON:
        spoken = re.sub(pattern, replacement, spoken)
    return spoken


def mlx_audio_available() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        importlib.import_module("mlx_audio")
    except ImportError:
        return False
    return True


def macos_say_available() -> bool:
    return (
        sys.platform == "darwin"
        and shutil.which("say") is not None
        and shutil.which("afconvert") is not None
    )


def resolve_tts_backend(backend: str = "auto") -> str:
    chosen = (backend or "auto").strip().lower()
    if chosen == "auto":
        if mlx_audio_available():
            return "mlx"
        if macos_say_available():
            return "say"
        raise ValueError(
            "No local TTS backend available (requires mlx-audio or macOS say)"
        )
    if chosen not in ("mlx", "say"):
        raise ValueError(
            f"Unknown TTS backend {backend!r}; expected 'auto', 'mlx', or 'say'"
        )
    return chosen


def probe_duration_seconds(audio_path: Path) -> float:
    """Measure audio duration locally via wav header or macOS afinfo / ffprobe."""
    if not audio_path.exists():
        raise ValueError(f"Audio file missing: {audio_path}")
    if audio_path.suffix.lower() == ".wav":
        with wave.open(str(audio_path), "rb") as wav:
            frames = wav.getnframes()
            rate = wav.getframerate()
            if rate <= 0:
                raise ValueError("Invalid WAV sample rate")
            return round(frames / rate, 2)
    if shutil.which("afinfo"):
        proc = subprocess.run(
            ["afinfo", str(audio_path)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode == 0:
            match = re.search(r"estimated duration:\s*([0-9.]+)\s*sec", proc.stdout)
            if match:
                return round(float(match.group(1)), 2)
    if shutil.which("ffprobe"):
        proc = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(audio_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return round(float(proc.stdout.strip()), 2)
    raise ValueError(f"Unable to measure audio duration for {audio_path}")


def validate_audio(
    audio_path: Path,
    *,
    min_bytes: int = MIN_AUDIO_BYTES,
    min_seconds: float = MIN_DURATION_SECONDS,
    max_seconds: float = MAX_DURATION_SECONDS,
) -> dict:
    """Verify non-empty size and sensible spoken duration before publishing."""
    if not audio_path.exists():
        raise ValueError(f"Audio file missing: {audio_path}")
    size = audio_path.stat().st_size
    if size < min_bytes:
        raise ValueError(f"Audio file too small ({size} bytes < {min_bytes})")
    duration = probe_duration_seconds(audio_path)
    if duration < min_seconds:
        raise ValueError(f"Audio duration too short ({duration}s < {min_seconds}s)")
    if duration > max_seconds:
        raise ValueError(f"Audio duration exceeds limit ({duration}s > {max_seconds}s)")
    mime = {
        ".m4a": "audio/mp4",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
    }.get(audio_path.suffix.lower(), "application/octet-stream")
    return {"bytes": size, "duration_seconds": duration, "mime_type": mime}


def format_duration(seconds: float) -> str:
    total = max(0, round(seconds))
    mins, secs = divmod(total, 60)
    return f"{mins}:{secs:02d}"


def synthesize_audio(
    script: str,
    output_path: Path,
    *,
    backend: str = "auto",
    voice: str | None = None,
    model: str = DEFAULT_MLX_MODEL,
) -> dict:
    """Synthesize spoken audio locally on Mac Studio (zero paid API calls)."""
    resolved = resolve_tts_backend(backend)
    spoken = apply_pronunciation(script)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if resolved == "mlx":
        cmd = [
            sys.executable,
            "-m",
            "mlx_audio.tts.generate",
            "--model",
            model,
            "--voice",
            voice or DEFAULT_MLX_VOICE,
            "--text",
            spoken,
            "--file_prefix",
            str(output_path.with_suffix("")),
        ]
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=180, check=False
        )
        if proc.returncode != 0:
            raise ValueError(f"mlx-audio synthesis failed: {proc.stderr.strip()}")
        # mlx-audio writes `<prefix>_000.wav` or `<prefix>.wav`
        candidates = [
            output_path,
            output_path.with_suffix(".wav"),
            output_path.parent / f"{output_path.stem}_000.wav",
        ]
        produced = next((p for p in candidates if p.exists()), None)
        if produced is None:
            raise ValueError("mlx-audio did not produce an audio file")
        if produced != output_path:
            if output_path.suffix.lower() == ".m4a" and shutil.which("afconvert"):
                conv = subprocess.run(
                    [
                        "afconvert",
                        "-f",
                        "m4af",
                        "-d",
                        "aac",
                        str(produced),
                        str(output_path),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                if conv.returncode != 0:
                    raise ValueError(f"afconvert failed: {conv.stderr.strip()}")
                produced.unlink(missing_ok=True)
            else:
                produced.replace(output_path)
    else:
        with tempfile.TemporaryDirectory() as work:
            aiff = Path(work) / "briefing.aiff"
            say_cmd = ["say", "-o", str(aiff)]
            if voice:
                say_cmd += ["-v", voice]
            proc = subprocess.run(
                say_cmd,
                input=spoken,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if proc.returncode != 0:
                raise ValueError(f"macOS say failed: {proc.stderr.strip()}")
            if output_path.suffix.lower() == ".m4a":
                conv = subprocess.run(
                    [
                        "afconvert",
                        "-f",
                        "m4af",
                        "-d",
                        "aac",
                        str(aiff),
                        str(output_path),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
            else:
                conv = subprocess.run(
                    [
                        "afconvert",
                        "-f",
                        "WAVE",
                        "-d",
                        "LEI16",
                        str(aiff),
                        str(output_path),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
            if conv.returncode != 0:
                raise ValueError(f"afconvert failed: {conv.stderr.strip()}")

    stats = validate_audio(output_path)
    return {
        "backend": resolved,
        "filename": output_path.name,
        **stats,
    }


def generate_edition_audio(
    edition_dir: Path,
    *,
    backend: str = "auto",
    voice: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Build script, synthesize audio, validate, and write `audio.json` beside `edition.json`."""
    edition = json.loads((edition_dir / "edition.json").read_text())
    script = build_script(edition)
    digest_sha = hashlib.sha256(script.encode("utf-8")).hexdigest()
    filename = f"briefing-{edition['date']}.m4a"
    audio_path = edition_dir / filename
    result = synthesize_audio(script, audio_path, backend=backend, voice=voice)
    stamp = (now or datetime.now(EASTERN)).astimezone(EASTERN).replace(microsecond=0)
    meta = {
        "date": edition["date"],
        "filename": result["filename"],
        "mime_type": result["mime_type"],
        "bytes": result["bytes"],
        "duration_seconds": result["duration_seconds"],
        "duration_label": format_duration(result["duration_seconds"]),
        "backend": result["backend"],
        "script_sha256": digest_sha,
        "words": len(script.split()),
        "generated_at": stamp.isoformat(),
    }
    (edition_dir / "script.txt").write_text(script + "\n", encoding="utf-8")
    (edition_dir / "audio.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return meta


def verified_audio(edition: dict, edition_dir: Path, base_url: str) -> dict | None:
    """Return verified audio metadata only when it matches the live filtered edition."""
    meta_path = edition_dir / "audio.json"
    if not meta_path.exists():
        return None
    meta = json.loads(meta_path.read_text())
    audio_file = edition_dir / meta.get("filename", "")
    if not audio_file.is_file():
        return None
    try:
        expected = script_hash(edition)
    except ValueError:
        return None
    if meta.get("script_sha256") != expected:
        return None
    base = base_url.rstrip("/") + "/"
    day = edition["date"]
    pub_dt = datetime.fromisoformat(f"{day}T08:15:00").replace(tzinfo=EASTERN)
    return {
        **meta,
        "path": audio_file,
        "url": f"{base}digest/{day}/{meta['filename']}",
        "pub_date_rfc2822": format_datetime(pub_dt),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sc = sub.add_parser("script", help="Print the deterministic Sunday audio script")
    sc.add_argument("edition_json", type=Path)

    gen = sub.add_parser("generate", help="Synthesize audio for a saved Sunday edition")
    gen.add_argument("edition_dir", type=Path)
    gen.add_argument("--backend", default="auto", choices=("auto", "mlx", "say"))
    gen.add_argument("--voice")

    args = parser.parse_args(argv)
    if args.command == "script":
        edition = json.loads(args.edition_json.read_text())
        print(build_script(edition))
        return 0
    if args.command == "generate":
        meta = generate_edition_audio(
            args.edition_dir, backend=args.backend, voice=args.voice
        )
        print(json.dumps(meta, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
