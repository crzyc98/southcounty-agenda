from defusedxml import ElementTree

from sca.build.site import build_site


def test_discovery_files(tmp_path):
    base = "https://example.org/sub/"
    build_site(output=tmp_path, base=base)
    assert base + "search/" in (tmp_path / "404.html").read_text()
    assert "Sitemap: " + base + "sitemap.xml" in (tmp_path / "robots.txt").read_text()
    assert base + "feed.xml" in (tmp_path / "llms.txt").read_text()
    paths = [
        e.text.removeprefix(base)
        for e in ElementTree.parse(tmp_path / "sitemap.xml").iter(
            "{http://www.sitemaps.org/schemas/sitemap/0.9}loc"
        )
    ]
    assert "archive/2026-12-14/" in paths
    assert "towns/narragansett/" in paths
    assert len(paths) == len(set(paths))
    assert all((tmp_path / p / "index.html").is_file() for p in paths)
