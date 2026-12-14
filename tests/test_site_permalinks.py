import json

from bs4 import BeautifulSoup

from sca.build.site import build_site


def test_permalinks(tmp_path):
    base = "https://example.org/sub/"
    build_site(output=tmp_path, base=base)
    records = json.loads((tmp_path / "meetings.json").read_text())["meetings"]
    page = BeautifulSoup((tmp_path / "index.html").read_text(), "html.parser")
    sitemap = (tmp_path / "sitemap.xml").read_text()
    for record in records:
        url = record["url"]
        assert url == base + "meetings/" + record["id"] + "/"
        assert url in sitemap and page.find("a", href=url)
        for filing in [record, *record["joint_filings"]]:
            detail = BeautifulSoup(
                (tmp_path / "meetings" / filing["id"] / "index.html").read_text(),
                "html.parser",
            )
            assert detail.select_one('link[rel="canonical"]')["href"] == url
            assert detail.find("a", href=filing["source"])
            assert (
                json.loads(
                    detail.select_one('script[type="application/ld+json"]').string
                )["@graph"][0]["url"]
                == url
            )


def test_reuse_published_council_details(tmp_path):
    path = "north-kingstown/2026-12-14-1800/index.html"
    build_site(output=tmp_path, councils=True, published={"1097146": path})
    page = BeautifulSoup(
        (tmp_path / "meetings/1097146/index.html").read_text(), "html.parser"
    )
    assert page.select_one("a.council")["href"] == "../../council/" + path
