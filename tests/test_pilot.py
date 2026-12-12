import json
from hashlib import sha256
from pathlib import Path

import pytest
import yaml

from sca import pilot

BASE = Path("pilot/2026-12-14")
ROWS = json.loads(Path("data/2026-12-14/meetings.json").read_text())
DRAFTS = json.loads((BASE / "drafts.json").read_text())


def test_pilot_examples():
    rows = {pilot.meeting_id(row["source"]): row for row in ROWS}
    review = json.loads((BASE / "review.json").read_text())
    assert len(review) == 4
    for key, draft in DRAFTS.items():
        entry = review[key]
        assert entry["preview"] == pilot.check(
            draft, rows[key]["agenda_text"], entry["sha256"]
        )
        assert entry["status"] == "awaiting_manual_review"


@pytest.mark.parametrize(
    "line",
    [
        "The council approved the budget.",
        "The meeting failed.",
        "The council will hear from Jane Smith.",
        "The council will discuss personnel.",
        "The council will review $90127 in spending.",
        "The council said “yes”.",
        "x" * 221,
    ],
)
def test_unsafe_prose(line):
    draft = DRAFTS["1097107"]
    with pytest.raises(ValueError):
        pilot.check(
            {**draft, "bullets": [line, draft["bullets"][1]]},
            ROWS[5]["agenda_text"],
            draft["sha256"],
        )


def test_hash_changes_and_switches(tmp_path, monkeypatch):
    settings = yaml.safe_load(Path("config/pilot.yaml").read_text())
    row = ROWS[5].copy()
    key = pilot.meeting_id(row["source"])
    original = Path("tests/fixtures/clerk-westerly-dec14_26dk2.htm").read_bytes()
    version = sha256(original).hexdigest()
    draft = {**DRAFTS[key], "sha256": version}
    (tmp_path / "drafts.json").write_text(json.dumps({key: draft}))
    monkeypatch.setattr(
        pilot.clerk, "candidates", lambda *_: ["https://example.org/agenda"]
    )

    def run(data):
        return pilot.replay(tmp_path, tmp_path, settings, lambda _: data)[key]

    row["agenda_text"] = pilot.clerk.extract(original, row)
    (tmp_path / "meetings.json").write_text(json.dumps([row]))
    assert "preview" in run(original)
    settings["content"]["preview"] = False
    assert "preview" not in run(original)
    settings["content"]["preview"] = True
    settings["towns"]["Westerly"]["enabled"] = False
    assert "preview" not in run(original)
    settings["towns"]["Westerly"]["enabled"] = True
    changed = run(original + b" ")
    assert changed["revised"] and len(changed["versions"]) == 2
    assert "preview" not in changed
    assert run(b"")["status"] == "source_only"
