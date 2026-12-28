"""In-memory synthetic subscription simulator. No addresses or transport."""

import re

from sca.developments import normalize_id
from sca.topics import LABELS


class Preview:
    def __init__(self, towns, topics, projects):
        self.allowed = {("town", town) for town in towns}
        if topics["ready"]:
            self.allowed.update(
                ("topic", t["slug"])
                for t in topics["topics"]
                if t["count"] and t["slug"] in LABELS
            )
        for project in projects["developments"]:
            key = project["application_id"]
            if key and normalize_id(key) == key and project["town"] in towns:
                self.allowed.add(("project", project["town"], key))
        self.preferences = {}
        self.history = {}

    def edit(self, reader, choices):
        if not re.fullmatch(r"test-[0-9]+", reader):
            raise ValueError("Synthetic readers only")
        choices = set(choices)
        if not choices <= self.allowed:
            raise ValueError("Unverified preference")
        self.preferences[reader] = choices

    def unsubscribe(self, reader):
        self.preferences.pop(reader, None)

    def delete(self, reader):
        self.unsubscribe(reader)
        self.history.pop(reader, None)

    def simulate(self, event):
        town = event["town"]
        interests = {("town", town), ("project", town, event.get("application_id"))}
        interests.update(("topic", tag) for tag in event.get("tags", []))
        recipients = []
        for reader, choices in self.preferences.items():
            if not choices:
                continue
            seen = self.history.setdefault(reader, set())
            key = (town, event["filing"], event["revision"], event["kind"])
            followup = event["kind"] in {"correction", "cancellation"} and any(
                k[:2] == key[:2] for k in seen
            )
            if key not in seen and (choices & interests or followup):
                seen.add(key)
                recipients.append(reader)
        return recipients


def load_preferences(preview, payload):
    """Import only synthetic preferences, rechecking against the current catalog."""
    if not isinstance(payload, dict) or set(payload) != {"reader", "choices"}:
        raise ValueError("Unexpected preference fields")
    choices = payload["choices"]
    if not isinstance(choices, list) or not all(
        isinstance(c, list) and all(isinstance(s, str) for s in c) for c in choices
    ):
        raise ValueError("Invalid preferences")
    preview.edit(payload["reader"], [tuple(c) for c in choices])


def timeline_catalog(docket):
    """Private fixture for testing established topic slugs before #39 rollout."""
    town = "North Kingstown"
    return Preview(
        [town],
        {
            "ready": True,
            "topics": [
                {"slug": slug, "count": 1}
                for slug in ("environment", "utilities", "hearing")
            ],
        },
        {"developments": [{"town": town, "application_id": docket}]},
    )
