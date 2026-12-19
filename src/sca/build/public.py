"""Allowlisted fields from rendered listings, never raw collection records."""

# Shown wherever a listing's posted document gives a different date than its
# state notice. The site cannot tell which one is right.
CONFLICT = (
    "The agenda and state notice show different dates."
    " Confirm the meeting time with the organizer before attending."
)


def public_record(m, base):
    return {
        "id": m["id"],
        "town": m["town"],
        "body": m["full"],
        "start": m["start"].isoformat(),
        "location": m["location"],
        "status": "cancelled" if m["cancelled"] else "scheduled",
        "date_conflict": m["date_conflict"],
        "lead": m["lead"],
        "source": m["source"],
        "agenda": m["url"] if m["link"] == "View agenda" else None,
        "url": f"{base}meetings/{m['id']}/",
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
        "sameAs": [record["source"], *(f["source"] for f in record["joint_filings"])],
    }
    # Schema.org has no status for an unconfirmed date, so a conflict states none.
    if not record["date_conflict"]:
        item["eventStatus"] = "https://schema.org/" + status
    if record["location"]:
        item["location"] = {"@type": "Place", "name": record["location"]}
    if record["date_conflict"]:
        item["description"] = CONFLICT
    elif record["lead"]:
        item["description"] = record["lead"]
    return item


def event_graph(meetings):
    return {
        "@context": "https://schema.org",
        "@graph": [event(m["public"]) for m in meetings],
    }
