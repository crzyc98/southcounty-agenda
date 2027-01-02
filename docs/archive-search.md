# Local archive search and cross-meeting memory

`sca.archive_index` builds a local SQLite hybrid index (FTS5 BM25 + L2-normalized dense embeddings fused via Reciprocal Rank Fusion) outside the git checkout (`~/.cache/southcounty-agenda/archive.sqlite` by default). It runs 100% locally with zero paid API calls.

## Indexing

Run an incremental update over `pilot/` (extracted agendas, minutes, and meeting overviews), `data/` (nine-town weekly filings), and any optional local PDF packets folder:

```bash
uv run python -m sca.archive_index index
uv run python -m sca.archive_index index --packets ~/Documents/sca-packets
```

- Unchanged `(doc_key, sha256)` filings are skipped.
- Revised hashes replace old chunks cleanly.
- Withdrawn or removed filings are pruned automatically.
- An integrity check (`verify`) runs after every sync to confirm FTS5 alignment, zero orphaned chunks, and matching vector dimensions.

### Optional MLX GPU embeddings on Mac Studio

By default `--embedder auto` uses `mlx_embeddings` (`mlx-community/all-MiniLM-L6-v2-4bit`) on macOS when installed, and falls back to the zero-dependency `local` feature-hashed embedder otherwise. Switching `--embedder` triggers a clean re-embed automatically.

## Cited cross-meeting retrieval (Phase 6 prep)

All queries stay offline/research-only while Phase 6 switches (`content.topics`, `content.developments`) remain off. `content.budgets` is on, but its [pages](budgets.md) do not use this index. Every hit returns official filing citations and explicit coverage gaps:

```bash
# General hybrid search
uv run python -m sca.archive_index search "wastewater generator" --town Narragansett

# Recurring development tracking strictly by canonical application ID (#40)
uv run python -m sca.archive_index development ZBR-26-42

# Budget history by fiscal year, separating proposals from minutes outcomes (#41)
uv run python -m sca.archive_index budget FY2028 --town Narragansett

# Topic history with calendar-month coverage gap reporting (#39)
uv run python -m sca.archive_index topic zoning
```
