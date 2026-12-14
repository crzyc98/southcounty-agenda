import httpx
import pytest

from sca.build.site import build_site
from sca.verify_weekly import verify


def test_live_build_checks_same_week_changes_and_homepage_fallback(tmp_path):
    build_site(output=tmp_path, base="https://example.org/")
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
