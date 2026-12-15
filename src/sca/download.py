import time
from hashlib import sha256

import httpx

USER_AGENT = "SouthCountyAgenda/0.1 (independent weekly meeting digest; https://github.com/crzyc98/southcounty-agenda)"


def download(client, raw, url):
    return cached(client, raw / sha256(url.encode()).hexdigest(), url)


def retry_delay(attempt, exc):
    """Allow a transient DNS outage to clear before the final GET."""
    if attempt == 1 and isinstance(exc, httpx.ConnectError):
        return 20
    return 2 ** (attempt + 1)


def cached(client, path, url):
    if not path.exists():
        delay = 1
        for attempt in range(3):
            time.sleep(delay)
            try:
                response = client.get(url, headers={"User-Agent": USER_AGENT})
                response.raise_for_status()
            except httpx.HTTPError as exc:
                if attempt == 2 or (
                    isinstance(exc, httpx.HTTPStatusError)
                    and exc.response.status_code < 500
                    and exc.response.status_code not in (408, 429)
                ):
                    raise
                delay = retry_delay(attempt, exc)
                continue
            path.write_bytes(response.content)
            break
    return path.read_bytes()
