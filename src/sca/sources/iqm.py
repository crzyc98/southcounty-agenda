import re
from datetime import datetime
from urllib.parse import parse_qs, urljoin, urlsplit

import defusedxml.ElementTree as ET
from bs4 import BeautifulSoup

_BARE_AMP = re.compile(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)")
_DATE_FORMATS = (
    "%b %d, %Y %I:%M %p",
    "%B %d, %Y %I:%M %p",
    "%b %d, %Y",
    "%B %d, %Y",
)


def candidates(meeting, config, get):
    feed_url = _feed_url(config["agenda_url"], get)
    root = _parse_xml(get(feed_url))
    entries = _entries(root, feed_url)

    town = meeting.get("town", "")
    target_body = _normalize_body(meeting["body"], town)
    target_date = meeting["date"]
    target_time = meeting.get("time")

    matches = []
    for title, links in entries:
        parsed = _parse_title(title)
        if not parsed:
            continue
        body, kind, entry_date, entry_time = parsed
        if "agenda" not in kind.lower() or "minute" in kind.lower():
            continue
        if entry_date != target_date or _normalize_body(body, town) != target_body:
            continue
        pdfs = _agenda_pdfs(links)
        if pdfs:
            matches.append((entry_time, pdfs))

    if target_time:
        exact = [item for item in matches if item[0] == target_time]
        matches = exact or [item for item in matches if item[0] is None]
        if len(matches) > 1:
            raise ValueError("Ambiguous IQM2 agenda times")

    return list(dict.fromkeys(url for _, pdfs in matches for url in pdfs))


def _iqm_rss_from_url(url):
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if not (host == "iqm2.com" or host.endswith(".iqm2.com")):
        return None
    if parts.path.lower().endswith("/services/rss.aspx"):
        return url
    if host.startswith("www.") and host.count(".") >= 3:
        host = host[4:]
    return f"https://{host}/Services/RSS.aspx?Feed=Calendar"


def _feed_url(agenda_url, get):
    if direct := _iqm_rss_from_url(agenda_url):
        return direct
    page = BeautifulSoup(get(agenda_url), "html.parser")
    best = None
    for link in page.select("a[href]"):
        resolved = urljoin(agenda_url, link["href"])
        candidate = _iqm_rss_from_url(resolved)
        if not candidate:
            continue
        if urlsplit(resolved).path.lower().endswith("/services/rss.aspx"):
            return candidate
        if best is None:
            best = candidate
    if not best:
        raise ValueError(f"No IQM2 portal link found on {agenda_url}")
    return best


def _parse_xml(data):
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        text = re.sub(r"^\s*<\?xml[^?]*\?>", "", data.decode(encoding))
    except UnicodeDecodeError as exc:
        raise ValueError("Invalid IQM2 RSS feed") from exc
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        # IQM2's server-side XSLT emits HTML with unescaped '&' in FileOpen.aspx links.
        escaped = _BARE_AMP.sub("&amp;", text)
        if escaped == text:
            raise ValueError("Invalid IQM2 RSS feed") from exc
        try:
            return ET.fromstring(escaped)
        except ET.ParseError as exc2:
            raise ValueError("Invalid IQM2 RSS feed") from exc2


def _entries(root, base_url):
    root_tag = root.tag.rsplit("}", 1)[-1].lower()
    if root_tag == "rss":
        channel = root.find("channel")
        if channel is None:
            raise ValueError("Missing RSS channel")
        entries = []
        for item in channel.findall("item"):
            title = (item.findtext("title") or "").strip()
            soup = BeautifulSoup(item.findtext("description") or "", "html.parser")
            links = [
                (urljoin(base_url, a["href"]), a.get_text(" ", strip=True))
                for a in soup.select("a[href]")
            ]
            if link := (item.findtext("link") or "").strip():
                links.append((urljoin(base_url, link), ""))
            entries.append((title, links))
        return entries

    if root_tag == "html":
        entries = []
        for div in root.findall(".//div"):
            heading = div.find("h2")
            if heading is None:
                continue
            title = " ".join("".join(heading.itertext()).split())
            links = [
                (
                    urljoin(base_url, a.attrib["href"]),
                    " ".join("".join(a.itertext()).split()),
                )
                for a in div.findall(".//a")
                if a.attrib.get("href")
            ]
            entries.append((title, links))
        if not entries:
            raise ValueError("Missing or empty IQM2 RSS entries")
        return entries

    raise ValueError(f"Unexpected IQM2 RSS root element: {root.tag}")


def _parse_title(title):
    parts = title.rsplit(" - ", 2)
    if len(parts) != 3:
        return None
    body, kind, when = (part.strip() for part in parts)
    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(when, fmt)
        except ValueError:
            continue
        entry_time = dt.strftime("%H:%M") if "%I" in fmt else None
        return body, kind, dt.date().isoformat(), entry_time
    return None


def _agenda_pdfs(links):
    public = []
    for href, _label in links:
        parts = urlsplit(href)
        if not _iqm_rss_from_url(href):
            continue
        if not parts.path.lower().endswith("/fileopen.aspx"):
            continue
        params = {k.lower(): v[0] for k, v in parse_qs(parts.query).items() if v}
        doc_type = params.get("type")
        if doc_type == "14":
            public.append(href)
    return public


def _normalize_body(body, town):
    def clean(text):
        text = text.lower().replace("&", " and ")
        return " ".join(re.findall(r"[a-z0-9]+", text))

    norm = clean(body)
    town_norm = clean(town)
    if town_norm:
        for prefix in (f"town of {town_norm} ", f"{town_norm} "):
            if norm.startswith(prefix) and len(norm) > len(prefix):
                norm = norm[len(prefix) :]
                break
    return norm
