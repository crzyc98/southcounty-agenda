import json

import pytest

from sca import history_review as hr
from sca.build.site import HIGHLIGHT_BODIES, archive_recaps
from sca.history_text import priority
from sca.public_history import TARGET


def test_gate_requires_matching_independent_review(tmp_path):
    job = {
        "filing": "42",
        "date": "2025-04-07",
        "time": "19:00",
        "sha256": "a" * 64,
        "url": "https://opengov.sos.ri.gov/example",
        "page": 2,
        "vote_page": 2,
        "text": "3. Budget\nVOTED: To approve the school budget.",
        "action": "approval",
    }
    summary = "School budget: the budget was approved."
    hr.save(tmp_path / "drafts" / (hr.cache_key(job) + ".json"), summary)
    pending, released = hr.process([job], tmp_path)
    assert not released
    (req,) = pending
    review = {
        "id": req["id"],
        "reviewer": hr.JUDGE,
        "checks": [dict(f, confirmed=True) for f in req["claims"]],
    }
    for invalid in [dict(review, reviewer=hr.MODEL), dict(review, checks=[])]:
        with pytest.raises(ValueError):
            hr.accept(pending, [invalid], tmp_path)
    hr.accept(pending, [review], tmp_path)
    assert hr.process([job], tmp_path)[1] == {
        "42": [{"summary": summary, "page": 2, "action": "Approved"}]
    }
    assert not hr.process([dict(job, sha256="b" * 64)], tmp_path)[1]
    review["checks"][0]["confirmed"] = False
    hr.accept(pending, [review], tmp_path)
    assert not hr.process([job], tmp_path)[1]


def test_every_reviewed_council_reaches_the_site():
    assert set(HIGHLIGHT_BODIES) == set(hr.TOWNS)
    history = json.loads(TARGET.read_text())
    assert set(archive_recaps(history, {}, [])) == set(history["highlights"])


def test_archive_source_and_draft_guard():
    row = [
        "2025-04-07",
        "19:00",
        "2296",
        "42",
        "Listing",
        None,
        "/Minutes/2/2025/42.pdf",
    ]
    history = {
        "rows": [row],
        "highlights": {
            "42": [{"summary": "Budget adopted.", "action": "Approved", "page": 2}]
        },
    }
    recap = archive_recaps(history, {}, [])["42"]
    assert "PDF p. 2" in recap["lines"][0]
    assert "FilePath=%5CMinutes" in recap["url"]
    row[4] = "Draft minutes"
    assert not archive_recaps(history, {}, [])


def test_prioritize_final_minutes():
    final = {"entity": "2296", "kind": "minutes", "draft": False}
    assert (
        priority(final)
        < priority(dict(final, draft=True))
        < priority({"entity": "2104"})
    )
