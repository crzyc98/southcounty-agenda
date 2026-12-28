"""Private North Kingstown search preview. Never deploy with the weekly site."""

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server

from jinja2 import Environment, FileSystemLoader

from sca.backfill import ROOT

template = Environment(
    loader=FileSystemLoader(Path(__file__).parent), autoescape=True
).get_template("history_search.html")


def search(params, root=ROOT):
    manifest = json.loads((root / "manifest.json").read_text())
    saved = [r for r in manifest["documents"] if r["status"] == "saved"]
    current = {(r["meeting"], r["kind"], r["sha256"], r["version"]): r for r in saved}
    town = "North Kingstown"
    terms = re.findall(r"\w+", params.get("q", "")[:120])
    searchable = "SELECT citation FROM pages WHERE method IN ('native','docx')"
    sql = searchable
    args = []
    if terms:
        sql += " AND pages MATCH ?"
        args.append(" AND ".join(f'"{word}"' for word in terms))
    results = []
    indexed = set()
    with closing(
        sqlite3.connect(
            (root / "pages.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        for (raw,) in db.execute(searchable):
            page = json.loads(raw)
            indexed.add(
                (page["meeting"], page["kind"], page["sha256"], page["version"])
            )
        for (citation,) in db.execute(sql + " ORDER BY rank,rowid", args):
            c = json.loads(citation)
            row = current.get((c["meeting"], c["kind"], c["sha256"], c["version"]))
            if params.get("town") and params["town"] != town:
                continue
            if (
                not row
                or row["url"] != c["url"]
                or not row["url"].startswith(
                    "https://www.northkingstownri.gov/AgendaCenter/"
                )
            ):
                continue
            if any(
                params.get(k) and params[k] != row[k] for k in ("board", "kind", "date")
            ):
                continue
            results.append({**row, "page": c["page"]})
    if not terms:
        results.sort(key=lambda row: row["date"], reverse=True)
    return template.render(
        town=town,
        missing=len(current.keys() - indexed)
        + sum(r["status"] != "saved" for r in manifest["documents"]),
        params=params,
        results=results,
        manifest=manifest,
        boards=sorted({r["board"] for r in saved}),
    )


def app(environ, start_response):
    if environ.get("HTTP_HOST") not in {"127.0.0.1:8765", "localhost:8765"}:
        start_response("403 Forbidden", [])
        return [b"Local preview only"]
    params = {k: v[0] for k, v in parse_qs(environ["QUERY_STRING"]).items()}
    start_response(
        "200 OK",
        [
            ("Content-Type", "text/html; charset=utf-8"),
            ("Cache-Control", "no-store"),
            (
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'",
            ),
            ("Referrer-Policy", "no-referrer"),
        ],
    )
    return [search(params).encode()]


if __name__ == "__main__":
    with make_server("127.0.0.1", 8765, app) as server:
        server.serve_forever()
