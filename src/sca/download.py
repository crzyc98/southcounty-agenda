import time
from hashlib import sha256

import httpx

USER_AGENT = "SouthCountyAgenda/0.1 (independent weekly meeting digest; https://github.com/crzyc98/southcounty-agenda)"


def download(client, raw, url):
    return cached(client, raw / sha256(url.encode()).hexdigest(), url)


def cached(client, path, url):
    if not path.exists():
        for attempt in range(3):
            time.sleep(2**attempt)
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
                continue
            path.write_bytes(response.content)
            break
    return path.read_bytes()
