import json
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from bs4 import BeautifulSoup
from defusedxml import ElementTree

from sca.build.site import build_site
from sca.summaries import build

BASE = "https://example.org/digest/"

SITE_DATA = Path(__file__).parent / "fixtures/site"


def test_saved_week(tmp_path):
    build_site(data=SITE_DATA, output=tmp_path, base=BASE)
    week = "2026-12-14"
    source = json.loads((SITE_DATA / week / "summaries.json").read_text())
    path = tmp_path / f"archive/{week}/index.html"
    page = BeautifulSoup(path.read_text(), "html.parser")
    assert len(page.select(".chips button")) == 10
    assert len(page.select(".row")) == 48  # one joint session is a single row
    assert len(page.select(".row.hot")) == len(page.select(".picks li")) == 4
    assert len(page.select("details.row")) == 45
    assert (
        "zoning enforcement decision" in page.select_one("#meeting-1096915 .gist").text
    )
    assert {r["id"] for r in page.select(".row.bare")} == {
        "meeting-1096441",
        "meeting-1096587",
        "meeting-1097144",
    }
    assert (
        page.title.text == "South County Agenda · Rhode Island · December 14–20, 2026"
    )
    assert (
        page.select_one('meta[property="og:title"]')["content"]
        == "South County Agenda · Rhode Island · December 14–20, 2026"
    )
    assert "Washington County, Rhode Island" in page.select_one(".tagline").text
    follow = page.select_one(".hero .follow")
    assert follow and "calendar.ics" in str(follow) and "feed.xml" in str(follow)
    assert "Unofficial" in page.footer.text
    assert "unofficial" in page.select_one("#about").text
    assert "No meetings were listed for Exeter that week." in page.text
    assert not re.search(r"\bofficial\b", page.text, re.IGNORECASE)
    assert not re.search(r"\b0\d{4}\b|, RI\b", page.select_one("#week").text)
    assert page.select_one('link[rel="canonical"]')["href"] == f"{BASE}archive/{week}/"
    for card in page.select(".picks a"):
        assert page.select_one(card["href"])["class"] == ["row", "hot"]
    for row in page.select(".row"):
        entry = source["meetings"][row["id"].removeprefix("meeting-")]
        assert row.select_one("a.src")["href"] == entry["agenda_url"]
        bullets = entry.get("bullets", [])
        shown = [li.text for li in row.select("li")]
        if bullets:  # the lead sentence sits in the row, the rest open below it
            shown.append(row.select_one(".gist").text)
        assert sorted(shown) == sorted(bullets)
    for link in page.select("a[href],link[href]"):
        url = urlsplit(link["href"])
        if not url.scheme:
            assert (path.parent / url.path).exists()
            if url.fragment:
                assert page.find(id=url.fragment)


def test_joint_session_labels_and_shorter_names(tmp_path):
    build_site(data=SITE_DATA, output=tmp_path, base=BASE)
    page = BeautifulSoup((tmp_path / "index.html").read_text(), "html.parser")
    joint = page.select_one("#meeting-1097107").find_parent(class_="row")
    assert joint.select_one(".who").text == "School Committee and Town Council"
    links = [a["href"] for a in joint.select("a.btn")]
    assert len(links) == 2 and len(set(links)) == 2
    # Two councils that meet at different times stay separate rows.
    for separate in ("#meeting-1097146", "#meeting-1097010"):
        assert "row" in page.select_one(separate)["class"]
    short = page.find(
        class_="who", string="School Committee budget and finance subcommittee"
    )
    assert short["title"].endswith("Budget and Finance Advisory Sub-Committee")
    tags = {t.text for t in page.select(".tag")}
    assert tags == {"Budget", "Proposed spending", "Possible vote"}
    source = json.loads((SITE_DATA / "2026-12-14/summaries.json").read_text())[
        "meetings"
    ]
    for row in page.select(".row"):
        flags = source[row["id"].removeprefix("meeting-")].get("flags", [])
        for tag in row.select(".tag"):
            flag = {"Budget": "budget", "Proposed spending": "money"}.get(
                tag.text, "vote"
            )
            assert flag in flags


def test_town_pages_feeds_calendars_and_search(tmp_path):
    build_site(data=SITE_DATA, output=tmp_path, base=BASE)
    towns = BeautifulSoup((tmp_path / "towns/index.html").read_text(), "html.parser")
    assert len(towns.select(".townlist a")) == 9
    page = BeautifulSoup(
        (tmp_path / "towns/north-kingstown/index.html").read_text(), "html.parser"
    )
    assert (
        page.title.text == "North Kingstown, RI public meetings · South County Agenda"
    )
    rows = page.select(".row")
    assert rows and {row["data-town"] for row in rows} == {"North Kingstown"}
    assert not re.search(r"\bofficial\b", page.text, re.IGNORECASE)
    for link in page.select("a[href],link[href]"):
        url = urlsplit(link["href"])
        if not url.scheme:
            assert (tmp_path / "towns/north-kingstown" / url.path).resolve().exists()
    quiet = (tmp_path / "towns/exeter/index.html").read_text()
    assert (
        "No meetings were listed for Exeter" in quiet and "opengov.sos.ri.gov" in quiet
    )

    feed = ElementTree.parse(tmp_path / "towns/north-kingstown/feed.xml")
    guids = [node.text for node in feed.findall("./channel/item/guid")]
    assert len(guids) == len(set(guids)) == len(rows)
    assert all(guid.startswith("meeting-") for guid in guids)

    one = (tmp_path / "cal/1097146.ics").read_bytes().decode()
    assert one.count("BEGIN:VEVENT") == 1 and "\r\n" in one
    assert "DTSTART:20261214T230000Z" in one  # 6:00 PM Eastern
    assert "DTEND:20261215T000000Z" in one  # a one-hour placeholder
    assert "placeholder" in one.replace("\r\n ", "")
    assert "UID:meeting-1097146@southcounty-agenda" in one
    assert "will not update" in one.replace("\r\n ", "")
    assert all(len(line.encode()) <= 75 for line in one.split("\r\n"))
    county = (tmp_path / "calendar.ics").read_text()
    town = (tmp_path / "towns/north-kingstown/calendar.ics").read_text()
    assert county.count("BEGIN:VEVENT") == 48
    assert town.count("BEGIN:VEVENT") == len(rows)
    assert "CANCELLED" not in county

    index = json.loads((tmp_path / "search.json").read_text())
    assert len(index) == 48
    hit = next(e for e in index if "snow shoveling" in e["find"])
    assert hit["title"] == "South Kingstown Town Council"
    assert (tmp_path / hit["url"].split("#")[0]).exists()
    assert set(index[0]) == {"url", "title", "when", "text", "find"}
    assert "Covers December 14" in (tmp_path / "search/index.html").read_text()


def test_weekend_archive_and_escaping(tmp_path):
    data = tmp_path / "data"
    site = tmp_path / "site"
    for monday, sunday in [("2026-12-21", "2026-12-27"), ("2026-12-28", "2027-01-03")]:
        folder = data / monday
        folder.mkdir(parents=True)
        row = {
            "date": sunday,
            "time": "09:30",
            "body": "Westerly <script> & Board",
            "town": "Westerly",
            "agenda_url": None,
            "agenda_text": None,
            "location": None,
            "source": "https://example.org/?MeetingID=1",
        }
        (folder / "meetings.json").write_text(json.dumps([row]))
        build(folder)
    assert build_site(data, site, BASE) == 2
    html = (site / "index.html").read_text()
    assert "December 28, 2026 – January 3, 2027" in html
    assert 'id="day-6"' in html and 'id="day-5"' not in html
    assert "&lt;script&gt; &amp; Board" in html
    assert 'href="https://example.org/?MeetingID=1"' in html
    assert (site / "archive/2026-12-21/index.html").exists()
    rss = ElementTree.parse(site / "feed.xml")
    assert [node.text for node in rss.findall("./channel/item/guid")] == [
        BASE + "archive/2026-12-28/",
        BASE + "archive/2026-12-21/",
    ]
    row["agenda_url"] = "javascript:alert(1)"
    (folder / "meetings.json").write_text(json.dumps([row]))
    with pytest.raises(ValueError, match="web URL"):
        build_site(data, site, BASE)


def test_cancelled_meeting_is_marked_not_dropped(tmp_path):
    data = tmp_path / "data"
    shutil.copytree(
        SITE_DATA / "2026-12-14", data / "2026-12-14", ignore=lambda *_: ["raw"]
    )
    path = data / "2026-12-14/meetings.json"
    rows = json.loads(path.read_text())
    row = next(r for r in rows if r["source"].endswith("=1097146"))
    council = {"1097146": "north-kingstown/2026-12-14-1800/index.html"}
    row["cancelled"] = True
    path.write_text(json.dumps(rows))
    build_site(data, tmp_path / "site", BASE, councils=True, published=council)
    page = BeautifulSoup((tmp_path / "site/index.html").read_text(), "html.parser")
    shown = page.select_one("#meeting-1097146")
    assert shown["class"] == ["row", "bare", "off"]
    assert not shown.select("a.council")
    assert "Canceled" in shown.text and not shown.select("li")
    assert shown.select_one("a.src")["href"] == row["source"]
    assert not page.select('.picks a[href="#meeting-1097146"]')
    event = (tmp_path / "site/cal/1097146.ics").read_text()
    assert "STATUS:CANCELLED" in event and "SUMMARY:Canceled: " in event
    feed = (tmp_path / "site/towns/north-kingstown/feed.xml").read_text()
    assert "<title>Canceled: Town Council" in feed


def test_weekly_rows_link_only_to_published_council_filing_ids(tmp_path):
    joint = "westerly/2026-12-14-1730/index.html"
    evening = "westerly/2026-12-14-1800/index.html"
    published = {"1097107": joint, "1097106": evening}
    for councils, pages in [(False, published), (True, {}), (True, {"9999999": joint})]:
        build_site(
            data=SITE_DATA,
            output=tmp_path,
            councils=councils,
            published=pages,
        )
        page = BeautifulSoup((tmp_path / "index.html").read_text(), "html.parser")
        assert not page.select(".row a.council")

    build_site(
        data=SITE_DATA,
        output=tmp_path,
        councils=True,
        published=published,
    )
    for file, root in [
        ("index.html", ""),
        ("archive/2026-12-14/index.html", "../../"),
        ("towns/westerly/index.html", "../../"),
    ]:
        page = BeautifulSoup((tmp_path / file).read_text(), "html.parser")
        assert len(page.select(".row a.council")) == 2
        # The 5:30 council filing is nested inside the school committee row.
        combined = page.select_one("#meeting-1097049")
        assert combined.select_one("#meeting-1097107")
        assert len(combined.select("a.btn")) == 2
        assert combined.select_one("a.council")["href"] == root + "council/" + joint
        later = page.select_one("#meeting-1097106")
        assert later.select_one("a.council")["href"] == root + "council/" + evening
        assert later.select_one("a.src")["href"].startswith("https://")


def test_day_text(tmp_path):
    from datetime import date

    from sca.build.site import load_week

    build_site(data=SITE_DATA, output=tmp_path)
    for path in (
        "index.html",
        "archive/2026-12-14/index.html",
        "towns/north-kingstown/index.html",
    ):
        page = BeautifulSoup((tmp_path / path).read_text(), "html.parser")
        assert page.select("h3.day")
        for heading in page.select("h3.day"):
            day = date.fromisoformat(heading.time["datetime"])
            assert heading.text.startswith(f"{day:%A, %B %-d, %Y} ")

    folder = tmp_path / "2026-12-28"
    folder.mkdir()
    (folder / "meetings.json").write_text("[]")
    digest = folder / "summaries.json"
    digest.write_text(
        json.dumps({"week": folder.name, "meetings": {}, "worth_watching": []})
    )
    assert load_week(digest)["days"][4]["label"] == "Friday, January 1, 2027"


def test_date_conflict_requires_matching_filing_and_document(tmp_path):
    data = tmp_path / "data"
    shutil.copytree(SITE_DATA, data)
    folder = data / "2026-12-14"
    saved = json.loads((folder / "summaries.json").read_text())["meetings"]
    report = []
    for key in ("1096441", "1096587"):
        row = saved[key]
        url = row["agenda_url"] if key == "1096441" else "old.pdf"
        report.append(
            {
                "source": row["source"],
                "date": row["date"],
                "platform": None,
                "errors": [{"url": url, "error": "First date in document differs"}],
            }
        )
    (folder / "agendas.json").write_text(json.dumps(report))
    output = tmp_path / "site"
    build_site(data=data, output=output, base=BASE)
    warning = "The posted document and state notice show different dates."
    archive = BeautifulSoup(
        (output / "archive/2026-12-14/index.html").read_text(), "html.parser"
    )
    assert [r["id"] for r in archive.select(".row") if warning in r.text] == [
        "meeting-1096441"
    ]
    assert warning in (output / "meetings/1096441/index.html").read_text()
    assert warning not in (output / "meetings/1096587/index.html").read_text()


def test_cautions_reach_every_public_format(tmp_path):
    """#204: an annual calendar, a date conflict and two ordinary filings."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from sca.build.public import ANNUAL, CONFLICT

    data = tmp_path / "data"
    shutil.copytree(SITE_DATA, data)
    folder = data / "2026-12-14"
    saved = json.loads((folder / "summaries.json").read_text())["meetings"]
    # 1097144: the state marks it an annual calendar and its document names
    # another date. 1096441: another date only. 1096587: unreadable, no mark.
    # 1097146: an agenda that was read.
    yearly, flagged = saved["1097144"], saved["1096441"]
    read = saved["1097146"]
    report = [
        {
            "source": row["source"],
            "date": row["date"],
            "platform": None,
            "errors": [
                {
                    "url": row["agenda_url"],
                    "error": "First date in document 'January 26' differs",
                }
            ],
        }
        for row in (yearly, flagged)
    ]
    (folder / "agendas.json").write_text(json.dumps(report))
    path = folder / "meetings.json"
    rows = json.loads(path.read_text())
    for row in rows:
        if row["source"] in (yearly["source"], read["source"]):
            # On a read agenda the mark changes nothing a reader sees.
            row["annual_calendar"] = True
    path.write_text(json.dumps(rows))
    out = tmp_path / "site"
    now = datetime(2026, 12, 13, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    build_site(data=data, output=out, base=BASE, now=now)
    assert "agenda" not in CONFLICT and "posted document" in CONFLICT
    assert "annual calendar" in ANNUAL and "agenda" not in ANNUAL
    cautions = {"1097144": ANNUAL, "1096441": CONFLICT}
    labels = {
        "1097144": "posted schedule",
        "1096441": "posted document",
        "1096587": "agenda",
        "1097146": "agenda",
    }

    def unfold(path):
        return (out / path).read_bytes().decode().replace("\r\n ", "")

    def soup(path):
        return BeautifulSoup((out / path).read_text(), "html.parser")

    # Weekly listing and meeting pages: the link names what the document is.
    week = soup("archive/2026-12-14/index.html")
    for key, label in labels.items():
        row = week.select_one(f"#meeting-{key}")
        assert row.select_one("a.src").text.strip(" ↗") == "View " + label
        page = soup(f"meetings/{key}/index.html").select_one("article")
        assert page.find("a", href=saved[key]["agenda_url"]).text == "View " + label
        for text in (ANNUAL, CONFLICT):
            assert (text in row.text) == (cautions.get(key) == text)
            assert (text in page.text) == (cautions.get(key) == text)
    assert "No preview." in week.select_one("#meeting-1096587").text
    assert week.select_one("details#meeting-1097146")

    # Coming up: the caution sits beside a link that is not called an agenda.
    page = soup("coming-up/index.html")
    for key, label in labels.items():
        row = page.find("a", href=saved[key]["source"]).parent
        link = row.find("a", href=saved[key]["agenda_url"])
        assert link.text == label.capitalize()
        assert (row.find("i").text if row.find("i") else None) == cautions.get(key)

    # Search shows the caution without making its words searchable.
    index = {
        e["url"].split("meeting-")[1]: e
        for e in json.loads((out / "search.json").read_text())
    }
    for key, text in cautions.items():
        assert index[key]["text"] == text
        assert "organizer" not in index[key]["find"]
    assert index["1096587"]["text"] == ""
    assert "organizer" not in index["1097146"]["text"] and index["1097146"]["text"]

    # The export keeps the notice's date and status and says why to take care.
    records = {
        r["id"]: r for r in json.loads((out / "meetings.json").read_text())["meetings"]
    }
    for key in labels:
        r = records[key]
        assert r["caution"] == cautions.get(key)
        assert r["status"] == "scheduled"
        assert r["start"] == f"{saved[key]['date']}T{saved[key]['time']}:00-05:00"
        assert r["agenda"] == saved[key]["agenda_url"]
        assert r["date_conflict"] == (key in cautions)
        assert r["annual_calendar"] == (key in ("1097144", "1097146"))
    assert {k for k, r in records.items() if r["caution"]} == set(cautions)

    # Structured data states no status for a caution and keeps the others.
    graph = json.loads(
        soup("index.html").select_one('script[type="application/ld+json"]').string
    )["@graph"]
    events = {e["url"].rstrip("/").rsplit("/", 1)[1]: e for e in graph}
    for key, e in events.items():
        if key in cautions:
            assert "eventStatus" not in e and e["description"] == cautions[key]
        else:
            assert e["eventStatus"].endswith("EventScheduled")
            assert "organizer" not in e.get("description", "")
        assert e["startDate"] == records[key]["start"]
    one = json.loads(
        soup("meetings/1097144/index.html")
        .select_one('script[type="application/ld+json"]')
        .string
    )["@graph"]
    assert [e["description"] for e in one] == [ANNUAL]

    # Calendars mark both tentative. Nothing is dropped and no date is changed.
    county = unfold("calendar.ics")
    blocks = county.split("BEGIN:VEVENT")[1:]
    assert len(blocks) == 48
    for key, text in cautions.items():
        [event] = [b for b in blocks if f"UID:meeting-{key}@" in b]
        assert "STATUS:TENTATIVE" in event and "SUMMARY:Date unconfirmed: " in event
        assert text.replace(",", "\\,") in event  # commas are escaped
    assert "DTSTART:20261214T230000Z" in next(b for b in blocks if "1096441@" in b)
    assert county.count("STATUS:TENTATIVE") == 2
    assert "TENTATIVE" not in unfold("towns/richmond/calendar.ics")
    assert "TENTATIVE" not in unfold("cal/1097146.ics")

    # Town RSS names the caution in the title and the description.
    for town, key in (("new-shoreham", "1097144"), ("hopkinton", "1096441")):
        feed = ElementTree.fromstring((out / f"towns/{town}/feed.xml").read_text())
        item = feed.find(f"./channel/item[guid='meeting-{key}']")
        assert item.findtext("title").startswith("Date unconfirmed: ")
        assert item.findtext("description").startswith(cautions[key])
    feed = ElementTree.fromstring((out / "towns/richmond/feed.xml").read_text())
    item = feed.find("./channel/item[guid='meeting-1096587']")
    assert not item.findtext("title").startswith("Date unconfirmed")
    assert item.findtext("description").startswith("No preview. See the posting.")


def test_week_labels_and_earlier_weeks_reflect_build_date(tmp_path):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    # Finished weeks only. A newly collected week must not change this test.
    data = tmp_path / "data"
    for week in ("2026-12-14", "2026-12-21"):
        shutil.copytree(
            Path("data") / week, data / week, ignore=shutil.ignore_patterns("raw")
        )
    shutil.copy("data/history.json", data)
    eastern = ZoneInfo("America/New_York")
    for name, stamp, expected_kicker, expected_towns in [
        (
            "sat",
            datetime(2026, 12, 19, 10, 45, tzinfo=eastern),
            "Next week",
            "next week",
        ),
        ("mon", datetime(2026, 12, 21, 9, 0, tzinfo=eastern), "This week", "this week"),
        (
            "later",
            datetime(2026, 12, 29, 9, 0, tzinfo=eastern),
            "Latest week",
            "that week",
        ),
    ]:
        out = tmp_path / name
        build_site(data=data, output=out, base=BASE, now=stamp)
        home = BeautifulSoup((out / "index.html").read_text(), "html.parser")
        assert home.select_one(".kicker").text.startswith(
            f"{expected_kicker} · South County town meetings"
        )
        assert f"{expected_towns}." in home.select_one(".quiet").text
        towns_text = (out / "towns/index.html").read_text()
        assert f"meetings {expected_towns}" in towns_text
        if expected_towns != "this week":
            assert "this week" not in towns_text.lower()
        town_page = BeautifulSoup(
            (out / "towns/narragansett/index.html").read_text(), "html.parser"
        )
        assert town_page.select_one("#week-h").text == expected_kicker
        # Home footer lists only earlier weeks, never the latest week as past.
        headings = [h.text for h in home.select("#about h3")]
        assert "Earlier weeks" in headings and "Past weeks" not in headings
        earlier_links = [
            a["href"] for a in home.select("#about ul.archive")[-1].select("a")
        ]
        assert "archive/2026-12-14/index.html" in earlier_links
        assert "archive/2026-12-21/index.html" not in earlier_links
        # Top navigation and hero week bar expose past records above the fold.
        nav_links = {a.text: a["href"] for a in home.select("header nav a")}
        assert nav_links["Weekly"] == "index.html"
        assert nav_links["Records"] == "history/index.html"
        weeknav_links = [a["href"] for a in home.select(".hero .weeknav a")]
        assert "archive/2026-12-14/index.html" in weeknav_links
        assert "archive/index.html" in weeknav_links
        # Dedicated /archive/ index lists earlier weeks cleanly.
        archive_index = BeautifulSoup(
            (out / "archive/index.html").read_text(), "html.parser"
        )
        assert archive_index.select_one("h1").text == "Past meetings"
        assert not re.search(r"\bofficial\b", archive_index.text, re.IGNORECASE)
        assert "2026-12-14/index.html" in [
            a["href"] for a in archive_index.select(".townlist a")
        ]
        assert f"{BASE}archive/" in (out / "sitemap.xml").read_text()
        # Archive page lists all weeks and links forward to the latest week.
        archive = BeautifulSoup(
            (out / "archive/2026-12-14/index.html").read_text(), "html.parser"
        )
        assert "All weeks" in [h.text for h in archive.select("#about h3")]
        archive_weeknav = [a["href"] for a in archive.select(".hero .weeknav a")]
        assert "../../index.html" in archive_weeknav
        assert "../../archive/index.html" in archive_weeknav
        # Search page covers all weeks without calling upcoming meetings past.
        search = (out / "search/index.html").read_text()
        assert "<h1>Search meetings</h1>" in search
        assert "<h2>All weeks</h2>" in search
        assert "Past weeks" not in search and "Search past" not in search


def test_pending_weekly_row_uses_published_council_preview(tmp_path):
    data = tmp_path / "data"
    folder = data / "2026-12-21"
    folder.mkdir(parents=True)
    rows = [
        {
            "town": "Narragansett",
            "body": "Narragansett Town Council",
            "date": "2026-12-21",
            "time": "18:00",
            "location": "25 Fifth Avenue, Narragansett, RI, 02882",
            "agenda_url": "https://example.org/a.pdf",
            "agenda_text": "Annual work session on FY 2028 budget",
            "source": "https://example.org/?MeetingID=1097441",
            "cancelled": False,
            "verified_at": "2026-12-19T13:46:03+00:00",
        },
        {
            "town": "North Kingstown",
            "body": "North Kingstown Town Council",
            "date": "2026-12-21",
            "time": "19:00",
            "location": "80 Boston Neck Road, North Kingstown, RI, 02852",
            "agenda_url": "https://example.org/b.pdf",
            "agenda_text": "Regular council agenda",
            "source": "https://example.org/?MeetingID=1097999",
            "cancelled": False,
            "verified_at": "2026-12-19T13:46:03+00:00",
        },
    ]
    (folder / "meetings.json").write_text(json.dumps(rows))
    build(folder)  # Both start at status="review" (pending weekly summary)

    published = {
        "1097441": "narragansett/2026-12-21-1800/index.html",
        "1097999": "north-kingstown/2026-12-21-1900/index.html",
    }
    council_previews = {
        "1097441": {
            "overview": [
                "Councilors hold their annual work session with the School Committee on the fiscal year 2027-2028 budget.",
                "No final budget vote is scheduled at the work session.",
            ],
            "label": "AI preview · written Dec. 18, 2026 from the agenda retrieved Dec. 18, 2026 (version 95403c07) · may contain errors · not a record of what happened",
        }
    }

    out = tmp_path / "live"
    build_site(
        data=data,
        output=out,
        base=BASE,
        councils=True,
        published=published,
        council_previews=council_previews,
    )
    page = BeautifulSoup((out / "index.html").read_text(), "html.parser")
    narr = page.select_one("#meeting-1097441")
    assert narr.name == "details"
    assert "No preview yet" not in narr.text
    assert "annual work session with the School Committee" in narr.text
    assert "version 95403c07" in narr.text
    assert narr.select_one("a.council")["href"] == "council/" + published["1097441"]
    # A council page without a reviewed preview still says "No preview yet."
    nk = page.select_one("#meeting-1097999")
    assert nk.name == "div" and "No preview yet." in nk.text
    # Public JSON and JSON-LD agree on the fallback lead.
    records = {
        r["id"]: r for r in json.loads((out / "meetings.json").read_text())["meetings"]
    }
    assert records["1097441"]["lead"] == council_previews["1097441"]["overview"][0]
    assert records["1097999"]["lead"] is None
    # Before the council gate passes, no council preview appears.
    gated = tmp_path / "gated"
    build_site(
        data=data,
        output=gated,
        base=BASE,
        councils=False,
        published=published,
        council_previews=council_previews,
    )
    gated_page = BeautifulSoup((gated / "index.html").read_text(), "html.parser")
    assert "No preview yet." in gated_page.select_one("#meeting-1097441").text
