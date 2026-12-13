"""Exercise council revision withdrawal through the public renderer in isolation."""

import test_daily
from bs4 import BeautifulSoup
from test_daily import NOW, URL, write_draft
from test_editorial import DRAFT

from sca import daily
from sca.build import council

world = test_daily.world


def test_reviewed_revision_stays_source_only_after_three_failures(world):
    root = world["root"]
    output = root / "site"
    revised = "https://example.org/new-agenda.pdf"

    def render(url, *, visible=False):
        published = {}
        assert council.build(root, output, NOW.date(), published=published) == 1
        page = BeautifulSoup((output / published["1097106"]).read_text(), "html.parser")
        assert page.select_one(".btn.main")["href"] == url
        assert bool(page.select(".ai")) == visible
        for path in output.rglob("*.html"):
            if not visible:
                assert DRAFT["overview"][0] not in path.read_text()

    world["run"]()
    original = write_draft(world)
    world["run"](offline=True)
    daily.review(root, original, None, [], NOW, "model-b (automated)")
    render(URL, visible=True)

    # A new file URL for the same filing replaces the preview immediately.
    world["rows"] = [
        {"key": URL, "date": "2026-12-14", "time": "18:00", "url": revised}
    ]
    world["bytes"] = b"agenda v2"
    world["run"]()
    assert world["doc"]()["status"] == "awaiting_draft"
    assert "review" not in world["doc"]()
    render(revised)

    for tags in ([], ["taxes"], ["budget"]):
        version = write_draft(world, tags=tags)
        world["run"](offline=True)
        assert world["doc"]()["status"] == "awaiting_manual_review"
        render(revised)
        daily.review(
            root, version, None, ["rule 1: incorrect stage"], NOW, "model-b (automated)"
        )
        (root / "drafts" / f"{version}.json").unlink()
        world["run"](offline=True)

    def check_limit():
        doc = world["doc"]()
        assert doc["status"] == "source_only"
        assert len(doc["rejected"]) == 3
        assert daily.load(root / "queue.json", None) == []
        assert version[:12] not in (root / "REVIEW.md").read_text()
        render(revised)

    check_limit()
    write_draft(world, tags=["taxes", "budget"])
    world["run"](offline=True)
    check_limit()

    world["rows"] = [{**world["rows"][0], "key": URL}]
    world["bytes"] = b"agenda v3"
    world["run"]()
    (entry,) = daily.load(root / "queue.json", [])
    assert entry["rejections"] == []
    latest = write_draft(world)
    world["run"](offline=True)
    daily.review(root, latest, None, [], NOW, "model-b (automated)")
    render(revised, visible=True)
