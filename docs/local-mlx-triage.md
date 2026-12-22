# Hybrid local MLX triage and escalation

`sca.local_triage` uses a loopback-only local MLX model server on the Mac Studio (`36 GB` unified memory, targeting 14B–32B 4-bit quantized models under a `20 GB` memory ceiling) for high-volume, zero-cost preprocessing before escalating complex or reader-facing items to frontier cloud LLMs.

## Safety guardrails

- **Loopback only:** `LoopbackMLXConfig` refuses any host outside `127.0.0.1`, `localhost`, or `::1`.
- **Never directly publishable:** Every triage result carries `"publishable": false`; reader-facing previews and recaps always flow through the frontier drafter and independent panel.
- **Graceful escalation:** Low confidence (`< 0.82`), sensitive content (`personnel`, `discipline`, `litigation`, `executive session`, `minors`), policy categories (`editorial`, `reader_facing`, `sensitive`, `legal`), schema errors, or an offline MLX server automatically produce a compact `handoff_packet` for cloud LLM escalation.

## Usage on Mac Studio

```bash
# Start a loopback-only local MLX OpenAI-compatible server (optional)
mlx_lm.server --model mlx-community/Qwen2.5-14B-Instruct-4bit --host 127.0.0.1 --port 8080

# Verify loopback server health
uv run python -m sca.local_triage health

# Run deduplication + local triage + escalation routing on a batch JSON file
uv run python -m sca.local_triage triage batch.json --min-confidence 0.82
```
