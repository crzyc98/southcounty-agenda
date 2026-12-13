import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from bs4 import BeautifulSoup
from defusedxml import ElementTree

from sca.build.site import build_site
from sca.summaries import build

BASE = "https://example.org/digest/"


def test_saved_week(tmp_path):
    build_site(output=tmp_path, base=BASE)
    week = "2026-12-14"
    source = json.loads(Path(f"data/{week}/summaries.json").read_text())
    path = tmp_path / f"archive/{week}/index.html"
    page = BeautifulSoup(path.read_text(), "html.parser")
    assert len(page.select(".chips button")) == 10
    assert len(page.select(".row")) == 49
    assert len(page.select(".row.hot")) == len(page.select(".picks li")) == 4
    assert len(page.select("details.row")) == 45
    assert len(page.select(".row.bare")) == 4
    assert "Unofficial" in page.footer.text
    assert "unofficial" in page.select_one("#about").text
    assert "No meetings were listed for Exeter that week." in page.text
    assert not re.search(r"\bofficial\b", page.text, re.IGNORECASE)
    assert not re.search(r"\b0\d{4}\b|, RI\b", page.select_one("#week").text)
    assert page.select_one('link[rel="canonical"]')["href"] == f"{BASE}archive/{week}/"
    for card in page.select(".picks a"):
        assert page.select_one(card["href"])["class"] == ["row", "hot"]
    for row in page.select(".row"):
        entry = source["meetings"][row["id"].removeprefix("meeting-")]
        assert row.select_one("a.src")["href"] == entry["agenda_url"]
        bullets = entry.get("bullets", [])
        shown = [li.text for li in row.select("li")]
        if bullets:  # the lead sentence sits in the row, the rest open below it
            shown.append(row.select_one(".gist").text)
        assert sorted(shown) == sorted(bullets)
    for link in page.select("a[href],link[href]"):
        url = urlsplit(link["href"])
        if not url.scheme:
            assert (path.parent / url.path).exists()
            if url.fragment:
                assert page.find(id=url.fragment)


def test_weekend_archive_and_escaping(tmp_path):
    data = tmp_path / "data"
    site = tmp_path / "site"
    for monday, sunday in [("2026-12-21", "2026-12-27"), ("2026-12-28", "2027-01-03")]:
        folder = data / monday
        folder.mkdir(parents=True)
        row = {
            "date": sunday,
            "time": "09:30",
            "body": "Westerly <script> & Board",
            "town": "Westerly",
            "agenda_url": None,
            "agenda_text": None,
            "location": None,
            "source": "https://example.org/?MeetingID=1",
        }
        (folder / "meetings.json").write_text(json.dumps([row]))
        build(folder)
    assert build_site(data, site, BASE) == 2
    html = (site / "index.html").read_text()
    assert "December 28, 2026 – January 3, 2027" in html
    assert 'id="day-6"' in html and 'id="day-5"' not in html
    assert "&lt;script&gt; &amp; Board" in html
    assert 'href="https://example.org/?MeetingID=1"' in html
    assert (site / "archive/2026-12-21/index.html").exists()
    rss = ElementTree.parse(site / "feed.xml")
    assert [node.text for node in rss.findall("./channel/item/guid")] == [
        BASE + "archive/2026-12-28/",
        BASE + "archive/2026-12-21/",
    ]
    row["agenda_url"] = "javascript:alert(1)"
    (folder / "meetings.json").write_text(json.dumps([row]))
    with pytest.raises(ValueError, match="web URL"):
        build_site(data, site, BASE)
