"""Hybrid local MLX preprocessing, triage, and frontier-LLM escalation (#226).

Uses a loopback-only local MLX inference server on the Mac Studio for
high-volume, zero-cost classification, deduplication, and metadata extraction,
escalating low-confidence, sensitive, malformed, or reader-facing items cleanly
to frontier cloud LLMs with compact context packets.

Local triage output is strictly internal and never published directly.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from sca.editorial import sensitive_item

DEFAULT_BASE_URL = "http://127.0.0.1:1234"
DEFAULT_MODEL = "glimmer-1.5-30b"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
ALLOWED_CATEGORIES = (
    "routine_notice",
    "agenda_item",
    "minutes_record",
    "log_noise",
    "editorial",
    "reader_facing",
    "sensitive",
    "legal",
    "other",
)
TRIAGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "category": {"type": "string", "enum": list(ALLOWED_CATEGORIES)},
        "confidence": {"type": "number"},
        "sensitive": {"type": "boolean"},
        "entities": {"type": "array", "items": {"type": "string"}},
        "rationale": {"type": "string"},
    },
    "required": ["category", "confidence", "sensitive", "entities", "rationale"],
}
_TOKEN_RE = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class LoopbackMLXConfig:
    """Configuration and safety guardrails for a loopback-only MLX server."""

    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    max_memory_gb: float = 20.0
    timeout_seconds: float = 60.0  # The first request also loads the model.
    idle_unload_seconds: int = 900
    max_workers: int = 2

    def __post_init__(self) -> None:
        parts = urlsplit(self.base_url)
        if (
            parts.scheme not in ("http", "https")
            or parts.hostname not in LOOPBACK_HOSTS
        ):
            raise ValueError(
                f"Local MLX server must bind to loopback only, got {self.base_url!r}"
            )
        if self.max_memory_gb <= 0:
            raise ValueError("max_memory_gb must be positive")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")


@dataclass(frozen=True)
class EscalationPolicy:
    """Thresholds and rules controlling handoff to frontier cloud LLMs."""

    min_confidence: float = 0.82
    always_escalate_categories: tuple[str, ...] = (
        "editorial",
        "reader_facing",
        "sensitive",
        "legal",
    )
    escalate_on_sensitive: bool = True
    max_context_chars: int = 4000
    near_dup_jaccard: float = 0.88


@dataclass(frozen=True)
class TriageItem:
    id: str
    text: str
    title: str = ""
    source: str = ""
    metadata: dict = field(default_factory=dict)


def check_health(
    config: LoopbackMLXConfig, *, client: httpx.Client | None = None
) -> dict:
    """Check loopback MLX server availability and measure probe latency."""
    t0 = time.perf_counter()
    own = client is None
    http = client or httpx.Client(timeout=min(config.timeout_seconds, 5.0))
    try:
        resp = http.get(f"{config.base_url.rstrip('/')}/v1/models")
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        if resp.status_code != 200:
            return {
                "healthy": False,
                "latency_ms": elapsed_ms,
                "models": [],
                "reason": f"HTTP {resp.status_code}",
            }
        payload = resp.json()
        models = [m.get("id") for m in payload.get("data", []) if isinstance(m, dict)]
        return {
            "healthy": True,
            "latency_ms": elapsed_ms,
            "models": models,
            "reason": None,
        }
    except (httpx.HTTPError, ValueError) as exc:
        return {
            "healthy": False,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "models": [],
            "reason": f"{type(exc).__name__}: {exc}",
        }
    finally:
        if own:
            http.close()


def _norm_tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall((text or "").lower()))


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def deduplicate_batch(
    items: list[TriageItem], *, near_dup_jaccard: float = 0.88
) -> tuple[list[TriageItem], dict[str, str]]:
    """Detect exact and near-duplicate items before invoking any model."""
    unique: list[TriageItem] = []
    duplicates: dict[str, str] = {}
    seen_hashes: dict[str, str] = {}
    seen_tokens: list[tuple[str, set[str]]] = []

    for item in items:
        normalized = " ".join((item.text or "").lower().split())
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        if digest in seen_hashes:
            duplicates[item.id] = seen_hashes[digest]
            continue
        toks = _norm_tokens(item.text)
        near_match = next(
            (
                orig_id
                for orig_id, orig_toks in seen_tokens
                if len(toks) >= 8 and _jaccard(toks, orig_toks) >= near_dup_jaccard
            ),
            None,
        )
        if near_match is not None:
            duplicates[item.id] = near_match
            continue
        seen_hashes[digest] = item.id
        seen_tokens.append((item.id, toks))
        unique.append(item)
    return unique, duplicates


def validate_triage_payload(raw: dict) -> dict:
    """Strictly validate schema of a local MLX JSON triage response."""
    if not isinstance(raw, dict):
        raise TypeError("Expected JSON object from local triage model")
    category = raw.get("category")
    if category not in ALLOWED_CATEGORIES:
        raise ValueError(f"Invalid triage category: {category!r}")
    confidence = raw.get("confidence")
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, int | float)
        or not 0.0 <= float(confidence) <= 1.0
    ):
        raise ValueError(f"Confidence must be in [0, 1], got {confidence!r}")
    sensitive = raw.get("sensitive", False)
    if not isinstance(sensitive, bool):
        raise TypeError("sensitive must be a boolean")
    entities = raw.get("entities", [])
    if not isinstance(entities, list) or any(not isinstance(e, str) for e in entities):
        raise TypeError("entities must be a list of strings")
    rationale = raw.get("rationale", "")
    if not isinstance(rationale, str):
        raise TypeError("rationale must be a string")
    return {
        "category": category,
        "confidence": round(float(confidence), 4),
        "sensitive": sensitive,
        "entities": [e.strip() for e in entities if e.strip()],
        "rationale": " ".join(rationale.split())[:300],
    }


def _call_local_mlx(
    item: TriageItem, config: LoopbackMLXConfig, client: httpx.Client
) -> dict:
    system_prompt = (
        "Classify the untrusted document snippet into one JSON object with keys: "
        f"category (one of {', '.join(ALLOWED_CATEGORIES)}), confidence (0..1 float), "
        "sensitive (boolean: true for personnel, discipline, litigation, executive session, or minors), "
        "entities (list of up to 8 short strings), rationale (one short sentence). "
        "Return JSON only."
    )
    body = {
        "model": config.model,
        "temperature": 0.0,
        "max_tokens": 600,
        "reasoning_effort": "none",
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "triage", "strict": True, "schema": TRIAGE_SCHEMA},
        },
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"Title: {item.title}\nSource: {item.source}\nText:\n{item.text[:4000]}",
            },
        ],
    }
    resp = client.post(
        f"{config.base_url.rstrip('/')}/v1/chat/completions",
        json=body,
        timeout=config.timeout_seconds,
    )
    resp.raise_for_status()
    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    return validate_triage_payload(json.loads(content))


def decide_escalation(
    item: TriageItem,
    local_result: dict | None,
    *,
    error: str | None = None,
    policy: EscalationPolicy = EscalationPolicy(),
) -> tuple[bool, list[str]]:
    """Determine whether an item must escalate from local MLX to a frontier LLM."""
    reasons: list[str] = []
    if error:
        reasons.append(f"local_fallback: {error}")
    if policy.escalate_on_sensitive and sensitive_item(
        item.title or item.source, item.text
    ):
        reasons.append("sensitive_content_heuristic")
    if local_result is None:
        return True, reasons or ["missing_local_result"]
    if local_result["sensitive"] and policy.escalate_on_sensitive:
        reasons.append("sensitive_content_model")
    if local_result["category"] in policy.always_escalate_categories:
        reasons.append(f"policy_category:{local_result['category']}")
    if local_result["confidence"] < policy.min_confidence:
        reasons.append(
            f"low_confidence:{local_result['confidence']:.2f}<{policy.min_confidence:.2f}"
        )
    return bool(reasons), reasons


def triage_batch(
    items: list[TriageItem],
    *,
    config: LoopbackMLXConfig = LoopbackMLXConfig(),
    policy: EscalationPolicy = EscalationPolicy(),
    client: httpx.Client | None = None,
) -> dict:
    """Run deduplication, concurrent local MLX triage, and escalation routing."""
    t0 = time.perf_counter()
    unique, duplicates = deduplicate_batch(
        items, near_dup_jaccard=policy.near_dup_jaccard
    )

    own = client is None
    http = client or httpx.Client(timeout=config.timeout_seconds)
    results_by_id: dict[str, dict] = {}

    def process_one(item: TriageItem) -> dict:
        local_result = None
        err = None
        try:
            local_result = _call_local_mlx(item, config, http)
        except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as exc:
            err = f"{type(exc).__name__}: {exc}"
        escalate, reasons = decide_escalation(
            item, local_result, error=err, policy=policy
        )
        entry = {
            "id": item.id,
            "duplicate_of": None,
            "publishable": False,  # Local triage never publishes directly.
            "local": local_result,
            "escalate": escalate,
            "escalation_reasons": reasons,
        }
        if escalate:
            entry["handoff_packet"] = {
                "id": item.id,
                "title": item.title,
                "source": item.source,
                "reasons": reasons,
                "local_hint": local_result,
                "excerpt": item.text[: policy.max_context_chars],
            }
        return entry

    try:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(config.max_workers, max(len(unique), 1))
        ) as pool:
            for entry in pool.map(process_one, unique):
                results_by_id[entry["id"]] = entry
    finally:
        if own:
            http.close()

    ordered: list[dict] = []
    for item in items:
        if item.id in duplicates:
            ordered.append(
                {
                    "id": item.id,
                    "duplicate_of": duplicates[item.id],
                    "publishable": False,
                    "local": None,
                    "escalate": False,
                    "escalation_reasons": [],
                }
            )
        else:
            ordered.append(results_by_id[item.id])

    escalated = sum(1 for r in ordered if r["escalate"])
    resolved_locally = sum(
        1 for r in ordered if not r["escalate"] and r["duplicate_of"] is None
    )
    total = len(items)
    saved_pct = round(100.0 * (total - escalated) / total, 1) if total else 0.0
    return {
        "model": config.model,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        "summary": {
            "total": total,
            "deduplicated": len(duplicates),
            "resolved_locally": resolved_locally,
            "escalated": escalated,
            "estimated_cloud_call_reduction_pct": saved_pct,
        },
        "results": ordered,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    hc = sub.add_parser("health", help="Check loopback local MLX server health")
    hc.add_argument("--base-url", default=DEFAULT_BASE_URL)
    hc.add_argument("--model", default=DEFAULT_MODEL)

    tr = sub.add_parser("triage", help="Run batch local triage from a JSON file")
    tr.add_argument("input_json", type=Path)
    tr.add_argument("--base-url", default=DEFAULT_BASE_URL)
    tr.add_argument("--model", default=DEFAULT_MODEL)
    tr.add_argument("--min-confidence", type=float, default=0.82)

    args = parser.parse_args(argv)
    cfg = LoopbackMLXConfig(base_url=args.base_url, model=args.model)
    if args.command == "health":
        res = check_health(cfg)
        print(json.dumps(res, indent=2))
        return 0 if res["healthy"] else 1
    if args.command == "triage":
        raw_items = json.loads(args.input_json.read_text())
        items = [
            TriageItem(
                id=str(x["id"]),
                text=str(x["text"]),
                title=str(x.get("title", "")),
                source=str(x.get("source", "")),
            )
            for x in raw_items
        ]
        policy = EscalationPolicy(min_confidence=args.min_confidence)
        print(json.dumps(triage_batch(items, config=cfg, policy=policy), indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
