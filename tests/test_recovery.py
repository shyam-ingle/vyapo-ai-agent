"""No lead message is silently dropped: failed saves are reported to Meta, unanswered chats are retried at startup.
The model and WhatsApp are fakes."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from core import gateway, recovery
from core.inbound import Inbound, store_inbound
from core.sender import SendError
from core.store import BizStore
from tests.conftest import payload, post
from tests.fakes import FakeLLM
from tests.test_pipeline import mb  # noqa: F401  (fixture)


def ago(**kw):
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat(timespec="seconds")


def arrived(conn, text="hello", who="919000000001", minutes=5, wa_id="wamid.r1"):
    """A message that was saved but whose turn never ran, as after a restart."""
    s = store_inbound(conn, "mindbiz", 1, Inbound(channel="whatsapp", external_id=who, phone=who, text=text, message_id=wa_id))
    conn.execute("UPDATE messages SET created_at = ? WHERE message_id = ?", (ago(minutes=minutes), s.message_id))
    conn.commit()
    return s


def status(conn, s):
    return conn.execute("SELECT status FROM turn_traces WHERE trace_id = ?", (s.trace_id,)).fetchone()["status"]


@pytest.fixture
def app(mb):  # noqa: F811
    mb.state.llm = FakeLLM([{"language": "English"}] * 10)
    return mb


# ── a failed save ───────────────────────────────────────────────────
def test_the_resend_after_a_failed_save_is_saved_and_answered(app, conn, monkeypatch):
    real, fail = BizStore.add_message, {"on": True}

    def flaky(self, *a, **k):
        if fail["on"]:
            raise RuntimeError("database blip")
        return real(self, *a, **k)
    monkeypatch.setattr(BizStore, "add_message", flaky)
    c = TestClient(app)
    msg = payload("PID_MB", "919000000001", "wamid.1")
    assert post(c, msg, "secret-mb").status_code == 500 and app.state.sender.sent == []
    fail["on"] = False
    r = post(c, msg, "secret-mb")
    assert r.status_code == 200 and r.json()["results"] == ["stored"] and len(app.state.sender.sent) == 1


def test_one_failed_message_does_not_stop_the_reply_to_the_others(app, monkeypatch):
    real = BizStore.add_message

    def fail_second(self, conv, direction, wa_id, *a):
        if wa_id == "wamid.bad":
            raise RuntimeError("blip")
        return real(self, conv, direction, wa_id, *a)
    monkeypatch.setattr(BizStore, "add_message", fail_second)
    msg = payload("PID_MB", "919000000001", "wamid.good")
    msg["entry"] += payload("PID_MB", "919000000002", "wamid.bad")["entry"]
    r = post(TestClient(app), msg, "secret-mb")
    assert r.status_code == 500 and r.json()["results"] == ["stored", "error"]
    assert [s[1] for s in app.state.sender.sent] == ["919000000001"]


def test_a_failure_after_the_message_is_saved_is_not_reported_as_lost(app, conn, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("blip")
    monkeypatch.setattr(BizStore, "finish_trace", boom)
    monkeypatch.setattr(gateway, "_audit", boom)
    r = post(TestClient(app), payload("PID_MB", "919000000001", "wamid.1"), "secret-mb")
    assert r.status_code == 200 and r.json()["results"] == ["stored"] and len(app.state.sender.sent) == 1


# ── startup recovery ────────────────────────────────────────────────
def test_a_message_left_unanswered_is_answered_once(app, conn):
    s = arrived(conn)
    assert recovery.recover(app) == 1
    assert len(app.state.sender.sent) == 1 and status(conn, s) == "replied"
    assert recovery.recover(app) == 0 and len(app.state.sender.sent) == 1


def test_a_failed_send_is_retried(app, conn):
    app.state.sender.fail = SendError("network error")
    s = arrived(conn)
    recovery.recover(app)
    assert status(conn, s) == "send_failed"
    app.state.sender.fail = None
    assert recovery.recover(app) == 1 and status(conn, s) == "replied"


def test_it_gives_up_after_two_attempts(app, conn):
    app.state.sender.fail = SendError("network error")
    arrived(conn)
    assert [recovery.recover(app) for _ in range(4)] == [1, 1, 0, 0]


def test_old_very_new_and_deliberately_silent_chats_are_left_alone(app, conn):
    arrived(conn, who="919000000002", wa_id="w.old", minutes=25 * 60)
    arrived(conn, who="919000000003", wa_id="w.new", minutes=0)
    paused = arrived(conn, who="919000000004", wa_id="w.paused")
    conn.execute("UPDATE turn_traces SET status = 'skipped_bot_paused' WHERE trace_id = ?", (paused.trace_id,))
    conn.commit()
    assert recovery.recover(app) == 0 and app.state.sender.sent == []


def test_a_chat_a_person_has_taken_over_gets_no_bot_reply(app, conn):
    s = arrived(conn)
    conn.execute("UPDATE leads SET bot_paused = 1")
    conn.commit()
    recovery.recover(app)
    assert app.state.sender.sent == [] and status(conn, s) == "skipped_bot_paused"


def test_nothing_happens_when_the_agent_is_off(app, conn):
    arrived(conn)
    app.state.llm = None
    assert recovery.recover(app) == 0


def test_startup_schedules_one_delayed_pass_and_shutdown_cancels_it(app, monkeypatch):
    events = []

    class Timer:
        def __init__(self, delay, fn, args):
            events.append(("made", delay, fn is recovery.recover))

        def start(self):
            events.append("start")

        def cancel(self):
            events.append("cancel")
    monkeypatch.setattr(recovery.threading, "Timer", Timer)
    with TestClient(app):
        pass
    assert events == [("made", recovery.DELAY_SECONDS, True), "start", "cancel"]
