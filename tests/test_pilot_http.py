import httpx
import pytest

from sca.pilot_http import Fetcher

URL = "https://clerkshq.com/test"


def test_robots_revalidation_redirect_and_retry(tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr("sca.pilot_http.time.sleep", waits.append)
    requests = []

    def reply(req):
        requests.append(req.url.path)
        assert "SouthCountyAgenda" in req.headers["User-Agent"]
        if req.url.path == "/robots.txt":
            return httpx.Response(
                200, text="User-agent: *\nDisallow: /private\nCrawl-delay: 3"
            )
        if req.url.path == "/redirect":
            return httpx.Response(302, headers={"location": "https://example.org/"})
        if "if-none-match" in req.headers:
            return httpx.Response(304)
        if requests.count("/test") == 1:
            return httpx.Response(503)
        return httpx.Response(200, content=b"version", headers={"etag": "v1"})

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        get = Fetcher(client, tmp_path)
        assert get(URL) == get(URL) == b"version"
        assert requests == ["/robots.txt", "/test", "/test"]
        assert max(waits) > 2.9
        with pytest.raises(ValueError, match="excludes"):
            get(URL.replace("test", "private"))
        with pytest.raises(ValueError, match="Unexpected"):
            get(URL.replace("test", "redirect"))
        get.ttl = 0
        assert get(URL) == b"version"
        assert requests.count("/test") == 3
