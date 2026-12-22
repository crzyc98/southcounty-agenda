# Sunday audio briefing

`sca.audio_briefing` turns an already-reviewed, published Sunday digest edition (`pilot/digest/<date>/edition.json`) into a concise ~3–5 minute spoken audio briefing synthesized locally on the Mac Studio at zero API cost.

## Editorial & release guardrails

- **Published copy only:** `build_script` deterministically reads only `towns`, `decisions`, `deadlines`, `outcomes`, and `events` from the verified edition JSON. It never adds facts, speculation, or private names, and preserves proposed vs. approved spending wording.
- **Explicit AI-voice disclosure:** Every episode opens with a dated disclosure that an AI voice is reading published summaries from `southcountyagenda.org`.
- **Automatic withdrawal binding:** `audio.json` records `script_sha256`. During `digest.publish_archive`, any withdrawn preview or recap changes the filtered edition's script hash and automatically withholds the stale audio player and podcast enclosure until regenerated.
- **Disabled by default:** Gated behind `content.audio_briefing: false` in `config/pilot.yaml` and the Phase 4 accuracy gate (`sca.accuracy.enabled(settings, "audio_briefing")`).

## Local synthesis on Mac Studio

```bash
# Preview the deterministic spoken script
uv run python -m sca.audio_briefing script pilot/digest/2026-12-20/edition.json

# Synthesize locally (prefers mlx-audio/Kokoro when installed, falls back to macOS say + afconvert)
uv run python -m sca.audio_briefing generate pilot/digest/2026-12-20 --backend auto
```

South County local place and agency names (`Narragansett`, `Chariho`, `Quonset`, `Matunuck`, `Wickford`, `Ninigret`, `RIGL`, `WWTF`, `FY20XX`) are expanded via `PRONUNCIATION_LEXICON` for TTS input without altering the displayed text.
