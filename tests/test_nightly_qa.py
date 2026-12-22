import json
import subprocess

import httpx
from PIL import Image

from sca import nightly_qa


def test_run_qa_passes_cleanly_on_current_repo():
    report = nightly_qa.run_qa(check_links=False)
    assert report["ok"] is True, report["errors"]
    assert report["counts"]["html"] >= 20
    assert report["counts"]["xml"] >= 10
    assert report["counts"]["ics"] >= 10
    assert report["counts"]["json"] >= 2
    assert report["errors"] == []


def test_validate_site_detects_broken_links_jsonld_xml_and_ics(tmp_path):
    (tmp_path / "index.html").write_text(
        "<html><head><title>Home</title>"
        '<script type="application/ld+json">{bad json</script></head>'
        '<body><a href="missing/page/">Broken</a></body></html>'
    )
    (tmp_path / "feed.xml").write_text("<rss><broken")
    (tmp_path / "sitemap.xml").write_text("<urlset></urlset>")
    (tmp_path / "calendar.ics").write_text(
        "BEGIN:VCALENDAR\nBEGIN:VEVENT\nEND:VCALENDAR\n"
    )
    (tmp_path / "meetings.json").write_text('{"only": "wrong"}')

    res = nightly_qa.validate_site(tmp_path)
    joined = "\n".join(res["errors"])
    assert "invalid JSON-LD" in joined
    assert "broken internal link" in joined
    assert "invalid XML" in joined
    assert "sitemap has no <url>" in joined
    assert "unbalanced VEVENT" in joined
    assert "missing week or meetings list" in joined


def test_check_live_links_respects_robots_and_reports_404():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
        if request.url.path == "/ok":
            return httpx.Response(200)
        if request.url.path == "/no-head":
            return httpx.Response(405 if request.method == "HEAD" else 200)
        if request.url.path == "/gone":
            return httpx.Response(404)
        return httpx.Response(500)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        errs = nightly_qa.check_live_links(
            [
                "https://town.example/ok",
                "https://town.example/no-head",
                "https://town.example/private/blocked",
                "https://town.example/gone",
            ],
            client=client,
            per_host_delay=0.0,
        )
    assert errs == ["Broken external link (404): https://town.example/gone"]


def test_diff_images_detects_visual_regression_and_size_change(tmp_path):
    base = tmp_path / "base.png"
    same = tmp_path / "same.png"
    changed = tmp_path / "changed.png"
    resized = tmp_path / "resized.png"
    diff_out = tmp_path / "diff.png"

    Image.new("RGB", (100, 100), (240, 240, 240)).save(base)
    Image.new("RGB", (100, 100), (240, 240, 240)).save(same)
    img = Image.new("RGB", (100, 100), (240, 240, 240))
    for x in range(40):
        for y in range(40):
            img.putpixel((x, y), (10, 10, 10))
    img.save(changed)
    Image.new("RGB", (80, 100), (240, 240, 240)).save(resized)

    ok_res = nightly_qa.diff_images(base, same, diff_out)
    assert ok_res["ok"] is True and ok_res["diff_ratio"] == 0.0
    assert not diff_out.exists()

    bad_res = nightly_qa.diff_images(base, changed, diff_out, max_diff_ratio=0.05)
    assert bad_res["ok"] is False and bad_res["diff_ratio"] > 0.15
    assert diff_out.is_file()

    size_res = nightly_qa.diff_images(base, resized, diff_out)
    assert size_res["ok"] is False and "Viewport size changed" in size_res["reason"]


def test_reconcile_issue_creates_updates_and_closes_single_marked_issue():
    calls = []
    open_issues = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[1:3] == ["issue", "list"]:
            return subprocess.CompletedProcess(
                cmd, 0, stdout=json.dumps(open_issues), stderr=""
            )
        if cmd[1:3] == ["issue", "create"]:
            open_issues.append(
                {
                    "number": 999,
                    "title": nightly_qa.ISSUE_TITLE,
                    "body": cmd[cmd.index("--body") + 1],
                }
            )
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout="https://github.com/crzyc98/southcounty-agenda/issues/999\n",
                stderr="",
            )
        if cmd[1:3] == ["issue", "edit"]:
            open_issues[0]["body"] = cmd[cmd.index("--body") + 1]
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[1:3] == ["issue", "close"]:
            open_issues.clear()
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError(f"Unexpected command {cmd}")

    failing = {
        "checked_at": "2026-12-21T23:30:00-05:00",
        "counts": {"html": 40, "xml": 11, "ics": 25, "json": 3},
        "errors": ["index.html: broken internal link 'x/'"],
    }
    created = nightly_qa.reconcile_issue(failing, runner=fake_run)
    assert created["action"] == "created"
    assert len(open_issues) == 1

    # Second failure updates the same issue instead of creating a duplicate.
    updated = nightly_qa.reconcile_issue(failing, runner=fake_run)
    assert updated == {"action": "updated", "number": 999}
    assert len(open_issues) == 1

    # Clean run closes the tracking issue automatically.
    clean = {**failing, "errors": []}
    closed = nightly_qa.reconcile_issue(clean, runner=fake_run)
    assert closed == {"action": "closed", "number": 999}
    assert open_issues == []
