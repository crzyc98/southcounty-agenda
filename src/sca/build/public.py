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
            {"id": other["id"], "body": other["body"], "source": other["source"]}
            for other in m["also"]
        ],
    }
