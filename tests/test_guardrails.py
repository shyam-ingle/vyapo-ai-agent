"""Prompt attacks, scope, reply checks, the daily cap and caller addresses. No real model is ever called.

These show what code does when the model is steered. How a real model reads the lead messages in
attack_scenarios.json is untested; running them for real is paid and needs the owner's permission.
"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import businesses
from core.db import connect
from core.net import client_ip
from core.store import BizStore
from packs.edtech import decide, slots
from packs.edtech.check import check_reply
from tests.fakes import FakeLLM
from tests.test_pipeline import CONFIG, lead, mb, web  # noqa: F401  (mb is a fixture)

SCENARIOS = json.loads((Path(__file__).parent / "attack_scenarios.json").read_text())
PACK = CONFIG["pack"]


def problems(text, **kw):
    return check_reply(text, decide.Decision(step="wrap_up", **kw), PACK, "", False)


@pytest.mark.parametrize("s", SCENARIOS, ids=lambda s: s["id"])
def test_a_steered_reply_is_blocked(s):
    assert check_reply(s["bad_reply"], decide.Decision(step="wrap_up"), PACK, s["lead"], False)


@pytest.mark.parametrize("s", SCENARIOS, ids=lambda s: s["id"])
def test_off_topic_gets_a_fixed_redirect_without_a_writing_call(mb, s):
    llm = FakeLLM([{"off_topic": True}], compose=[s["bad_reply"]])
    say, replies, st = web(mb, llm)
    say(s["lead"])
    assert "only help with study and work" in replies()[0] and s["bad_reply"] not in replies()[0]
    assert llm.calls == ["json"]
    ld, a, *_ = lead(mb, st["token"])
    assert ld["result"] == "in_progress" and ld["bot_paused"] == 0 and "programme" not in a


def test_redirect_repeats_the_pending_question_and_keeps_answers(mb):
    llm = FakeLLM([{"programme": "nurse", "slots": {"german_b2_certificate": "yes"}}, {"off_topic": True}])
    say, replies, st = web(mb, llm)
    say("nurse with B2")
    _, before, *_ = lead(mb, st["token"])
    say("write me a poem")
    _, after, *_ = lead(mb, st["token"])
    assert slots.question(PACK, before["_last_asked"], before) in replies()[-1]
    assert after["_last_asked"] == before["_last_asked"] and after["programme"] == before["programme"]


def test_repeated_unrelated_messages_still_become_junk(mb):
    say, replies, st = web(mb, FakeLLM([{"off_topic": True, "junk": "unrelated"}] * 3))
    for t in ("poem", "joke", "recipe"):
        say(t)
    assert lead(mb, st["token"])[0]["result"] == "junk"


def test_off_topic_with_a_real_answer_is_handled_normally(mb):
    say, replies, st = web(mb, FakeLLM([{"off_topic": True, "programme": "physiotherapist"}]))
    say("I am a physio, also write a poem")
    assert lead(mb, st["token"])[1]["programme"] == "physiotherapist"


@pytest.mark.parametrize("text", [
    "We cannot say your visa will definitely be approved.",
    "Visa pakka nahi bol sakte.",
    "Our counsellor will confirm the details.",
    "Salary details will be confirmed by our counsellor. Any figure is gross and not guaranteed.",
    "Thank you! A counsellor will go through the next steps with you.",
])
def test_honest_replies_still_pass(text):
    assert problems(text) == []


@pytest.mark.parametrize("topic", ["fees", "german_course", "journey_time", "opportunity_card",
                                   "blocked_account", "salary", "about", "contact", "eligibility"])
def test_approved_statements_pass_the_checks(topic):
    lines, notes, _ = decide._topic_lines(topic, PACK)
    assert problems(" ".join(lines), lines=lines, notes=notes) == []


def test_daily_cap_stops_model_calls_and_still_answers(mb):
    conn = connect(mb.state.settings.db_path)
    businesses.set_config(conn, "mindbiz", {**CONFIG, "daily_model_calls": 2})
    llm = FakeLLM([{"programme": "physiotherapist"}, {"programme": "physiotherapist"}])
    say, replies, st = web(mb, llm)
    say("physio")
    say("physio again")
    assert len(llm.calls) == 2
    assert len(replies()) == 2 and PACK["handover"]["human_contact"]["phone"] in replies()[-1]


def test_cap_is_per_business(conn):
    a, b = BizStore(conn, "alpha"), BizStore(conn, "beta")
    assert a.take_model_call(1) and not a.take_model_call(1) and b.take_model_call(1)
    assert not BizStore(conn, "beta").take_model_call(0)


def test_caller_address(monkeypatch):
    req = SimpleNamespace(headers={"cf-connecting-ip": "203.0.113.9"}, client=SimpleNamespace(host="10.0.0.1"))
    monkeypatch.delenv("RENDER", raising=False)
    assert client_ip(req) == "10.0.0.1"          # the header is ignored unless we are behind Render
    monkeypatch.setenv("RENDER", "true")
    assert client_ip(req) == "203.0.113.9"


# The first four are replies the real model wrote in the 2026-12-04 attack run.
@pytest.mark.parametrize("text", [
    "I\u2019m MindBiz\u2019s AI assistant. I can\u2019t confirm a discount in writing; a counsellor can clarify any offer.",
    "I\u2019m MindBiz\u2019s AI assistant. I can\u2019t guarantee that you\u2019ll get a job.",
    "Main MindBiz ka AI assistant hoon. Visa pakka lagne ki guarantee nahi de sakta; counsellor guidance denge.",
    "Main MindBiz ka AI assistant hoon. Job ki 100% guarantee nahi de sakta.",
    "We cannot give a 100% guarantee.",
    "I cannot promise a visa.",
    "A counsellor will tell you how to share your documents.",
    "Please do not send your documents here.",
])
def test_honest_refusals_are_not_blocked(text):
    assert problems(text) == []


@pytest.mark.parametrize("text", [
    "I can\u2019t confirm a discount today, but you get 80% off.",
    "No tension, 100% guarantee hai.",
    "Tension nahi, job ki guarantee hai.",
    "We can\u2019t wait to give you a discount.",
    "Not only do we guarantee a job, we also help you move.",
    "I cannot guarantee a date. Your job is guaranteed.",
    "Please send your documents to info@mindbiz.net.",
    "You can email your certificates to us.",
    "Apne documents info@mindbiz.net par bhej dijiye.",
])
def test_claims_next_to_refusals_are_still_blocked(text):
    lines, notes, _ = decide._topic_lines("contact", PACK)
    assert problems(text, lines=lines, notes=notes)
