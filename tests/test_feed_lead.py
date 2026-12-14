import json
import shutil

from bs4 import BeautifulSoup
from defusedxml import ElementTree

from sca.build.site import build_site


def test_weekly_feed_matches_hearing_lead(tmp_path):
    folder = tmp_path / "data" / "2026-12-14"
    shutil.copytree("data/2026-12-14", folder)
    path = folder / "summaries.json"
    digest = json.loads(path.read_text())
    entry = digest["meetings"][digest["worth_watching"][0]]
    entry["bullets"] = [
        "An unrelated item.",
        "Public hearing on roads & sidewalks <phase 2>.",
    ]
    path.write_text(json.dumps(digest))
    build_site(data=folder.parent, output=tmp_path)
    description = ElementTree.parse(tmp_path / "feed.xml").findtext(
        "./channel/item/description"
    )
    page = BeautifulSoup((tmp_path / "index.html").read_text(), "html.parser")
    assert (
        page.select_one("#meeting-" + digest["worth_watching"][0] + " .gist").text
        == entry["bullets"][1]
    )
    assert entry["bullets"][1] in description
    assert entry["bullets"][0] not in description
