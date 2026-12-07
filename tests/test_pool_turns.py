"""Many replies at once on a small connection pool. The pool and the model are fakes; no Postgres, no model.

The fake pool hands out "psycopg" connections backed by SQLite, so the real PgConnection and its SQL translation run
end to end, and the pool refuses a borrow when all connections are out, as the real one does after its timeout.
"""
import json
import sqlite3
import threading
from types import SimpleNamespace

import pytest

from core import db, pipeline
from core.config import Settings
from core.db import PgConnection, Row
from core.inbound import Inbound, store_inbound
from tests.fakes import FakeLLM
from tests.test_pipeline import CONFIG, mb  # noqa: F401  (fixture)

URL = "postgresql://fake/pool"


class FakeCursor:
    def __init__(self, raw):
        self.raw, self.rows, self.rowcount = raw, [], -1

    def execute(self, sql, params=()):
        cur = self.raw.execute(sql.replace("%s", "?").replace("%%", "%"), params)
        names = [d[0] for d in cur.description] if cur.description else []
        self.rows = [Row(names, tuple(r)) for r in cur.fetchall()] if names else []
        self.rowcount = len(self.rows) if names else cur.rowcount

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        rows, self.rows = self.rows, []
        return rows

    def __iter__(self):
        return iter(self.fetchall())


class FakeRaw:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=30, check_same_thread=False)

    def cursor(self):
        return FakeCursor(self.db)

    def commit(self):
        self.db.commit()

    def rollback(self):
        self.db.rollback()


class SmallPool:
    def __init__(self, path, size, timeout=2):
        self.free = threading.Semaphore(size)
        self.idle, self.path, self.timeout = [], path, timeout
        self.lock, self.out, self.peak = threading.Lock(), 0, 0

    def getconn(self):
        if not self.free.acquire(timeout=self.timeout):
            raise TimeoutError("no connection free")
        with self.lock:
            self.out += 1
            self.peak = max(self.peak, self.out)
            return self.idle.pop() if self.idle else FakeRaw(self.path)

    def putconn(self, raw):
        with self.lock:
            self.out -= 1
            self.idle.append(raw)
        self.free.release()


class SlowLLM(FakeLLM):
    """Every turn's first model call waits until all turns are inside the model together."""
    def __init__(self, turns, pool):
        super().__init__()
        self.barrier, self.pool, self.out_during_call = threading.Barrier(turns, timeout=10), pool, []

    def json(self, system, user):
        self.barrier.wait()
        self.out_during_call.append(self.pool.out)
        return {"language": "English"}


def inbound_turns(settings, how_many, sender_of=lambda i: f"visitor-{i}"):
    conn = db.connect(settings.db_path)
    stored = [store_inbound(conn, "mindbiz", 1, Inbound(channel="web", external_id=sender_of(i), text="hello"))
              for i in range(how_many)]
    conn.close()
    return stored


def run_all(app, stored):
    threads = [threading.Thread(target=pipeline.run_job,
                                args=(app, "mindbiz", s.conversation_id, s.message_id, s.trace_id)) for s in stored]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not any(t.is_alive() for t in threads)


def statuses(settings, stored):
    conn = db.connect(settings.db_path)
    out = [conn.execute("SELECT status, error FROM turn_traces WHERE trace_id = ?", (s.trace_id,)).fetchone() for s in stored]
    conn.close()
    return [(r["status"], r["error"]) for r in out]


@pytest.fixture
def pooled(mb, monkeypatch):  # noqa: F811
    """The pipeline's connections come from a 3-connection pool; the test reads the same file directly."""
    real = mb.state.settings
    pool = SmallPool(real.db_path, size=3)
    monkeypatch.setattr(db, "_pool", lambda url: pool)
    mb.state.settings = Settings(db_path=real.db_path, verify_token="vt", allow_unsigned_webhooks=False,
                                 use_local_db=False, database_url=URL)
    return SimpleNamespace(app=mb, pool=pool, settings=real)


def test_far_more_replies_than_connections_are_all_answered(pooled):
    stored = inbound_turns(pooled.settings, 12)
    pooled.app.state.llm = llm = SlowLLM(12, pooled.pool)       # all 12 inside the model at once, pool of 3
    run_all(pooled.app, stored)
    assert [s for s, _ in statuses(pooled.settings, stored)] == ["replied"] * 12, statuses(pooled.settings, stored)
    assert len(llm.out_during_call) == 12 and pooled.pool.peak <= 3
    assert pooled.pool.out == 0                                  # everything was handed back


def test_a_turn_holds_no_connection_during_a_model_call(pooled):
    stored = inbound_turns(pooled.settings, 1)
    pooled.app.state.llm = llm = SlowLLM(1, pooled.pool)
    run_all(pooled.app, stored)
    assert llm.out_during_call == [0] and statuses(pooled.settings, stored)[0][0] == "replied"


def test_quick_messages_in_one_chat_are_still_answered_once(pooled):
    stored = inbound_turns(pooled.settings, 5, sender_of=lambda i: "same-visitor")
    pooled.app.state.llm = FakeLLM([{"language": "English"}] * 5)
    run_all(pooled.app, stored)
    got = sorted(s for s, _ in statuses(pooled.settings, stored))
    assert got.count("replied") == 1 and got.count("skipped_newer_message") == 4, got
    assert pooled.pool.out == 0


def test_a_failed_turn_is_recorded_and_leaks_nothing(pooled):
    class Broken(FakeLLM):
        def json(self, system, user):
            raise ZeroDivisionError("boom")
    stored = inbound_turns(pooled.settings, 1)
    pooled.app.state.llm = Broken()
    run_all(pooled.app, stored)
    status, error = statuses(pooled.settings, stored)[0]
    assert status == "error" and "boom" in error and pooled.pool.out == 0


def test_a_job_that_cannot_get_a_connection_does_not_raise(pooled, caplog):
    stored = inbound_turns(pooled.settings, 1)
    pooled.app.state.llm = FakeLLM()
    pooled.pool.free, pooled.pool.timeout = threading.Semaphore(0), 0.05
    s = stored[0]
    pipeline.run_job(pooled.app, "mindbiz", s.conversation_id, s.message_id, s.trace_id)
    assert "could not record the failed turn" in caplog.text


def test_a_closed_connection_cannot_quietly_reopen(pooled):
    c = PgConnection(URL)
    c.release()
    assert c.execute("SELECT 1").fetchone()[0] == 1 and pooled.pool.out == 1    # borrowed again by itself
    c.close()
    with pytest.raises(RuntimeError):
        c.execute("SELECT 1")
    assert pooled.pool.out == 0
