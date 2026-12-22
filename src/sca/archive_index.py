"""Local hybrid archive search and cross-meeting retrieval (#223).

Indexes saved agendas, minutes, overviews, weekly filings, and optional local
PDF packets into an out-of-repo SQLite store combining FTS5 BM25 with L2-
normalized dense vector embeddings (local MLX when installed, or deterministic
zero-dependency feature-hashed vectors otherwise).

Research-only until Phase 5/6 feature switches are enabled. Every retrieved
passage carries its official filing metadata and explicit coverage gaps.
"""

from __future__ import annotations

import argparse
import array
import hashlib
import importlib
import json
import logging
import math
import os
import re
import sqlite3
import sys
import time
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from itertools import pairwise
from pathlib import Path

import pdfplumber

from sca import budgets, developments, panel, topics
from sca.summaries import meeting_id as weekly_meeting_id

DEFAULT_MLX_MODEL = "mlx-community/all-MiniLM-L6-v2-4bit"
LOCAL_DIM = 256
RRF_K = 60

_WORD_RE = re.compile(r"[a-z0-9$]+(?:[-/.][a-z0-9]+)*")
_FY_RE = re.compile(
    r"\bFY\s*(?:20)?(\d{2})(?:\s*[-/]\s*(?:20)?(\d{2}))?\b", re.IGNORECASE
)
_FY_WORDS_RE = re.compile(
    r"\bfiscal\s+year\s+(20\d{2})(?:\s*[-/]\s*(20\d{2}))?\b", re.IGNORECASE
)
_TOWNS = (
    "Charlestown",
    "Exeter",
    "Hopkinton",
    "Narragansett",
    "New Shoreham",
    "North Kingstown",
    "Richmond",
    "South Kingstown",
    "Westerly",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    doc_key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    town TEXT NOT NULL,
    body TEXT NOT NULL,
    date TEXT NOT NULL,
    time TEXT NOT NULL,
    meeting_id TEXT NOT NULL,
    source_url TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    chunk_count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_key TEXT NOT NULL REFERENCES documents(doc_key) ON DELETE CASCADE,
    ref TEXT NOT NULL,
    text TEXT NOT NULL,
    app_ids_json TEXT NOT NULL,
    fiscal_years_json TEXT NOT NULL,
    embedding BLOB NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chunks_doc_key ON chunks(doc_key);
CREATE INDEX IF NOT EXISTS idx_documents_town ON documents(town);
CREATE INDEX IF NOT EXISTS idx_documents_date ON documents(date);
CREATE INDEX IF NOT EXISTS idx_documents_kind ON documents(kind);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text,
    body,
    town,
    ref,
    tokenize='porter unicode61'
);
"""


def default_db_path() -> Path:
    """Default local SQLite index path strictly outside the git checkout."""
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return base / "southcounty-agenda" / "archive.sqlite"


def _infer_town(body: str, explicit: str | None = None) -> str:
    if explicit:
        return explicit
    lowered = (body or "").casefold()
    for town in _TOWNS:
        if town.casefold() in lowered:
            return town
    if "block island" in lowered:
        return "New Shoreham"
    if "chariho" in lowered:
        return "Charlestown"
    return "Unknown"


def extract_app_ids(text: str) -> list[str]:
    """Return sorted unique canonical development application IDs found in text."""
    found: set[str] = set()
    for match in developments.APP_ID.finditer(text or ""):
        normalized = developments.normalize_id(match.group(0))
        if normalized:
            found.add(normalized)
    return sorted(found)


def extract_fiscal_years(text: str) -> list[str]:
    """Return sorted unique FY20XX tags referenced in text."""
    years: set[str] = set()
    for match in _FY_RE.finditer(text or ""):
        years.add(f"FY20{match.group(1)}")
        if match.group(2):
            years.add(f"FY20{match.group(2)}")
    for match in _FY_WORDS_RE.finditer(text or ""):
        years.add(f"FY{match.group(1)}")
        if match.group(2):
            years.add(f"FY{match.group(2)}")
    return sorted(y for y in years if budgets.FISCAL_YEAR.fullmatch(y))


def _pack_vector(values: list[float]) -> bytes:
    buf = array.array("f", values)
    return buf.tobytes()


def _unpack_vector(blob: bytes) -> array.array:
    buf = array.array("f")
    buf.frombytes(blob)
    return buf


def _dot(a: array.array, b: array.array) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))


class LocalEmbedder:
    """Zero-dependency deterministic L2-normalized dense embeddings (words + char 3-grams)."""

    name = f"local-hash-v1:{LOCAL_DIM}"
    dim = LOCAL_DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dim
            tokens = _WORD_RE.findall((text or "").lower())
            for token in tokens:
                self._add_feature(vec, f"w:{token}", 2.0)
                if len(token) >= 4:
                    padded = f"<{token}>"
                    for i in range(len(padded) - 2):
                        self._add_feature(vec, f"c:{padded[i : i + 3]}", 0.5)
            norm = math.sqrt(sum(v * v for v in vec))
            if norm > 0:
                vec = [v / norm for v in vec]
            vectors.append(vec)
        return vectors

    def _add_feature(self, vec: list[float], feature: str, weight: float) -> None:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "little") % self.dim
        sign = 1.0 if (digest[4] & 1) else -1.0
        vec[bucket] += sign * weight


class MLXEmbedder:
    """Optional Apple Silicon GPU embedder backed by `mlx_embeddings`."""

    def __init__(self, model_name: str = DEFAULT_MLX_MODEL):
        try:
            mod = importlib.import_module("mlx_embeddings")
        except ImportError as exc:
            raise ValueError(
                "mlx-embeddings is not installed; install it or use --embedder local"
            ) from exc
        self._model_name = model_name
        self._model, self._tokenizer = mod.load(model_name)
        self._generate = mod.generate
        self.name = f"mlx:{model_name}"
        probe = self.embed(["probe"])[0]
        self.dim = len(probe)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        output = self._generate(self._model, self._tokenizer, texts=texts)
        embeds = getattr(output, "text_embeds", output)
        rows = embeds.tolist() if hasattr(embeds, "tolist") else list(embeds)
        normalized: list[list[float]] = []
        for row in rows:
            vals = [float(x) for x in row]
            norm = math.sqrt(sum(v * v for v in vals))
            normalized.append([v / norm for v in vals] if norm > 0 else vals)
        return normalized


def mlx_embeddings_available() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        importlib.import_module("mlx_embeddings")
    except ImportError:
        return False
    return True


def make_embedder(kind: str = "auto", *, model: str = DEFAULT_MLX_MODEL):
    chosen = (kind or "auto").strip().lower()
    if chosen == "auto":
        chosen = "mlx" if mlx_embeddings_available() else "local"
    if chosen == "local":
        return LocalEmbedder()
    if chosen == "mlx":
        return MLXEmbedder(model)
    raise ValueError(f"Unknown embedder {kind!r}; expected 'auto', 'local', or 'mlx'")


@dataclass(frozen=True)
class SourceDocument:
    doc_key: str
    kind: str  # agenda | minutes | overview | weekly | packet
    town: str
    body: str
    date: str
    time: str
    meeting_id: str
    source_url: str
    sha256: str
    tags: tuple[str, ...]
    chunks: tuple[tuple[str, str], ...]  # (ref, text)


def _chunk_plain_text(text: str, *, max_chars: int = 900) -> list[tuple[str, str]]:
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text or "") if p.strip()]
    if not paragraphs:
        lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
        paragraphs = lines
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


def _load_json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def collect_sources(
    *,
    pilot_root: Path = Path("pilot"),
    data_root: Path = Path("data"),
    packets_dir: Path | None = None,
) -> list[SourceDocument]:
    """Collect indexable official documents from pilot/, data/, and optional packets."""
    docs: list[SourceDocument] = []
    seen_agenda_ids: set[str] = set()

    # 1. Council & board extracted agendas (pilot/state.json + pilot/text/<sha256>.json)
    state = _load_json(pilot_root / "state.json", {"documents": {}})
    for doc in state.get("documents", {}).values():
        sha = doc.get("sha256")
        if not sha:
            continue
        text_path = pilot_root / "text" / f"{sha}.json"
        if not text_path.exists():
            continue
        extracted = _load_json(text_path, {})
        items = [
            s.strip()
            for s in extracted.get("items", [])
            if isinstance(s, str) and s.strip()
        ]
        if items:
            chunks = [(f"item {i}", item) for i, item in enumerate(items, start=1)]
        else:
            chunks = _chunk_plain_text(extracted.get("text", ""))
        if not chunks:
            continue
        subj = panel.subject(doc)
        mid = subj.get("meeting_id") or ""
        if mid:
            seen_agenda_ids.add(mid)
        tags = tuple(doc.get("preview", {}).get("tags", []) or ())
        source_url = doc.get("state", {}).get("source") or doc.get("url") or ""
        docs.append(
            SourceDocument(
                doc_key=f"agenda:{mid or sha[:12]}",
                kind="agenda",
                town=_infer_town(doc.get("body", ""), doc.get("town")),
                body=doc.get("body") or "",
                date=doc.get("date") or "",
                time=doc.get("time") or subj.get("clock") or "",
                meeting_id=mid,
                source_url=source_url,
                sha256=sha,
                tags=tags,
                chunks=tuple(chunks),
            )
        )

    # 2. Council minutes (pilot/minutes/*.json)
    minutes_dir = pilot_root / "minutes"
    if minutes_dir.exists():
        for path in sorted(minutes_dir.glob("*.json")):
            entry = _load_json(path, {})
            src = entry.get("source") or {}
            passages = [
                p.strip()
                for p in src.get("passages", [])
                if isinstance(p, str) and p.strip()
            ]
            if not passages:
                continue
            mid = str(src.get("meeting_id") or path.stem)
            body = src.get("body") or ""
            label_prefix = "draft passage" if src.get("draft") else "passage"
            docs.append(
                SourceDocument(
                    doc_key=f"minutes:{path.stem}",
                    kind="minutes",
                    town=_infer_town(body, src.get("town")),
                    body=body,
                    date=src.get("date") or "",
                    time=src.get("time") or "",
                    meeting_id=mid,
                    source_url=src.get("url") or "",
                    sha256=entry.get("sha256")
                    or hashlib.sha256(path.read_bytes()).hexdigest(),
                    tags=(),
                    chunks=tuple(
                        (f"{label_prefix} {i}", passage)
                        for i, passage in enumerate(passages)
                    ),
                )
            )

    # 3. Town written meeting overviews (pilot/overviews.json)
    overviews = _load_json(pilot_root / "overviews.json", {})
    if isinstance(overviews, dict):
        for filing, entry in sorted(overviews.items()):
            src = entry.get("source") or {}
            passages = [
                p.strip()
                for p in src.get("passages", [])
                if isinstance(p, str) and p.strip()
            ]
            if not passages:
                continue
            body = src.get("body") or ""
            docs.append(
                SourceDocument(
                    doc_key=f"overview:{filing}",
                    kind="overview",
                    town=_infer_town(body, src.get("town")),
                    body=body,
                    date=src.get("date") or "",
                    time=src.get("time") or "",
                    meeting_id=str(src.get("meeting_id") or filing),
                    source_url=src.get("url") or "",
                    sha256=entry.get("sha256")
                    or hashlib.sha256(
                        json.dumps(src, sort_keys=True).encode()
                    ).hexdigest(),
                    tags=(),
                    chunks=tuple(
                        (f"paragraph {i}", passage)
                        for i, passage in enumerate(passages)
                    ),
                )
            )

    # 4. Nine-town weekly filings (data/YYYY-MM-DD/meetings.json)
    weekly_seen: set[str] = set()
    for path in sorted(data_root.glob("????-??-??/meetings.json")):
        for row in _load_json(path, []):
            text = (row.get("agenda_text") or "").strip()
            if not text or row.get("cancelled"):
                continue
            source = row.get("source") or ""
            try:
                mid = weekly_meeting_id(source)
            except (KeyError, IndexError):
                mid = hashlib.sha256(source.encode()).hexdigest()[:12]
            if mid in seen_agenda_ids or mid in weekly_seen:
                continue
            weekly_seen.add(mid)
            chunks = _chunk_plain_text(text)
            if not chunks:
                continue
            sha = hashlib.sha256(
                json.dumps(
                    [row.get("body"), row.get("date"), row.get("time"), text],
                    ensure_ascii=False,
                ).encode()
            ).hexdigest()
            docs.append(
                SourceDocument(
                    doc_key=f"weekly:{mid}",
                    kind="weekly",
                    town=_infer_town(row.get("body", ""), row.get("town")),
                    body=row.get("body") or "",
                    date=row.get("date") or "",
                    time=row.get("time") or "",
                    meeting_id=mid,
                    source_url=source or row.get("agenda_url") or "",
                    sha256=sha,
                    tags=(),
                    chunks=tuple(chunks),
                )
            )

    # 5. Optional local PDF packets directory (kept outside git)
    if packets_dir and packets_dir.exists():
        for pdf_path in sorted(packets_dir.rglob("*.pdf")):
            raw = pdf_path.read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            page_chunks: list[tuple[str, str]] = []
            try:
                with pdfplumber.open(BytesIO(raw)) as pdf_doc:
                    for page in pdf_doc.pages:
                        txt = (page.extract_text() or "").strip()
                        if txt:
                            page_chunks.append((f"page {page.page_number}", txt))
                        page.close()
            except Exception as exc:  # noqa: BLE001 - skip damaged optional local PDFs
                logging.getLogger(__name__).warning(
                    "Skipping unreadable local packet %s: %s", pdf_path, exc
                )
                continue
            if not page_chunks:
                continue
            rel = pdf_path.relative_to(packets_dir).as_posix()
            docs.append(
                SourceDocument(
                    doc_key=f"packet:{rel}",
                    kind="packet",
                    town=_infer_town(rel),
                    body=pdf_path.stem.replace("_", " ").replace("-", " "),
                    date="",
                    time="",
                    meeting_id="",
                    source_url=str(pdf_path.resolve()),
                    sha256=sha,
                    tags=(),
                    chunks=tuple(page_chunks),
                )
            )

    return docs


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(_SCHEMA)
    return conn


def _delete_document(conn: sqlite3.Connection, doc_key: str) -> None:
    rows = conn.execute(
        "SELECT id FROM chunks WHERE doc_key = ?",
        (doc_key,),
    ).fetchall()
    for row in rows:
        conn.execute("DELETE FROM chunks_fts WHERE rowid = ?", (row["id"],))
    conn.execute("DELETE FROM chunks WHERE doc_key = ?", (doc_key,))
    conn.execute("DELETE FROM documents WHERE doc_key = ?", (doc_key,))


def _insert_document(
    conn: sqlite3.Connection, doc: SourceDocument, vectors: list[list[float]]
) -> None:
    conn.execute(
        """
        INSERT INTO documents
            (doc_key, kind, town, body, date, time, meeting_id, source_url, sha256, tags_json, chunk_count)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            doc.doc_key,
            doc.kind,
            doc.town,
            doc.body,
            doc.date,
            doc.time,
            doc.meeting_id,
            doc.source_url,
            doc.sha256,
            json.dumps(list(doc.tags)),
            len(doc.chunks),
        ),
    )
    for (ref, text), vec in zip(doc.chunks, vectors, strict=True):
        cur = conn.execute(
            """
            INSERT INTO chunks (doc_key, ref, text, app_ids_json, fiscal_years_json, embedding)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                doc.doc_key,
                ref,
                text,
                json.dumps(extract_app_ids(text)),
                json.dumps(extract_fiscal_years(text)),
                _pack_vector(vec),
            ),
        )
        conn.execute(
            "INSERT INTO chunks_fts(rowid, text, body, town, ref) VALUES (?, ?, ?, ?, ?)",
            (cur.lastrowid, text, doc.body, doc.town, ref),
        )


def sync_index(
    *,
    db_path: Path | None = None,
    pilot_root: Path = Path("pilot"),
    data_root: Path = Path("data"),
    packets_dir: Path | None = None,
    embedder_kind: str = "auto",
    embedder=None,
) -> dict:
    """Incrementally update the local SQLite hybrid index and verify integrity."""
    t0 = time.perf_counter()
    target = db_path or default_db_path()
    emb = embedder or make_embedder(embedder_kind)
    sources = collect_sources(
        pilot_root=pilot_root, data_root=data_root, packets_dir=packets_dir
    )
    by_key = {doc.doc_key: doc for doc in sources}

    added = updated = skipped = removed = 0
    with _connect(target) as conn:
        prev_embedder = conn.execute(
            "SELECT value FROM meta WHERE key = 'embedder'"
        ).fetchone()
        full_rebuild = prev_embedder is None or prev_embedder["value"] != emb.name

        existing = {
            row["doc_key"]: row["sha256"]
            for row in conn.execute("SELECT doc_key, sha256 FROM documents").fetchall()
        }

        # Prune withdrawn/removed filings.
        for key in set(existing) - set(by_key):
            _delete_document(conn, key)
            removed += 1

        # Add new or revised filings (or re-embed all on embedder change).
        for key, doc in by_key.items():
            old_sha = existing.get(key)
            if not full_rebuild and old_sha == doc.sha256:
                skipped += 1
                continue
            if old_sha is not None:
                _delete_document(conn, key)
                updated += 1
            else:
                added += 1
            vectors = emb.embed([text for _, text in doc.chunks])
            _insert_document(conn, doc, vectors)

        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('embedder', ?)",
            (emb.name,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('dim', ?)",
            (str(emb.dim),),
        )
        conn.commit()

    integrity = verify_index(target)
    return {
        "db_path": str(target),
        "embedder": emb.name,
        "dim": emb.dim,
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "removed": removed,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        "integrity": integrity,
    }


def verify_index(db_path: Path | None = None) -> dict:
    """Smoke-check index integrity: FTS5 sync, zero orphans, and valid vectors."""
    target = db_path or default_db_path()
    if not target.exists():
        raise ValueError(f"Archive index does not exist at {target}")
    with _connect(target) as conn:
        meta = {
            row["key"]: row["value"]
            for row in conn.execute("SELECT key, value FROM meta").fetchall()
        }
        dim = int(meta.get("dim", "0"))
        doc_count = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        chunk_count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        fts_count = conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0]
        orphans = conn.execute(
            "SELECT COUNT(*) FROM chunks WHERE doc_key NOT IN (SELECT doc_key FROM documents)"
        ).fetchone()[0]
        bad_vecs = conn.execute(
            "SELECT COUNT(*) FROM chunks WHERE LENGTH(embedding) != ?",
            (dim * 4,),
        ).fetchone()[0]
    if orphans:
        raise ValueError(f"Archive index has {orphans} orphaned chunk(s)")
    if fts_count != chunk_count:
        raise ValueError(f"FTS5 out of sync ({fts_count} vs {chunk_count} chunks)")
    if bad_vecs:
        raise ValueError(f"Archive index has {bad_vecs} vector(s) with unexpected size")
    return {
        "ok": True,
        "embedder": meta.get("embedder"),
        "dim": dim,
        "documents": doc_count,
        "chunks": chunk_count,
    }


def _fts_query(raw: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9]+", raw or "")
    return " OR ".join(f'"{t}"' for t in tokens[:12])


def search(
    query: str,
    *,
    db_path: Path | None = None,
    town: str | None = None,
    body: str | None = None,
    kind: str | None = None,
    limit: int = 10,
    embedder=None,
) -> list[dict]:
    """Hybrid BM25 (FTS5) + cosine vector search fused via Reciprocal Rank Fusion."""
    target = db_path or default_db_path()
    if not target.exists():
        raise ValueError(f"Archive index not found at {target}; run `index` first")
    if not query or not query.strip():
        return []

    filters = []
    params: list[object] = []
    if town:
        filters.append("LOWER(d.town) = LOWER(?)")
        params.append(town.strip())
    if body:
        filters.append("LOWER(d.body) LIKE LOWER(?)")
        params.append(f"%{body.strip()}%")
    if kind:
        filters.append("d.kind = ?")
        params.append(kind.strip().lower())
    where = (" AND " + " AND ".join(filters)) if filters else ""

    with _connect(target) as conn:
        meta = {
            row["key"]: row["value"]
            for row in conn.execute("SELECT key, value FROM meta").fetchall()
        }
        stored_name = meta.get("embedder", LocalEmbedder.name)
        if embedder is not None:
            emb = embedder
        elif stored_name.startswith("mlx:"):
            emb = MLXEmbedder(stored_name.removeprefix("mlx:"))
        else:
            emb = LocalEmbedder()

        # 1. BM25 ranking via FTS5
        fts_ranks: dict[int, int] = {}
        fts_expr = _fts_query(query)
        if fts_expr:
            sql = f"""
                SELECT c.id
                FROM chunks_fts f
                JOIN chunks c ON c.id = f.rowid
                JOIN documents d ON d.doc_key = c.doc_key
                WHERE chunks_fts MATCH ? {where}
                ORDER BY bm25(chunks_fts)
                LIMIT ?
            """
            rows = conn.execute(sql, [fts_expr, *params, max(limit * 4, 40)]).fetchall()
            fts_ranks = {row["id"]: rank for rank, row in enumerate(rows, start=1)}

        # 2. Dense vector cosine similarity ranking
        qvec = array.array("f", emb.embed([query])[0])
        sql_all = f"""
            SELECT c.id, c.doc_key, c.ref, c.text, c.app_ids_json, c.fiscal_years_json,
                   c.embedding, d.kind, d.town, d.body, d.date, d.time, d.meeting_id,
                   d.source_url, d.sha256, d.tags_json
            FROM chunks c
            JOIN documents d ON d.doc_key = c.doc_key
            WHERE 1=1 {where}
        """
        candidates = conn.execute(sql_all, params).fetchall()

    vec_scored: list[tuple[float, int]] = []
    by_id: dict[int, sqlite3.Row] = {}
    for row in candidates:
        cid = row["id"]
        by_id[cid] = row
        sim = _dot(qvec, _unpack_vector(row["embedding"]))
        if sim > 0.0:
            vec_scored.append((sim, cid))
    vec_scored.sort(reverse=True)
    vec_ranks = {
        cid: rank
        for rank, (_, cid) in enumerate(vec_scored[: max(limit * 4, 40)], start=1)
    }
    vec_sims = {cid: sim for sim, cid in vec_scored}

    # 3. Reciprocal Rank Fusion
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
                "kind": row["kind"],
                "town": row["town"],
                "body": row["body"],
                "date": row["date"],
                "time": row["time"],
                "meeting_id": row["meeting_id"],
                "source_url": row["source_url"],
                "sha256": row["sha256"],
                "ref": row["ref"],
                "tags": json.loads(row["tags_json"]),
                "app_ids": json.loads(row["app_ids_json"]),
                "fiscal_years": json.loads(row["fiscal_years_json"]),
                "excerpt": row["text"],
            }
        )
    return hits


def _date_gaps(
    dates: list[str], *, threshold_days: int = developments.LONG_GAP_DAYS
) -> list[str]:
    parsed = sorted({date.fromisoformat(d[:10]) for d in dates if len(d) >= 10})
    gaps: list[str] = []
    for earlier, later in pairwise(parsed):
        delta = (later - earlier).days
        if delta > threshold_days:
            gaps.append(
                f"{delta}-day gap between {earlier.isoformat()} and {later.isoformat()}"
            )
    return gaps


def retrieve_development(
    app_id: str, *, db_path: Path | None = None, town: str | None = None
) -> dict:
    """Retrieve cited cross-meeting history strictly by normalized application ID (#40)."""
    canonical = developments.normalize_id(app_id)
    if not canonical:
        raise ValueError(f"Unrecognized development application ID: {app_id!r}")
    target = db_path or default_db_path()
    if not target.exists():
        raise ValueError(f"Archive index not found at {target}; run `index` first")

    params: list[object] = [f'%"{canonical}"%']
    town_filter = ""
    if town:
        town_filter = " AND LOWER(d.town) = LOWER(?)"
        params.append(town.strip())

    with _connect(target) as conn:
        rows = conn.execute(
            f"""
            SELECT c.ref, c.text, d.kind, d.town, d.body, d.date, d.time,
                   d.meeting_id, d.source_url, d.sha256
            FROM chunks c
            JOIN documents d ON d.doc_key = c.doc_key
            WHERE c.app_ids_json LIKE ? {town_filter}
            ORDER BY d.date ASC, d.kind ASC, c.id ASC
            """,
            params,
        ).fetchall()

    appearances = [dict(row) for row in rows]
    gaps: list[str] = []
    if not appearances:
        gaps.append(f"No indexed filings mention {canonical}.")
    else:
        gaps.extend(_date_gaps([a["date"] for a in appearances]))
        if not any(a["kind"] == "minutes" for a in appearances):
            gaps.append("No council/board minutes indexed yet for this application.")
    return {
        "application_id": canonical,
        "town_filter": town,
        "count": len(appearances),
        "appearances": appearances,
        "gaps": gaps,
    }


def retrieve_budget(
    fiscal_year: str, *, db_path: Path | None = None, town: str | None = None
) -> dict:
    """Retrieve cited budget appearances by fiscal year (#41), separating proposals from minutes."""
    fy = fiscal_year.strip().upper()
    if not budgets.FISCAL_YEAR.fullmatch(fy):
        raise ValueError(f"Expected fiscal year like 'FY2027', got {fiscal_year!r}")
    target = db_path or default_db_path()
    if not target.exists():
        raise ValueError(f"Archive index not found at {target}; run `index` first")

    params: list[object] = [f'%"{fy}"%']
    town_filter = ""
    if town:
        town_filter = " AND LOWER(d.town) = LOWER(?)"
        params.append(town.strip())

    with _connect(target) as conn:
        rows = conn.execute(
            f"""
            SELECT c.ref, c.text, d.kind, d.town, d.body, d.date, d.time,
                   d.meeting_id, d.source_url, d.sha256
            FROM chunks c
            JOIN documents d ON d.doc_key = c.doc_key
            WHERE c.fiscal_years_json LIKE ? {town_filter}
            ORDER BY d.date ASC, d.town ASC, c.id ASC
            """,
            params,
        ).fetchall()

    records = [
        {
            **dict(row),
            "record_status": "minutes_outcome"
            if row["kind"] == "minutes"
            else "agenda_or_proposal",
        }
        for row in rows
    ]
    gaps: list[str] = []
    if not records:
        gaps.append(f"No indexed filings reference {fy}.")
    else:
        if not any(r["record_status"] == "minutes_outcome" for r in records):
            gaps.append(f"No minutes/adopted outcomes indexed yet for {fy}.")
        gaps.extend(_date_gaps([r["date"] for r in records]))
    return {
        "fiscal_year": fy,
        "town_filter": town,
        "count": len(records),
        "records": records,
        "gaps": gaps,
    }


def retrieve_topic(
    tag: str,
    *,
    db_path: Path | None = None,
    town: str | None = None,
    limit: int = 20,
) -> dict:
    """Retrieve cited cross-meeting history for a topic tag (#39) with month-coverage gaps."""
    cleaned = tag.strip().lower()
    if not cleaned:
        raise ValueError("Topic tag must be non-empty")
    target = db_path or default_db_path()
    if not target.exists():
        raise ValueError(f"Archive index not found at {target}; run `index` first")

    params: list[object] = [f'%"{cleaned}"%']
    town_filter = ""
    if town:
        town_filter = " AND LOWER(d.town) = LOWER(?)"
        params.append(town.strip())

    with _connect(target) as conn:
        tagged_rows = conn.execute(
            f"""
            SELECT c.ref, c.text, d.kind, d.town, d.body, d.date, d.time,
                   d.meeting_id, d.source_url, d.sha256
            FROM chunks c
            JOIN documents d ON d.doc_key = c.doc_key
            WHERE d.tags_json LIKE ? {town_filter}
            ORDER BY d.date DESC, c.id ASC
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()

    records = [dict(row) for row in tagged_rows]
    # Supplement with hybrid search when tagged history is sparse (research-only).
    if len(records) < limit:
        seen_keys = {(r["sha256"], r["ref"]) for r in records}
        label_query = topics.label(cleaned)
        for hit in search(
            f"{cleaned} {label_query}", db_path=target, town=town, limit=limit
        ):
            sig = (hit["sha256"], hit["ref"])
            if sig not in seen_keys:
                seen_keys.add(sig)
                records.append(
                    {
                        "ref": hit["ref"],
                        "text": hit["excerpt"],
                        "kind": hit["kind"],
                        "town": hit["town"],
                        "body": hit["body"],
                        "date": hit["date"],
                        "time": hit["time"],
                        "meeting_id": hit["meeting_id"],
                        "source_url": hit["source_url"],
                        "sha256": hit["sha256"],
                    }
                )
            if len(records) >= limit:
                break

    months = sorted({r["date"][:7] for r in records if len(r.get("date", "")) >= 7})
    gaps: list[str] = []
    if len(months) < topics.MIN_MONTHS:
        gaps.append(
            f"Only {len(months)} calendar month(s) indexed (Phase 6 topic pages require at least {topics.MIN_MONTHS})."
        )
    if not tagged_rows:
        gaps.append(f"No reviewed council previews explicitly tagged {cleaned!r} yet.")
    return {
        "topic": cleaned,
        "label": topics.label(cleaned),
        "town_filter": town,
        "months": months,
        "count": len(records),
        "records": records,
        "gaps": gaps,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    idx = sub.add_parser("index", help="Incrementally index local archive filings")
    idx.add_argument("--db", type=Path, default=default_db_path())
    idx.add_argument("--pilot", type=Path, default=Path("pilot"))
    idx.add_argument("--data", type=Path, default=Path("data"))
    idx.add_argument("--packets", type=Path)
    idx.add_argument("--embedder", default="auto", choices=("auto", "local", "mlx"))

    ver = sub.add_parser("verify", help="Verify local archive index integrity")
    ver.add_argument("--db", type=Path, default=default_db_path())

    srch = sub.add_parser("search", help="Hybrid BM25 + vector search over archive")
    srch.add_argument("query")
    srch.add_argument("--db", type=Path, default=default_db_path())
    srch.add_argument("--town")
    srch.add_argument("--body")
    srch.add_argument(
        "--kind", choices=("agenda", "minutes", "overview", "weekly", "packet")
    )
    srch.add_argument("--limit", type=int, default=10)

    dev = sub.add_parser("development", help="Cited history by application ID (#40)")
    dev.add_argument("app_id")
    dev.add_argument("--db", type=Path, default=default_db_path())
    dev.add_argument("--town")

    bud = sub.add_parser("budget", help="Cited history by fiscal year (#41)")
    bud.add_argument("fiscal_year")
    bud.add_argument("--db", type=Path, default=default_db_path())
    bud.add_argument("--town")

    top = sub.add_parser("topic", help="Cited history by topic tag (#39)")
    top.add_argument("tag")
    top.add_argument("--db", type=Path, default=default_db_path())
    top.add_argument("--town")
    top.add_argument("--limit", type=int, default=20)

    args = parser.parse_args(argv)
    if args.command == "index":
        result = sync_index(
            db_path=args.db,
            pilot_root=args.pilot,
            data_root=args.data,
            packets_dir=args.packets,
            embedder_kind=args.embedder,
        )
    elif args.command == "verify":
        result = verify_index(args.db)
    elif args.command == "search":
        result = search(
            args.query,
            db_path=args.db,
            town=args.town,
            body=args.body,
            kind=args.kind,
            limit=args.limit,
        )
    elif args.command == "development":
        result = retrieve_development(args.app_id, db_path=args.db, town=args.town)
    elif args.command == "budget":
        result = retrieve_budget(args.fiscal_year, db_path=args.db, town=args.town)
    elif args.command == "topic":
        result = retrieve_topic(
            args.tag, db_path=args.db, town=args.town, limit=args.limit
        )
    else:
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
