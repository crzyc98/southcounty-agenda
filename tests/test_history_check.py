import json

import httpx
import pytest

from sca import history_check as hc
from sca.local_triage import LoopbackMLXConfig


def judge(summary, evidence="Approved a truck.", **replies):
    def ask(system, text, shape):
        if system == hc.FACTS:
            side = "source" if text == evidence else "claimed"
            return {"outcome": "approved", "conditions": []} | replies.get(side, {})
        if system == hc.VOTE:
            return {"vote_wrong": replies.get("vote_wrong", False)}
        empty = {"wrong": [], "missing": [], "too_vague": False}
        return empty | replies.get("direct", {})

    return hc.problems("approval", evidence, summary, "5-0", ask)


def test_every_disagreement_refuses_a_summary():
    good = "Truck: it was approved."
    assert judge(good) == []
    for replies in (
        {"claimed": {"outcome": "postponed"}},
        {"source": {"outcome": "denied"}},
        {"source": {"conditions": ["paid taxes"]}},
        {"claimed": {"conditions": ["state approval"]}},
        {"direct": {"wrong": ["x"]}},
        {"direct": {"missing": ["x"]}},
        {"direct": {"too_vague": True}},
        {"vote_wrong": True},
    ):
        assert len(judge(good, **replies)) == 1


def test_new_numbers_allow_fiscal_year_rewording():
    assert not hc.new_numbers("Fiscal Year 2023-24, FY 26", "for 2023/2024 and 2026")
    assert hc.new_numbers("to December 1, 2026", "until December 1, 2027") == ["2027"]


def test_replies_are_validated_and_cut_off_ones_refused():
    choice = {"finish_reason": "stop", "message": {"content": '{"vote_wrong": true}'}}

    def handler(request):
        assert request.url.host == "127.0.0.1"
        return httpx.Response(200, json={"choices": [choice]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:

        def ask():
            config = LoopbackMLXConfig()
            return hc.ask(client, config, hc.VOTE, "{}", hc.VOTE_SCHEMA)

        assert ask() == {"vote_wrong": True}
        choice["message"]["content"] = json.dumps({"vote_wrong": "no"})
        with pytest.raises(ValueError):
            ask()
        choice["finish_reason"] = "length"
        with pytest.raises(ValueError):
            ask()
