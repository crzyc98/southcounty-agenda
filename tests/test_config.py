from datetime import date
from pathlib import Path

import yaml
from bs4 import BeautifulSoup

from sca.sources import ri


def test_town_sources():
    towns = yaml.safe_load(Path("config/towns.yaml").read_text())
    assert len(towns) == 9
    ids = []
    for town in towns.values():
        assert town["platform"] and town["agenda_url"].startswith("https://")
        ids.extend(town.get("entities", []))
    assert len(ids) == len(set(ids))


def test_local_bodies_without_a_town_in_their_name_are_listed_once():
    towns = yaml.safe_load(Path("config/towns.yaml").read_text())
    bodies = {
        "Chariho Regional School Committee": (455, "Richmond"),
        "Block Island Utility District": (281, "New Shoreham"),
        "Misquamicut Fire Department": (2004, "Westerly"),
        "Willett Free Library": (8472, "North Kingstown"),
        "Kingston Hill Academy - Board of Trustees": (1711, "South Kingstown"),
        "Barrington School Committee": (222, None),
    }
    rows = "".join(
        f'<tr><td><span id="hdnCompletedDateSeq">20261217180000</span>'
        f'<a href="/OpenMeetingsPublic/OpenMeetingDashboard?EntityID={entity}'
        f'&MeetingID={entity}">{body}</a></td></tr>'
        for body, (entity, _) in bodies.items()
    )
    page = BeautifulSoup(
        f'<table id="lstUpcomingMeetings"><tbody>{rows}</tbody></table>', "html.parser"
    )
    errors = []
    found = [
        (b, t) for t, b, *_ in ri.listings(page, date(2026, 12, 14), towns, errors)
    ]
    assert not errors
    assert found == [(b, town) for b, (_, town) in bodies.items() if town]
