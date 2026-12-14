import json
from pathlib import Path

from bs4 import BeautifulSoup

from sca.build.site import build_site

SITE_DATA = Path(__file__).parent / "fixtures/site"


def test_public_week(tmp_path):
    build_site(data=SITE_DATA, output=tmp_path)
    raw = (tmp_path / "meetings.json").read_bytes()
    assert raw == (tmp_path / "archive/2026-12-14/meetings.json").read_bytes()
    records = json.loads(raw)["meetings"]
    page = BeautifulSoup((tmp_path / "index.html").read_text(), "html.parser")
    assert [r["id"] for r in records] == [row["id"][8:] for row in page.select(".row")]
    assert any(r["joint_filings"] for r in records)
    assert all(r["start"].endswith("-05:00") for r in records)
    assert b"agenda_text" not in raw and b"fingerprint" not in raw
    assert any(r["lead"] is None for r in records)


def test_week_rollover_and_cancellation(tmp_path):

    folder = tmp_path / "data/2026-12-21"
    folder.mkdir(parents=True)
    row = json.loads((SITE_DATA / "2026-12-14/meetings.json").read_text())[0]
    row.update(date=folder.name, cancelled=True)
    (folder / "meetings.json").write_text(json.dumps([row]))
    from sca.summaries import meeting_id

    digest = {
        "week": folder.name,
        "worth_watching": [],
        "meetings": {
            meeting_id(row["source"]): {"status": "ready", "bullets": ["obsolete"]}
        },
    }
    (folder / "summaries.json").write_text(json.dumps(digest))
    import shutil

    shutil.copytree(SITE_DATA / "2026-12-14", folder.parent / "2026-12-14")
    build_site(data=folder.parent, output=tmp_path)
    [r] = json.loads((tmp_path / "meetings.json").read_text())["meetings"]
    detail = (tmp_path / "meetings" / r["id"] / "index.html").read_text()
    assert "Canceled" in detail and "obsolete" not in detail
    assert "Dec 21, 2026" in detail
    assert r["url"].endswith(f"/meetings/{r['id']}/")
    assert r["status"] == "cancelled" and r["lead"] is None and r["agenda"] is None
    assert (
        len(
            json.loads((tmp_path / "archive/2026-12-14/meetings.json").read_text())[
                "meetings"
            ]
        )
        == 48
    )


def test_notice_time_survives_rebuild(tmp_path):
    import shutil

    folder = tmp_path / "data/2026-12-14"
    shutil.copytree(SITE_DATA / "2026-12-14", folder)
    path = folder / "meetings.json"
    rows = json.loads(path.read_text())
    stamp = "2026-12-13T13:17:49+00:00"
    rows[0]["verified_at"] = stamp
    rows[1].pop("verified_at", None)
    path.write_text(json.dumps(rows))
    for _ in range(2):
        build_site(data=folder.parent, output=tmp_path)
        page = BeautifulSoup((tmp_path / "index.html").read_text(), "html.parser")
        assert "8:17 AM EST" in page.select_one(f'time[datetime="{stamp}"]').text
        assert "Check time unavailable" in page.text
        assert (
            json.loads((tmp_path / "meetings.json").read_text())["meetings"][0][
                "verified_at"
            ]
            == stamp
        )
