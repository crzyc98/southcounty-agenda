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


@pytest.mark.parametrize("pilot", [False, True])
@pytest.mark.parametrize("recover", [False, True])
def test_connection_outage_has_one_delayed_final_attempt(
    tmp_path, monkeypatch, pilot, recover
):
    from sca.download import download

    waits = []
    monkeypatch.setattr("time.sleep", waits.append)
    calls = []

    def reply(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        calls.append(request.url)
        if recover and len(calls) == 3:
            return httpx.Response(200, content=b"agenda")
        raise httpx.ConnectError("DNS unavailable", request=request)

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        get = (
            Fetcher(client, tmp_path)
            if pilot
            else lambda url: download(client, tmp_path, url)
        )
        if recover:
            assert get(URL) == b"agenda"
        else:
            with pytest.raises(httpx.ConnectError):
                get(URL)
    assert len(calls) == 3
    assert waits.count(20) == 1
