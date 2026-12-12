from pathlib import Path

import yaml


def test_town_sources():
    towns = yaml.safe_load(Path("config/towns.yaml").read_text())
    assert len(towns) == 9
    ids = []
    for town in towns.values():
        assert town["platform"] and town["agenda_url"].startswith("https://")
        ids.extend(town.get("entities", []))
    assert len(ids) == len(set(ids))
