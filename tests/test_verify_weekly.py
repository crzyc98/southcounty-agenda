import json
import shutil
from pathlib import Path

import httpx
import pytest

from sca.build.site import build_site
from sca.verify_weekly import verify


def test_live_build_checks_same_week_changes_and_homepage_fallback(tmp_path):
    source = Path(__file__).parent / "fixtures/site/2026-12-14"
    folder = tmp_path / "data" / source.name
    shutil.copytree(source, folder)
    rows = json.loads((folder / "meetings.json").read_text())
    rows[-1]["cancelled"] = True
    (folder / "meetings.json").write_text(json.dumps(rows))
    build_site(data=folder.parent, output=tmp_path, base="https://example.org/")
    overrides = {}

    def serve(request):
        path = request.url.path.lstrip("/")
        if path in overrides:
            return overrides[path]
        file = tmp_path / path
        if file.is_dir():
            file /= "index.html"
        if not file.exists():
            return httpx.Response(404)
        mime = {
            ".ics": "text/calendar",
            ".json": "application/json",
            ".xml": "application/xml",
            ".txt": "text/plain",
            ".html": "text/html",
        }[file.suffix]
        return httpx.Response(
            200, content=file.read_bytes(), headers={"Content-Type": mime}
        )

    with httpx.Client(
        base_url="https://example.org/", transport=httpx.MockTransport(serve)
    ) as client:
        verify(client, tmp_path)
        records = json.loads((tmp_path / "meetings.json").read_text())["meetings"]
        cancelled = next(r for r in records if r["status"] == "cancelled")
        calendar = tmp_path / "calendar.ics"
        original = calendar.read_bytes()
        stale = original.replace(b"STATUS:CANCELLED", b"STATUS:CONFIRMED")
        overrides["calendar.ics"] = httpx.Response(
            200, content=stale, headers={"Content-Type": "text/calendar"}
        )
        with pytest.raises(ValueError, match="Stale calendar.ics"):
            verify(client, tmp_path)
        overrides.clear()
        calendar.write_bytes(stale)
        with pytest.raises(ValueError, match="Missing cancellation in calendar.ics"):
            verify(client, tmp_path)
        calendar.write_bytes(original)
        path = f"meetings/{cancelled['id']}/"
        # Even a byte-for-byte deployment can be wrong if the renderer lost
        # the cancellation while the public export still indicates it.
        detail = tmp_path / path / "index.html"
        correct = detail.read_text()
        detail.write_text(correct.replace("EventCancelled", "EventScheduled"))
        with pytest.raises(ValueError, match="Missing cancellation"):
            verify(client, tmp_path)
        detail.write_text(correct)
        overrides[path] = httpx.Response(200, html="<title>Stale</title>")
        with pytest.raises(ValueError, match="Stale title"):
            verify(client, tmp_path)
        overrides.clear()
        overrides[""] = httpx.Response(
            200,
            html=(tmp_path / "index.html")
            .read_text()
            .replace('class="row', 'class="old'),
        )
        with pytest.raises(ValueError, match="Stale .row"):
            verify(client, tmp_path)
        overrides["meetings.json"] = overrides[""]
        with pytest.raises(ValueError, match="content type"):
            verify(client, tmp_path)
        overrides["meetings.json"] = httpx.Response(200, json={"meetings": []})
        with pytest.raises(ValueError, match="Stale weekly export"):
            verify(client, tmp_path)
