# Hybrid local MLX triage and escalation

`sca.local_triage` uses the Mac Studio's shared local model server (Splash, `http://127.0.0.1:1234`, `glimmer-1.5-30b` by default) for high-volume, zero-cost preprocessing before escalating complex or reader-facing items to frontier cloud LLMs.

## Safety guardrails

- **Loopback only:** `LoopbackMLXConfig` refuses any host outside `127.0.0.1`, `localhost`, or `::1`.
- **Never directly publishable:** Every triage result carries `"publishable": false`; reader-facing previews and recaps always flow through the frontier drafter and independent panel.
- **Graceful escalation:** Low confidence (`< 0.82`), sensitive content (`personnel`, `discipline`, `litigation`, `executive session`, `minors`), policy categories (`editorial`, `reader_facing`, `sensitive`, `legal`), schema errors, or an offline MLX server automatically produce a compact `handoff_packet` for cloud LLM escalation.

## Usage on Mac Studio

```bash
# Verify loopback server health. It starts at login.
uv run python -m sca.local_triage health

# Run deduplication + local triage + escalation routing on a batch JSON file
uv run python -m sca.local_triage triage batch.json --min-confidence 0.82
```

The server loads the model on the first request and unloads it after five idle minutes. Requests ask for the least reasoning and send a JSON schema, and the reply is still validated before use. For another loopback server, pass `--base-url` without `/v1` and `--model`. It must accept `response_format` with a JSON schema.

The default model reports about 0.95 confidence on nearly every agenda, so the confidence threshold rarely escalates anything. The sensitive-content and category rules do that work.
