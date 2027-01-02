"""Budget pages show only reviewed, unedited and consistent figures."""

import copy
import json
from datetime import date
from pathlib import Path

import pytest
import yaml
from bs4 import BeautifulSoup

from sca import budget_guides
from sca.build import council

TODAY = date(2027, 1, 1)


@pytest.fixture
def settings():
    return yaml.safe_load(Path("config/pilot.yaml").read_text())


@pytest.fixture
def draft():
    guide = json.loads(Path("pilot/budget-guides.json").read_text())[0]
    return budget_guides.content(guide)


def review(guide, **changes):
    packet = budget_guides.packet(guide)
    return {
        "sha256": packet["sha256"],
        "reviewer": "another-model (automated)",
        "date": "2027-01-01",
        "claims": [{"id": c["id"], "supported": True} for c in packet["claims"]],
        "problems": [],
        **changes,
    }


def test_saved_pages_are_reviewed_and_match_their_dated_version(settings):
    guides = json.loads(Path("pilot/budget-guides.json").read_text())
    versions = json.loads(Path("pilot/budgets.json").read_text())
    # A page taken down on purpose has its review removed. A review that no
    # longer matches means someone edited the page without a new one.
    reviewed = [g for g in guides if "review" in g]
    assert len(budget_guides.public(guides, settings, TODAY)) == len(reviewed)
    for guide in guides:
        budget_guides.view(guide, TODAY)
        for stage in ("proposed", "adopted"):
            totals = [
                v["total_usd"]
                for v in versions
                if (v["town"], v["fiscal_year"], v["stage"])
                == (guide["town"], guide["fiscal_year"], stage)
            ]
            assert totals[-1] == guide["total"][stage]


def test_any_edit_after_review_hides_the_page(settings, draft):
    guide = budget_guides.accept(draft, review(draft))
    assert budget_guides.public([guide], settings, TODAY)
    edited = copy.deepcopy(guide)
    edited["lede"] += " Edited."
    assert not budget_guides.public([draft, edited], settings, TODAY)
    settings["towns"]["North Kingstown"]["enabled"] = False
    assert not budget_guides.public([guide], settings, TODAY)


def test_review_must_be_independent_complete_and_clean(draft):
    answers = review(draft)["claims"]
    for changes in (
        {"sha256": "0" * 64},
        {"reviewer": draft["drafter"] + " (automated)"},
        {"claims": answers[:-1]},
        {"claims": [{**answers[0], "supported": False}, *answers[1:]]},
        {"problems": ["A figure is missing"]},
    ):
        with pytest.raises(ValueError):
            budget_guides.accept(draft, review(draft, **changes))


def test_figures_must_add_up(draft):
    draft["spending"][0]["adopted"] = draft["total"]["adopted"]
    with pytest.raises(ValueError, match="exceed"):
        budget_guides.view(draft, TODAY)


def test_shares_and_changes_cover_the_whole_budget(draft):
    page = budget_guides.view(draft, TODAY)
    assert sum(float(r["amount"][1:]) for r in page["shares"]) == pytest.approx(
        100, abs=0.05
    )
    changes = sum(int(r["amount"][2:].replace(",", "")) for r in page["growth"])
    assert changes == draft["total"]["adopted"] - draft["total"]["prior"]
    assert (page["prior_label"], page["current_label"]) == ("2025–26", "2026–27")


def test_build_links_the_reviewed_page_and_omits_an_unreviewed_one(
    tmp_path, settings, draft
):
    (tmp_path / "state.json").write_text(json.dumps({"documents": {}}))
    (tmp_path / "budgets.json").write_text(Path("pilot/budgets.json").read_text())
    path = "budgets/north-kingstown-fy2027/index.html"

    def build(guide, name):
        (tmp_path / "budget-guides.json").write_text(json.dumps([guide]))
        out = tmp_path / name
        council.build(tmp_path, out, TODAY, settings, digest=True)
        return out

    hidden = build(draft, "hidden")
    assert not (hidden / path).exists()
    for page in ("budgets", "north-kingstown"):
        assert (
            "north-kingstown-fy2027" not in (hidden / page / "index.html").read_text()
        )

    shown = build(budget_guides.accept(draft, review(draft)), "shown")
    for page in ("budgets", "north-kingstown"):
        assert (
            "north-kingstown-fy2027/index.html"
            in (shown / page / "index.html").read_text()
        )
    raw = (shown / path).read_text()
    page = BeautifulSoup(raw, "html.parser")
    assert "4–1" in page.text and "$130,731,848" in page.text
    assert page.select_one("#report")["data-page"] == "/council/" + path.removesuffix(
        "index.html"
    )
    assert "github" not in raw.lower() and "claude" not in raw.lower()
