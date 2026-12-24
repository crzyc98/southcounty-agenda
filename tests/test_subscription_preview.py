import pytest

from sca.subscription_preview import Preview


def test_synthetic_delivery():
    town = "North Kingstown"
    topics = {"ready": True, "topics": [{"slug": "housing", "count": 3}]}
    projects = {"developments": [{"town": town, "application_id": "PB-2026-01"}]}
    sim = Preview([town], topics, projects)
    sim.edit(
        "test-1",
        [("town", town), ("topic", "housing"), ("project", town, "PB-2026-01")],
    )
    event = {
        "town": town,
        "tags": ["housing"],
        "application_id": "PB-2026-01",
        "filing": "A",
        "revision": 1,
        "kind": "agenda",
    }
    assert sim.simulate(event) == ["test-1"]
    assert sim.simulate(event) == []
    sim.edit("test-1", [("topic", "housing")])
    for kind in ("correction", "cancellation"):
        update = {**event, "tags": [], "kind": kind}
        assert sim.simulate(update) == ["test-1"]
        assert sim.simulate(update) == []
    sim.unsubscribe("test-1")
    assert sim.simulate({**event, "revision": 2}) == []
    sim.delete("test-1")
    assert not sim.history and not sim.preferences
    with pytest.raises(ValueError):
        sim.edit("test-1", [("project", town, "PB-2026-99")])
    with pytest.raises(ValueError):
        sim.edit("reader@example.org", [])


def test_import_rechecks_catalog_and_scopes_projects():
    from sca.subscription_preview import load_preferences, timeline_catalog

    sim = timeline_catalog("SB-2026-02")
    payload = {
        "reader": "test-2",
        "choices": [["project", "North Kingstown", "SB-2026-02"]],
    }
    load_preferences(sim, payload)
    event = {
        "town": "Westerly",
        "application_id": "SB-2026-02",
        "filing": "B",
        "revision": 1,
        "kind": "agenda",
    }
    assert not sim.simulate(event)
    assert sim.simulate({**event, "town": "North Kingstown"}) == ["test-2"]
    with pytest.raises(ValueError):
        load_preferences(sim, {**payload, "choices": [["topic", "unknown"]]})
    with pytest.raises(ValueError):
        load_preferences(Preview([], {"ready": False}, {"developments": []}), payload)
    load_preferences(sim, {**payload, "choices": []})
    assert not sim.simulate({**event, "town": "North Kingstown", "revision": 2})
