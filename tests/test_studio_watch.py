from sca.studio_watch import tick


def test_outage_overlap_recovery_and_stalled_version(tmp_path):
    def offline():
        assert tick(tmp_path, offline, 0)["status"] == "busy"
        raise OSError()

    assert tick(tmp_path, offline, 0)["next"] == 900
    assert tick(tmp_path, offline, 900)["next"] == 2700
    assert tick(tmp_path, offline, 1800)["status"] == "backoff"

    def online(version="a"):
        return {
            "queues": {"council_drafts": [{"sha256": version}]},
            "counts": {"council_drafts": 1},
        }

    assert tick(tmp_path, online, 2700)["status"] == "ok"
    assert "alert" in tick(tmp_path, online, 6300)
    assert "alert" not in tick(tmp_path, lambda: online("b"), 7200)


def test_trace_ignores_another_revision(monkeypatch):
    from sca import studio_trace

    monkeypatch.setattr(studio_trace, "approved", lambda row: True)
    doc = {
        "state": {"source": "https://example.org/?MeetingID=1"},
        "sha256": "new",
        "versions": [{"sha256": "new", "seen": "08:00"}],
    }
    reviews = [{"meeting_id": "1", "sha256": "new", "reviewed_at": "09:00"}]
    history = {("1", "new", "09:00"): ("10:00", "abc")}
    agendas = [{"meeting_id": "1", "sha256": "old", "live": "07:00"}]
    (row,) = studio_trace.traces([doc], reviews, agendas, history)
    assert row["merged"] == "10:00" and row["live"] is None
    agendas.append({"meeting_id": "1", "sha256": "new", "live": "11:00"})
    (row,) = studio_trace.traces([doc], reviews, agendas, history)
    assert row["live"] == "11:00"
