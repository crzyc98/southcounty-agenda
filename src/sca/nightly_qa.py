"""Parallel nightly full-site QA, visual diffing, and consolidated issue alerts (#225).

Builds the static site into a temporary directory and validates every generated
HTML page, JSON-LD block, RSS/XML feed, ICS calendar, public JSON export, and
internal link in parallel across CPU cores. Optionally checks live external
links (with polite per-host rate limits), runs desktop/mobile visual regression
diffs via Pillow, and reconciles a single consolidated GitHub tracking issue.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from zoneinfo import ZoneInfo

import httpx
import yaml
from bs4 import BeautifulSoup
from defusedxml import ElementTree
from PIL import Image, ImageChops

from sca import weekly
from sca.build import council
from sca.build.site import DEFAULT_BASE, build_site
from sca.pilot_http import AGENT

EASTERN = ZoneInfo("America/New_York")
ISSUE_TITLE = "Nightly local QA · site verification"
ISSUE_MARKER = f"<!-- sca-alert: {ISSUE_TITLE} -->"
DEFAULT_VISUAL_ROUTES = (
    "index.html",
    "coming-up/index.html",
    "towns/index.html",
    "towns/narragansett/index.html",
    "council/index.html",
)
VIEWPORTS = {
    "desktop": (1280, 900),
    "mobile": (390, 844),
}


def default_visual_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return base / "southcounty-agenda" / "qa-visual"


def build_local_site(
    output: Path,
    *,
    data_root: Path = Path("data"),
    pilot_root: Path = Path("pilot"),
    base_url: str = DEFAULT_BASE,
) -> Path:
    """Build the complete public site + council pages into `output` offline."""
    output.mkdir(parents=True, exist_ok=True)
    councils = weekly.council_gate_passed(pilot_root)
    published: dict = {}
    collected: dict = {}
    if councils:
        council.build(
            root=pilot_root,
            output=output / "council",
            digest=True,
            venues=council.notice_venues(data_root),
            published=published,
            collected=collected,
        )
    build_site(
        data_root,
        output,
        base_url,
        councils,
        published=published,
        council_previews={
            m["id"]: m["preview"]
            for m in collected.get("meetings", [])
            if m.get("id") and m.get("preview")
        },
    )
    return output


def _resolve_internal(
    site_root: Path, page_path: Path, href: str, base_url: str
) -> Path | None:
    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
        return None
    base_parts = urlsplit(base_url)
    rel_page = page_path.relative_to(site_root).as_posix()
    page_url = urljoin(base_url.rstrip("/") + "/", rel_page)
    resolved = urljoin(page_url, href)
    parts = urlsplit(resolved)
    if parts.scheme not in ("http", "https"):
        return None
    if (parts.scheme, parts.netloc) != (base_parts.scheme, base_parts.netloc):
        return None
    rel = parts.path.removeprefix(base_parts.path.rstrip("/")).lstrip("/")
    if not rel:
        return site_root / "index.html"
    candidate = site_root / rel
    if candidate.is_dir():
        return candidate / "index.html"
    if candidate.exists():
        return candidate
    if not Path(rel).suffix:
        return site_root / rel / "index.html"
    return candidate


def _check_html_file(
    site_root: Path, path: Path, base_url: str
) -> tuple[list[str], set[str]]:
    errors: list[str] = []
    external: set[str] = set()
    rel = path.relative_to(site_root).as_posix()
    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    if not soup.title or not soup.title.get_text(strip=True):
        errors.append(f"{rel}: missing <title>")
    for idx, script in enumerate(
        soup.select('script[type="application/ld+json"]'), start=1
    ):
        raw = script.string or script.get_text()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            errors.append(f"{rel}: invalid JSON-LD block #{idx}: {exc}")
            continue
        items = payload if isinstance(payload, list) else [payload]
        for item in items:
            if not isinstance(item, dict) or "@context" not in item:
                errors.append(f"{rel}: JSON-LD block #{idx} missing @context")
            elif "@graph" in item:
                graph = item["@graph"]
                if not isinstance(graph, list) or any(
                    not isinstance(node, dict) or "@type" not in node for node in graph
                ):
                    errors.append(
                        f"{rel}: JSON-LD block #{idx} has invalid @graph entries"
                    )
            elif "@type" not in item:
                errors.append(f"{rel}: JSON-LD block #{idx} missing @type or @graph")
    for tag in soup.select("a[href]"):
        href = (tag.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        target = _resolve_internal(site_root, path, href, base_url)
        if target is not None:
            if not target.exists():
                errors.append(f"{rel}: broken internal link {href!r}")
        elif href.startswith(("http://", "https://")):
            external.add(href)
    return errors, external


def _check_xml_file(site_root: Path, path: Path) -> list[str]:
    rel = path.relative_to(site_root).as_posix()
    try:
        root = ElementTree.fromstring(path.read_bytes())
    except ElementTree.ParseError as exc:
        return [f"{rel}: invalid XML: {exc}"]
    tag = root.tag.split("}")[-1]
    if tag == "rss":
        channel = root.find("channel")
        if channel is None or not channel.findtext("title"):
            return [f"{rel}: RSS missing channel/title"]
    elif tag == "urlset" and not list(root):
        return [f"{rel}: sitemap has no <url> entries"]
    return []


def _check_ics_file(site_root: Path, path: Path) -> list[str]:
    rel = path.relative_to(site_root).as_posix()
    text = path.read_text(encoding="utf-8")
    if "BEGIN:VCALENDAR" not in text or "END:VCALENDAR" not in text:
        return [f"{rel}: missing VCALENDAR envelope"]
    starts = text.count("BEGIN:VEVENT")
    ends = text.count("END:VEVENT")
    if starts != ends:
        return [f"{rel}: unbalanced VEVENT blocks ({starts} vs {ends})"]
    for idx, block in enumerate(text.split("BEGIN:VEVENT")[1:], start=1):
        event = block.split("END:VEVENT", 1)[0]
        if "UID:" not in event or "DTSTART" not in event:
            return [f"{rel}: VEVENT #{idx} missing UID or DTSTART"]
    return []


def _check_json_file(site_root: Path, path: Path) -> list[str]:
    rel = path.relative_to(site_root).as_posix()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{rel}: invalid JSON: {exc}"]
    if path.name == "meetings.json" and (
        not isinstance(data, dict)
        or "week" not in data
        or not isinstance(data.get("meetings"), list)
    ):
        return [f"{rel}: meetings.json missing week or meetings list"]
    return []


def validate_site(
    site_root: Path,
    *,
    base_url: str = DEFAULT_BASE,
    max_workers: int | None = None,
) -> dict:
    """Validate all generated HTML, XML/RSS, ICS, and JSON artifacts in parallel."""
    t0 = time.perf_counter()
    workers = max_workers or min(18, (os.cpu_count() or 4))
    html_files = sorted(site_root.rglob("*.html"))
    xml_files = sorted(site_root.rglob("*.xml"))
    ics_files = sorted(site_root.rglob("*.ics"))
    json_files = sorted(site_root.rglob("*.json"))

    errors: list[str] = []
    external_urls: set[str] = set()

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        html_futs = [
            pool.submit(_check_html_file, site_root, p, base_url) for p in html_files
        ]
        xml_futs = [pool.submit(_check_xml_file, site_root, p) for p in xml_files]
        ics_futs = [pool.submit(_check_ics_file, site_root, p) for p in ics_files]
        json_futs = [pool.submit(_check_json_file, site_root, p) for p in json_files]

        for fut in html_futs:
            errs, ext = fut.result()
            errors.extend(errs)
            external_urls.update(ext)
        for fut in (*xml_futs, *ics_futs, *json_futs):
            errors.extend(fut.result())

    for required in (
        "index.html",
        "feed.xml",
        "sitemap.xml",
        "meetings.json",
        "calendar.ics",
    ):
        if not (site_root / required).exists():
            errors.append(f"Missing required root file: {required}")

    return {
        "counts": {
            "html": len(html_files),
            "xml": len(xml_files),
            "ics": len(ics_files),
            "json": len(json_files),
            "external_urls": len(external_urls),
        },
        "errors": sorted(errors),
        "external_urls": sorted(external_urls),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def check_live_links(
    urls: list[str],
    *,
    client: httpx.Client | None = None,
    per_host_delay: float = 0.25,
    max_workers: int = 8,
) -> list[str]:
    """Politely verify external links with robots.txt checks and per-host throttling."""
    if not urls:
        return []
    by_host: dict[str, list[str]] = defaultdict(list)
    for url in sorted(set(urls)):
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and parts.netloc:
            by_host[f"{parts.scheme}://{parts.netloc}"].append(url)

    errors: list[str] = []
    lock = threading.Lock()
    own_client = client is None
    http = client or httpx.Client(
        follow_redirects=True, timeout=15, headers={"User-Agent": AGENT}
    )

    def check_host(origin: str, host_urls: list[str]) -> None:
        rp = RobotFileParser()
        try:
            r = http.get(f"{origin}/robots.txt")
            if r.status_code == 200:
                rp.parse(r.text.splitlines())
            else:
                rp.allow_all = True
        except httpx.HTTPError:
            rp.allow_all = True

        for idx, url in enumerate(host_urls):
            if not rp.can_fetch(AGENT, url):
                continue
            if idx > 0 and per_host_delay > 0:
                time.sleep(per_host_delay)
            try:
                resp = http.head(url)
                if resp.status_code in (405, 501):
                    resp = http.get(url)
                if resp.status_code >= 400:
                    with lock:
                        errors.append(
                            f"Broken external link ({resp.status_code}): {url}"
                        )
            except httpx.HTTPError as exc:
                with lock:
                    errors.append(
                        f"Unreachable external link ({type(exc).__name__}): {url}"
                    )

    try:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(max_workers, max(len(by_host), 1))
        ) as pool:
            futs = [
                pool.submit(check_host, origin, h_urls)
                for origin, h_urls in by_host.items()
            ]
            for fut in futs:
                fut.result()
    finally:
        if own_client:
            http.close()

    return sorted(errors)


def diff_images(
    baseline_path: Path,
    current_path: Path,
    diff_path: Path,
    *,
    max_diff_ratio: float = 0.01,
    channel_threshold: int = 12,
) -> dict:
    """Compare two PNG screenshots and save a visual diff image on mismatch."""
    with Image.open(baseline_path) as base_img, Image.open(current_path) as curr_img:
        base_rgb = base_img.convert("RGB")
        curr_rgb = curr_img.convert("RGB")
        if base_rgb.size != curr_rgb.size:
            return {
                "ok": False,
                "reason": f"Viewport size changed: {base_rgb.size} -> {curr_rgb.size}",
                "diff_ratio": 1.0,
                "diff_path": None,
            }
        diff = ImageChops.difference(base_rgb, curr_rgb)
        gray = diff.convert("L")
        total = gray.width * gray.height
        changed = sum(1 for px in gray.tobytes() if px > channel_threshold)
        ratio = round(changed / max(total, 1), 6)
        ok = ratio <= max_diff_ratio
        saved_diff = None
        if not ok:
            diff_path.parent.mkdir(parents=True, exist_ok=True)
            diff.save(diff_path)
            saved_diff = str(diff_path)
        return {
            "ok": ok,
            "reason": None
            if ok
            else f"Visual diff {ratio:.2%} exceeds {max_diff_ratio:.2%}",
            "diff_ratio": ratio,
            "diff_path": saved_diff,
        }


def format_issue_body(report: dict) -> str:
    """Render a concise Markdown body for the single consolidated QA bot issue."""
    checked = report.get("checked_at", "")
    counts = report.get("counts", {})
    errors = report.get("errors", [])
    lines = [
        ISSUE_MARKER,
        (
            f"Nightly local QA checked {counts.get('html', 0)} HTML pages, "
            f"{counts.get('xml', 0)} XML feeds, {counts.get('ics', 0)} ICS calendars, "
            f"and {counts.get('json', 0)} JSON exports at {checked}."
        ),
        "",
        f"Found **{len(errors)}** issue(s):",
        "",
    ]
    for err in errors[:50]:
        lines.append(f"- {err}")
    if len(errors) > 50:
        lines.append(f"- ... and {len(errors) - 50} more")
    return "\n".join(lines) + "\n"


def reconcile_issue(
    report: dict,
    *,
    repo: str = "crzyc98/southcounty-agenda",
    runner=subprocess.run,
) -> dict:
    """Create, update, or close the single consolidated QA tracking issue via gh CLI."""
    list_proc = runner(
        [
            "gh",
            "issue",
            "list",
            "--repo",
            repo,
            "--state",
            "open",
            "--search",
            f'"{ISSUE_TITLE}" in:title',
            "--json",
            "number,title,body",
            "--limit",
            "20",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if list_proc.returncode != 0:
        raise ValueError(f"Failed to list QA issues: {list_proc.stderr.strip()}")
    existing = next(
        (
            item
            for item in json.loads(list_proc.stdout or "[]")
            if item.get("title") == ISSUE_TITLE
            and (item.get("body") or "").startswith(ISSUE_MARKER)
        ),
        None,
    )
    errors = report.get("errors", [])
    if not errors:
        if existing:
            close_proc = runner(
                [
                    "gh",
                    "issue",
                    "close",
                    str(existing["number"]),
                    "--repo",
                    repo,
                    "--comment",
                    f"Clean nightly QA run at {report.get('checked_at', '')}. Closing automatically.",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if close_proc.returncode != 0:
                raise ValueError(
                    f"Failed to close QA issue: {close_proc.stderr.strip()}"
                )
            return {"action": "closed", "number": existing["number"]}
        return {"action": "none", "number": None}

    body = format_issue_body(report)
    if existing:
        edit_proc = runner(
            [
                "gh",
                "issue",
                "edit",
                str(existing["number"]),
                "--repo",
                repo,
                "--body",
                body,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if edit_proc.returncode != 0:
            raise ValueError(f"Failed to update QA issue: {edit_proc.stderr.strip()}")
        return {"action": "updated", "number": existing["number"]}

    create_proc = runner(
        [
            "gh",
            "issue",
            "create",
            "--repo",
            repo,
            "--title",
            ISSUE_TITLE,
            "--body",
            body,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if create_proc.returncode != 0:
        raise ValueError(f"Failed to create QA issue: {create_proc.stderr.strip()}")
    return {"action": "created", "url": create_proc.stdout.strip()}


def run_qa(
    *,
    data_root: Path = Path("data"),
    pilot_root: Path = Path("pilot"),
    base_url: str = DEFAULT_BASE,
    check_links: bool = False,
    max_workers: int | None = None,
) -> dict:
    """Build the full site in a temp directory and run all QA checks."""
    now = datetime.now(EASTERN).replace(microsecond=0).isoformat()
    with tempfile.TemporaryDirectory() as tmp:
        site_dir = build_local_site(
            Path(tmp) / "public",
            data_root=data_root,
            pilot_root=pilot_root,
            base_url=base_url,
        )
        result = validate_site(site_dir, base_url=base_url, max_workers=max_workers)
        link_errors = check_live_links(result["external_urls"]) if check_links else []
    all_errors = sorted(result["errors"] + link_errors)
    return {
        "checked_at": now,
        "ok": not all_errors,
        "counts": result["counts"],
        "elapsed_ms": result["elapsed_ms"],
        "errors": all_errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run_cmd = sub.add_parser("run", help="Build site and run parallel QA validation")
    run_cmd.add_argument("--check-links", action="store_true")
    run_cmd.add_argument("--report-issue", action="store_true")
    run_cmd.add_argument("--repo", default="crzyc98/southcounty-agenda")
    run_cmd.add_argument("--workers", type=int)

    diff_cmd = sub.add_parser("diff-visual", help="Compare two PNG screenshots")
    diff_cmd.add_argument("baseline", type=Path)
    diff_cmd.add_argument("current", type=Path)
    diff_cmd.add_argument("--out", type=Path, default=default_visual_dir() / "diff.png")
    diff_cmd.add_argument("--max-diff", type=float, default=0.01)

    args = parser.parse_args(argv)
    if args.command == "run":
        report = run_qa(check_links=args.check_links, max_workers=args.workers)
        if args.report_issue:
            report["issue"] = reconcile_issue(report, repo=args.repo)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    if args.command == "diff-visual":
        res = diff_images(
            args.baseline, args.current, args.out, max_diff_ratio=args.max_diff
        )
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    return 1


if __name__ == "__main__":
    # Load pilot config lazily only if invoked directly with yaml available.
    _ = yaml
    sys.exit(main())
