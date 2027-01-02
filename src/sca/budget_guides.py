"""Plain-language town budget pages, shown only while their review still matches.

`pilot/budget-guides.json` holds the wording and the figures copied from town
documents. Sums, changes and shares are computed here. An independent model
confirms every claim, and the review is bound to the exact content, so any later
edit hides the page until it is reviewed again. See docs/budgets.md.
"""

import argparse
import json
import re
from datetime import date
from pathlib import Path

from sca.budgets import FISCAL_YEAR, format_usd
from sca.build.site import web_url
from sca.daily import independent, load, save
from sca.recaps import digest

STATE = Path("pilot/budget-guides.json")
SLUG = re.compile(r"^[a-z]+(?:-[a-z]+)*-fy20\d{2}$")


def dollars(amount, cents=False):
    return f"${amount:,.2f}" if cents else format_usd(amount)


def year_label(fiscal_year, offset=0):
    """FY2027 runs from July 2026 to June 2027, shown as 2026–27."""
    end = int(fiscal_year[2:]) + offset
    return f"{end - 1}–{end % 100:02}"


def long_day(value):
    day = date.fromisoformat(value)
    return f"{day:%B} {day.day}, {day.year}"


def content(guide):
    """Everything the reviewer vouches for."""
    return {key: value for key, value in guide.items() if key != "review"}


def view(guide, today):
    """Compute the page from the saved figures. Raise if they do not add up."""
    fiscal_year = guide["fiscal_year"]
    if not FISCAL_YEAR.fullmatch(fiscal_year) or not SLUG.fullmatch(guide["slug"]):
        raise ValueError("Invalid budget page address or fiscal year")
    for source in guide["sources"]:
        web_url(source["url"])
    total = guide["total"]
    rows = guide["spending"]
    for stage in ("prior", "proposed", "adopted"):
        if sum(row[stage] for row in rows if stage in row) > total[stage]:
            raise ValueError(f"Spending rows exceed the {stage} total")

    growth = [
        (row["name"], row["adopted"] - row["prior"]) for row in rows if row["compare"]
    ]
    change = total["adopted"] - total["prior"]
    growth.append(("Everything else, combined", change - sum(v for _, v in growth)))
    largest = max(v for _, v in growth)
    if min(v for _, v in growth) < 0:
        raise ValueError("The increase chart cannot show a cut")
    shares = [(row["name"], row["adopted"]) for row in rows]
    shares.append(("Everything else", total["adopted"] - sum(v for _, v in shares)))
    widest = max(v for _, v in shares)

    compared = [
        *guide["revenue"],
        *(row for row in rows if row["compare"]),
        {"name": "Total budget", **total},
    ]
    calculator = guide["calculator"]
    credit = max(e["current"] for e in calculator["exemptions"])
    return {
        **guide,
        "prior_label": year_label(fiscal_year, -1),
        "current_label": year_label(fiscal_year),
        "checked_label": long_day(guide["checked"]),
        "reviewed_label": long_day(guide["review"]["date"])
        if guide.get("review")
        else None,
        "growth": [
            {
                "name": n,
                "amount": "+" + dollars(v),
                "width": round(v / largest * 100, 1),
            }
            for n, v in growth
        ],
        "shares": [
            {
                "name": n,
                "amount": dollars(v / total["adopted"] * 100, cents=True),
                "width": round(v / widest * 100, 1),
            }
            for n, v in shares
        ],
        "table": [
            {
                "name": row["name"],
                "prior": dollars(row["prior"], row.get("cents", False)),
                "proposed": dollars(row["proposed"], row.get("cents", False)),
                "adopted": dollars(row["adopted"], row.get("cents", False)),
                "moved": row["adopted"] != row["proposed"],
            }
            for row in compared
        ],
        "credits": [
            {
                **e,
                "prior_display": dollars(e["prior"], cents=True),
                "current_display": dollars(e["current"], cents=True),
                "prior_width": round(e["prior"] / credit * 100, 1),
                "current_width": round(e["current"] / credit * 100, 1),
            }
            for e in calculator["exemptions"]
        ],
        "median_display": f"{calculator['median']:,}",
        "schedule": [
            {
                "label": row.get("label") or long_day(row["date"]),
                "text": row["text"],
                "next": date.fromisoformat(row["date"]) >= today,
            }
            for row in guide["dates"]
        ],
    }


def claims(guide):
    """Number every statement a reader sees, including the computed ones."""
    page = view(guide, date.fromisoformat(guide["checked"]))
    calculator = guide["calculator"]
    found = [
        guide["heading"],
        guide["lede"],
        guide["adoption"],
        "Home tax rate per $1,000: {} in {}, {} in {}".format(
            calculator["prior_rate"],
            page["prior_label"],
            calculator["rate"],
            page["current_label"],
        ),
        f"Median home value for {page['prior_label']}: ${page['median_display']}",
        f"Homestead exemption: {calculator['homestead_percent']}% off assessed value",
        calculator["note"],
    ]
    found += [
        f"Exemption, {e['name']}: {e['prior_display']} in tax in"
        f" {page['prior_label']}, {e['current_display']} in {page['current_label']}"
        for e in page["credits"]
    ]
    for part in ("exemption_section", "growth_section", "share_section"):
        found += [guide[part]["heading"], *guide[part]["text"]]
    found += [
        f"{r['name']}: {r['amount']} compared with {page['prior_label']}"
        for r in page["growth"]
    ]
    found += [f"{r['name']}: {r['amount']} of every $100" for r in page["shares"]]
    found += [
        f"{r['name']}: {r['prior']} in {page['prior_label']}, {r['proposed']}"
        f" proposed, {r['adopted']} adopted"
        for r in page["table"]
    ]
    for part in [guide["table_section"], *guide["asides"]]:
        found += [part["heading"], *part["text"]]
    found += [f"{r['label']}: {r['text']}" for r in page["schedule"]]
    found += [
        f"Source: {s['label']} {s['detail']} ({s['url']})" for s in guide["sources"]
    ]
    found += guide["source_notes"]
    return [{"id": n, "claim": text} for n, text in enumerate(found, 1)]


def packet(guide):
    return {
        "slug": guide["slug"],
        "sha256": digest(content(guide)),
        "drafter": guide["drafter"],
        "claims": claims(guide),
    }


def accept(guide, review):
    """Record a review only if an independent model confirmed every claim."""
    expected = packet(guide)
    if review.get("sha256") != expected["sha256"]:
        raise ValueError("The review covers different content")
    if not independent(guide["drafter"], review.get("reviewer") or ""):
        raise ValueError("The reviewer must be a different automated model")
    verdicts = review.get("claims") or []
    if [v.get("id") for v in verdicts] != [c["id"] for c in expected["claims"]]:
        raise ValueError("The review must answer every claim once, in order")
    failed = [v["id"] for v in verdicts if v.get("supported") is not True]
    if failed or review.get("problems"):
        raise ValueError(f"Not confirmed: {failed or review['problems']}")
    day = date.fromisoformat(review["date"]).isoformat()
    return {
        **content(guide),
        "review": {
            "reviewer": review["reviewer"],
            "date": day,
            "sha256": expected["sha256"],
            "claims": len(verdicts),
        },
    }


def public(guides, settings, today):
    """Pages fit to show. Anything unreviewed, edited or inconsistent is left out."""
    pages = []
    for guide in guides:
        try:
            review = guide["review"]
            if (
                settings["towns"][guide["town"]]["enabled"]
                and review["sha256"] == digest(content(guide))
                and independent(guide["drafter"], review["reviewer"])
            ):
                pages.append(view(guide, today))
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(pages, key=lambda p: (p["fiscal_year"], p["town"]), reverse=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("packet", "accept"):
        command = sub.add_parser(name)
        command.add_argument("slug")
        command.add_argument("--state", type=Path, default=STATE)
        if name == "accept":
            command.add_argument("--review", type=Path, required=True)
    args = parser.parse_args()
    guides = load(args.state, [])
    index = next((i for i, g in enumerate(guides) if g["slug"] == args.slug), None)
    if index is None:
        parser.error(f"No budget page called {args.slug}")
    if args.command == "packet":
        print(json.dumps(packet(guides[index]), ensure_ascii=False, indent=2))
        return
    guides[index] = accept(guides[index], json.loads(args.review.read_text()))
    save(args.state, guides)
    print(f"Saved the review of {args.slug}.")


if __name__ == "__main__":
    main()
