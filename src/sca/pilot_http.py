"""Polite, bounded retrieval for the council sources."""

import json
import time
from hashlib import sha256
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from sca.download import retry_delay

BOT = "SouthCountyAgenda"
AGENT = f"{BOT}/1.0 (independent meeting digest; https://southcountyagenda.org/)"
HOSTS = {
    "clerkshq.com",
    "www.clerkshq.com",
    "www.northkingstownri.gov",
    "northkingstownri.gov",
    "narragansettri.gov",
    "www.narragansettri.gov",
    "southkingstownri.gov",
    "www.southkingstownri.gov",
    "charlestownri.gov",
    "www.charlestownri.gov",
    "charlestownri.iqm2.com",
    "www.charlestownri.iqm2.com",
    "opengov.sos.ri.gov",
    "southkingstownri.api.civicclerk.com",
    "skpl.libcal.com",
    "rilandtrusts.org",
    "www.rilandtrusts.org",
}


class Fetcher:
    def __init__(self, client, directory, *, ttl=6 * 3600):
        self.client = client
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.ttl = ttl
        self.robots = {}
        self.last = {}
        self.errors = {}

    def __call__(self, url):
        if url in self.errors:
            raise ValueError(self.errors[url])
        try:
            return self._read(url)
        except (httpx.HTTPError, ValueError) as exc:
            self.errors[url] = str(exc)
            raise

    def _policy(self, host):
        if host not in self.robots:
            parser = RobotFileParser()
            self.robots[host] = parser
            raw = self._read(f"https://{host}/robots.txt", robots=True)
            parser.parse(raw.decode("utf-8-sig", errors="replace").splitlines())
        return self.robots[host]

    def _read(self, url, robots=False, depth=0):
        parts = urlsplit(url)
        host = parts.hostname
        if (
            parts.scheme != "https"
            or host not in HOSTS
            or parts.port not in (None, 443)
            or parts.username
            or depth > 4
        ):
            raise ValueError("Unexpected council URL or redirect")
        delay = 1.0
        if not robots:
            policy = self._policy(host)
            if not policy.can_fetch(BOT, url):
                raise ValueError(f"robots.txt excludes {host}{parts.path}")
            delay = max(delay, policy.crawl_delay(BOT) or 0)
            rate = policy.request_rate(BOT)
            if rate:
                delay = max(delay, rate.seconds / rate.requests)
        key = sha256(url.encode()).hexdigest()
        meta = self.directory / (key + ".json")
        body = self.directory / key
        old = json.loads(meta.read_text()) if meta.exists() and body.exists() else {}
        if old and time.time() - old["fetched"] < self.ttl:
            return body.read_bytes()
        headers = {"User-Agent": AGENT}
        for field, header in (
            ("etag", "If-None-Match"),
            ("last-modified", "If-Modified-Since"),
        ):
            if old.get(field):
                headers[header] = old[field]
        for attempt in range(3):
            time.sleep(max(0, delay + self.last.get(host, 0) - time.monotonic()))
            self.last[host] = time.monotonic()
            try:
                with self.client.stream(
                    "GET", url, headers=headers, follow_redirects=False
                ) as res:
                    if res.status_code == 304 and old:
                        meta.write_text(json.dumps({**old, "fetched": time.time()}))
                        return body.read_bytes()
                    if res.is_redirect:
                        return self._read(
                            urljoin(url, res.headers["location"]), robots, depth + 1
                        )
                    if robots and res.status_code in (404, 410):
                        data = b""
                    else:
                        res.raise_for_status()
                        data = bytearray()
                        for chunk in res.iter_bytes():
                            data.extend(chunk)
                            if len(data) > (512000 if robots else 30_000_000):
                                raise ValueError("Source exceeds download limit")
                        if not data and not robots:
                            raise ValueError("Empty document")
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if attempt == 2 or (status < 500 and status not in (408, 429)):
                    raise
                retry = exc.response.headers.get("retry-after", "0")
                if not retry.isdecimal() or int(retry) > 90:
                    raise
                time.sleep(max(2 ** (attempt + 1), int(retry)))
                continue
            except httpx.TransportError as exc:
                if attempt == 2:
                    raise
                time.sleep(retry_delay(attempt, exc))
                continue
            body.write_bytes(data)
            meta.write_text(
                json.dumps(
                    {
                        "fetched": time.time(),
                        "etag": res.headers.get("etag"),
                        "last-modified": res.headers.get("last-modified"),
                    }
                )
            )
            return bytes(data)
