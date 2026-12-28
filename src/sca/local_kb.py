"""On-device private knowledge base with local indexing, mlx-whisper, and grounded Q&A (#227).

Indexes personal PDFs, markdown/text notes, and local audio transcriptions into
a user-private SQLite database (0600 permissions, outside git) with zero
external network calls. Queries return strictly grounded answers with exact file
paths and page or audio timestamp citations.
"""

from __future__ import annotations

import argparse
import array
import hashlib
import importlib
import json
import os
import re
import sqlite3
import sys
import time
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import httpx
import pdfplumber

from sca.archive_index import RRF_K, LocalEmbedder, MLXEmbedder, make_embedder
from sca.local_triage import LoopbackMLXConfig

TEXT_EXTENSIONS = {".md", ".markdown", ".txt", ".rst"}
PDF_EXTENSIONS = {".pdf"}
AUDIO_EXTENSIONS = {".m4a", ".mp3", ".wav", ".flac", ".ogg"}
DEFAULT_WHISPER_MODEL = "mlx-community/whisper-large-v3-turbo"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    mtime TEXT NOT NULL,
    chunk_count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT NOT NULL REFERENCES files(path) ON DELETE CASCADE,
    locator TEXT NOT NULL,
    text TEXT NOT NULL,
    embedding BLOB NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_kb_chunks_path ON chunks(path);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text,
    path,
    locator,
    tokenize='porter unicode61'
);
"""


def default_kb_path() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "southcounty-agenda" / "private-kb.sqlite"


def _pack(values: list[float]) -> bytes:
    return array.array("f", values).tobytes()


def _unpack(blob: bytes) -> array.array:
    buf = array.array("f")
    buf.frombytes(blob)
    return buf


def _dot(a: array.array, b: array.array) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))


def _format_ts(seconds: float) -> str:
    total = max(0, int(seconds))
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    return f"{hours:02d}:{mins:02d}:{secs:02d}" if hours else f"{mins:02d}:{secs:02d}"


def _chunk_text(text: str, *, max_chars: int = 900) -> list[tuple[str, str]]:
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text or "") if p.strip()]
    chunks: list[tuple[str, str]] = []
    buf: list[str] = []
    size = 0
    for para in paragraphs:
        if buf and size + len(para) + 1 > max_chars:
            chunks.append((f"section {len(chunks) + 1}", "\n".join(buf)))
            buf = [para]
            size = len(para)
        else:
            buf.append(para)
            size += len(para) + 1
    if buf:
        chunks.append((f"section {len(chunks) + 1}", "\n".join(buf)))
    return chunks


def transcribe_audio_mlx(
    audio_path: Path, *, model: str = DEFAULT_WHISPER_MODEL
) -> list[tuple[str, str]]:
    """Transcribe a local audio file on-device via `mlx_whisper` with timestamps."""
    try:
        mod = importlib.import_module("mlx_whisper")
    except ImportError as exc:
        raise ValueError(
            "mlx-whisper is not installed; install it on Apple Silicon to transcribe audio locally"
        ) from exc
    result = mod.transcribe(str(audio_path), path_or_hf_repo=model)
    segments = result.get("segments") or []
    chunks: list[tuple[str, str]] = []
    if segments:
        for seg in segments:
            text = " ".join(str(seg.get("text", "")).split())
            if not text:
                continue
            start = _format_ts(float(seg.get("start", 0.0)))
            end = _format_ts(float(seg.get("end", 0.0)))
            chunks.append((f"{start}-{end}", text))
    elif text := " ".join(str(result.get("text", "")).split()):
        chunks.append(("00:00", text))
    return chunks


def _extract_file_chunks(
    path: Path, *, transcriber=None
) -> tuple[str, list[tuple[str, str]]]:
    ext = path.suffix.lower()
    if ext in TEXT_EXTENSIONS:
        return "note", _chunk_text(path.read_text(encoding="utf-8", errors="replace"))
    if ext in PDF_EXTENSIONS:
        pages: list[tuple[str, str]] = []
        with pdfplumber.open(BytesIO(path.read_bytes())) as doc:
            for page in doc.pages:
                txt = (page.extract_text() or "").strip()
                if txt:
                    pages.append((f"page {page.page_number}", txt))
                page.close()
        return "pdf", pages
    if ext in AUDIO_EXTENSIONS:
        fn = transcriber or transcribe_audio_mlx
        return "audio", fn(path)
    return "unsupported", []


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(_SCHEMA)
    # Restrict private index file to owner read/write only.
    if db_path.exists():
        os.chmod(db_path, 0o600)
    return conn


def _delete_file(conn: sqlite3.Connection, file_path: str) -> None:
    rows = conn.execute("SELECT id FROM chunks WHERE path = ?", (file_path,)).fetchall()
    for row in rows:
        conn.execute("DELETE FROM chunks_fts WHERE rowid = ?", (row["id"],))
    conn.execute("DELETE FROM chunks WHERE path = ?", (file_path,))
    conn.execute("DELETE FROM files WHERE path = ?", (file_path,))


def ingest_directory(
    folder: Path,
    *,
    db_path: Path | None = None,
    embedder_kind: str = "auto",
    embedder=None,
    transcriber=None,
    include_audio: bool = True,
) -> dict:
    """Incrementally ingest PDFs, notes, and local audio files with zero network egress."""
    if not folder.is_dir():
        raise ValueError(f"Ingestion folder does not exist: {folder}")
    t0 = time.perf_counter()
    target = db_path or default_kb_path()
    emb = embedder or make_embedder(embedder_kind)
    allowed = (
        TEXT_EXTENSIONS
        | PDF_EXTENSIONS
        | (AUDIO_EXTENSIONS if include_audio else set())
    )

    discovered: dict[str, Path] = {}
    for path in sorted(folder.rglob("*")):
        if (
            path.is_file()
            and not path.name.startswith(".")
            and path.suffix.lower() in allowed
        ):
            discovered[str(path.resolve())] = path

    added = updated = skipped = removed = failed = 0
    with _connect(target) as conn:
        prev_emb = conn.execute(
            "SELECT value FROM meta WHERE key = 'embedder'"
        ).fetchone()
        full_rebuild = prev_emb is None or prev_emb["value"] != emb.name
        existing = {
            row["path"]: row["sha256"]
            for row in conn.execute("SELECT path, sha256 FROM files").fetchall()
        }

        for old_path in set(existing) - set(discovered):
            if old_path.startswith(str(folder.resolve())):
                _delete_file(conn, old_path)
                removed += 1

        for key, path in discovered.items():
            raw_bytes = path.read_bytes()
            sha = hashlib.sha256(raw_bytes).hexdigest()
            if not full_rebuild and existing.get(key) == sha:
                skipped += 1
                continue
            try:
                kind, chunks = _extract_file_chunks(path, transcriber=transcriber)
            except ValueError:
                failed += 1
                continue
            if not chunks:
                continue
            if key in existing:
                _delete_file(conn, key)
                updated += 1
            else:
                added += 1
            mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat()
            vectors = emb.embed([txt for _, txt in chunks])
            conn.execute(
                "INSERT INTO files (path, kind, sha256, mtime, chunk_count) VALUES (?, ?, ?, ?, ?)",
                (key, kind, sha, mtime, len(chunks)),
            )
            for (locator, text), vec in zip(chunks, vectors, strict=True):
                cur = conn.execute(
                    "INSERT INTO chunks (path, locator, text, embedding) VALUES (?, ?, ?, ?)",
                    (key, locator, text, _pack(vec)),
                )
                conn.execute(
                    "INSERT INTO chunks_fts(rowid, text, path, locator) VALUES (?, ?, ?, ?)",
                    (cur.lastrowid, text, key, locator),
                )

        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('embedder', ?)",
            (emb.name,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('dim', ?)",
            (str(emb.dim),),
        )
        conn.commit()

    return {
        "db_path": str(target),
        "embedder": emb.name,
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "removed": removed,
        "failed": failed,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def search_kb(
    query: str,
    *,
    db_path: Path | None = None,
    limit: int = 5,
    embedder=None,
) -> list[dict]:
    """Hybrid BM25 + vector search over private on-device documents."""
    target = db_path or default_kb_path()
    if not target.exists():
        raise ValueError(f"Private KB database not found at {target}")
    if not query or not query.strip():
        return []

    with _connect(target) as conn:
        meta = {
            row["key"]: row["value"]
            for row in conn.execute("SELECT key, value FROM meta").fetchall()
        }
        stored = meta.get("embedder", LocalEmbedder.name)
        if embedder is not None:
            emb = embedder
        elif stored.startswith("mlx:"):
            emb = MLXEmbedder(stored.removeprefix("mlx:"))
        else:
            emb = LocalEmbedder()

        tokens = re.findall(r"[A-Za-z0-9]+", query)
        fts_expr = " OR ".join(f'"{t}"' for t in tokens[:12])
        fts_ranks: dict[int, int] = {}
        if fts_expr:
            rows = conn.execute(
                """
                SELECT c.id FROM chunks_fts f
                JOIN chunks c ON c.id = f.rowid
                WHERE chunks_fts MATCH ?
                ORDER BY bm25(chunks_fts)
                LIMIT ?
                """,
                (fts_expr, max(limit * 4, 25)),
            ).fetchall()
            fts_ranks = {row["id"]: rank for rank, row in enumerate(rows, start=1)}

        qvec = array.array("f", emb.embed([query])[0])
        candidates = conn.execute(
            """
            SELECT c.id, c.path, c.locator, c.text, c.embedding, f.kind, f.mtime
            FROM chunks c JOIN files f ON f.path = c.path
            """
        ).fetchall()

    by_id: dict[int, sqlite3.Row] = {}
    vec_scored: list[tuple[float, int]] = []
    for row in candidates:
        cid = row["id"]
        by_id[cid] = row
        sim = _dot(qvec, _unpack(row["embedding"]))
        if sim > 0.0:
            vec_scored.append((sim, cid))
    vec_scored.sort(reverse=True)
    vec_ranks = {
        cid: rank
        for rank, (_, cid) in enumerate(vec_scored[: max(limit * 4, 25)], start=1)
    }
    vec_sims = {cid: sim for sim, cid in vec_scored}

    pool = set(fts_ranks) | set(vec_ranks)
    fused: list[tuple[float, int]] = []
    for cid in pool:
        score = 0.0
        if cid in fts_ranks:
            score += 1.0 / (RRF_K + fts_ranks[cid])
        if cid in vec_ranks:
            score += 1.0 / (RRF_K + vec_ranks[cid])
        fused.append((score, cid))
    fused.sort(reverse=True)

    hits: list[dict] = []
    for score, cid in fused[:limit]:
        row = by_id[cid]
        hits.append(
            {
                "score": round(score, 5),
                "vector_similarity": round(vec_sims.get(cid, 0.0), 4),
                "bm25_rank": fts_ranks.get(cid),
                "path": row["path"],
                "kind": row["kind"],
                "locator": row["locator"],
                "mtime": row["mtime"],
                "excerpt": row["text"],
            }
        )
    return hits


def answer_question(
    question: str,
    *,
    db_path: Path | None = None,
    limit: int = 4,
    min_similarity: float = 0.12,
    llm_config: LoopbackMLXConfig | None = None,
    client: httpx.Client | None = None,
) -> dict:
    """Answer a question strictly from local cited passages; refuse to speculate on misses."""
    hits = search_kb(question, db_path=db_path, limit=limit)
    strong = [
        h
        for h in hits
        if h["bm25_rank"] is not None or h["vector_similarity"] >= min_similarity
    ]
    if not strong:
        return {
            "question": question,
            "grounded": False,
            "answer": "No matching local document supports this question.",
            "citations": [],
        }

    citations = [
        {
            "path": h["path"],
            "kind": h["kind"],
            "locator": h["locator"],
            "mtime": h["mtime"],
            "excerpt": h["excerpt"],
        }
        for h in strong
    ]

    if llm_config is not None:
        context = "\n\n".join(
            f"[{i}] {c['path']} ({c['locator']}):\n{c['excerpt']}"
            for i, c in enumerate(citations, start=1)
        )
        own = client is None
        http = client or httpx.Client(timeout=llm_config.timeout_seconds)
        try:
            resp = http.post(
                f"{llm_config.base_url.rstrip('/')}/v1/chat/completions",
                json={
                    "model": llm_config.model,
                    "temperature": 0.0,
                    "reasoning_effort": "none",
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "Answer strictly from the numbered local excerpts below. "
                                "Cite sources like [1]. If the excerpts do not answer the question, "
                                "say so explicitly without guessing."
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Question: {question}\n\nExcerpts:\n{context}",
                        },
                    ],
                },
            )
            resp.raise_for_status()
            answer = resp.json()["choices"][0]["message"]["content"].strip()
        finally:
            if own:
                http.close()
    else:
        lead = citations[0]
        answer = (
            f"From {Path(lead['path']).name} ({lead['locator']}): {lead['excerpt']}"
        )

    return {
        "question": question,
        "grounded": True,
        "answer": answer,
        "citations": citations,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    ing = sub.add_parser("ingest", help="Incrementally index a private local folder")
    ing.add_argument("folder", type=Path)
    ing.add_argument("--db", type=Path, default=default_kb_path())
    ing.add_argument("--embedder", default="auto", choices=("auto", "local", "mlx"))
    ing.add_argument("--no-audio", action="store_true")

    ask = sub.add_parser("ask", help="Run a grounded local Q&A query with citations")
    ask.add_argument("question")
    ask.add_argument("--db", type=Path, default=default_kb_path())
    ask.add_argument("--limit", type=int, default=4)
    ask.add_argument("--mlx-url", help="Optional loopback MLX server URL for synthesis")

    args = parser.parse_args(argv)
    if args.command == "ingest":
        res = ingest_directory(
            args.folder,
            db_path=args.db,
            embedder_kind=args.embedder,
            include_audio=not args.no_audio,
        )
    elif args.command == "ask":
        cfg = LoopbackMLXConfig(base_url=args.mlx_url) if args.mlx_url else None
        res = answer_question(
            args.question, db_path=args.db, limit=args.limit, llm_config=cfg
        )
    else:
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
