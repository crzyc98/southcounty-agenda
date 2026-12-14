"""Allowlisted fields from rendered listings, never raw collection records."""


def public_record(m, base):
    return {
        "id": m["id"],
        "town": m["town"],
        "body": m["full"],
        "start": m["start"].isoformat(),
        "location": m["location"],
        "status": "cancelled" if m["cancelled"] else "scheduled",
        "lead": m["lead"],
        "source": m["source"],
        "agenda": m["url"] if m["link"] == "View agenda" else None,
        "url": f"{base}archive/{m['week']}/#meeting-{m['id']}",
        "verified_at": m.get("verified_at"),
        "joint_filings": [
            {
                "id": other["id"],
                "body": other["body"],
                "source": other["source"],
                "verified_at": other["verified_at"],
            }
            for other in m["also"]
        ],
    }


def event(record):
    name = record["body"]
    if record["town"] not in name:
        name = f"{record['town']} {name}"
    status = "EventCancelled" if record["status"] == "cancelled" else "EventScheduled"
    item = {
        "@type": "Event",
        "@id": record["source"],
        "name": name,
        "url": record["url"],
        "startDate": record["start"],
        "eventStatus": "https://schema.org/" + status,
        "sameAs": [record["source"], *(f["source"] for f in record["joint_filings"])],
    }
    if record["location"]:
        item["location"] = {"@type": "Place", "name": record["location"]}
    if record["lead"]:
        item["description"] = record["lead"]
    return item


def event_graph(meetings):
    return {
        "@context": "https://schema.org",
        "@graph": [event(m["public"]) for m in meetings],
    }
