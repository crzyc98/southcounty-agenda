# Private on-device knowledge base

`sca.local_kb` indexes personal PDFs, markdown/text notes, and local audio recordings (`mlx-whisper`) into a private SQLite hybrid index (`~/.local/share/southcounty-agenda/private-kb.sqlite`, `0600` owner-only permissions) on the Mac Studio with **zero external network calls**.

## Usage on Mac Studio

```bash
# Incrementally ingest personal notes, PDFs, and voice memos
uv run python -m sca.local_kb ingest ~/Documents/personal-vault

# Ask a grounded question (extractive citations only, zero external egress)
uv run python -m sca.local_kb ask "When did I pay the Q3 property tax installment?"

# Optional synthesis via loopback-only local MLX server
uv run python -m sca.local_kb ask "Summarize the roof repair memo" --mlx-url http://127.0.0.1:8080
```

## Security, remote access, and backups

- **Zero cloud egress:** Indexing, embeddings (`local` or `mlx_embeddings`), `mlx-whisper` transcription, and loopback MLX Q&A make no external API requests. Any non-loopback `--mlx-url` is rejected by `LoopbackMLXConfig`.
- **Remote access:** Query from phone or laptop through your authenticated **T3 Connect** or **Tailscale** session on the Mac Studio (`t3 service install`) rather than exposing any HTTP port to the public internet.
- **Encryption at rest & backups:** Keep macOS **FileVault** enabled on the Mac Studio volume and back up `~/.local/share/southcounty-agenda/private-kb.sqlite` only to encrypted Time Machine or encrypted local/offsite storage. Never commit personal index files into git.
