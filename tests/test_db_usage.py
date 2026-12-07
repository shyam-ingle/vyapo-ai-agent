"""Keeping Supabase usage low: pooled connections and the config cache. No real Postgres or model is used."""
import pytest

from core import businesses, db
from tests.conftest import config_for


class Spy:
    """Wraps a connection and records the SQL it is asked to run."""
    def __init__(self, conn):
        self.conn, self.target, self.sql = conn, conn.target, []

    def execute(self, sql, params=()):
        self.sql.append(sql)
        return self.conn.execute(sql, params)

    def config_loads(self):
        return sum("config_json" in s for s in self.sql)


# ── config cache ────────────────────────────────────────────────────
def test_the_config_is_loaded_once_and_then_only_its_version_is_checked(conn):
    spy = Spy(conn)
    first = businesses.get_config(spy, "alpha")
    second = businesses.get_config(spy, "alpha")
    assert first == second and spy.config_loads() == 1 and len(spy.sql) == 3


def test_a_new_version_is_picked_up_with_nothing_to_clear(conn, settings):
    spy = Spy(conn)
    version, _ = businesses.get_config(spy, "alpha")
    other = db.connect(settings.db_path)          # as the CLI or another server would save it
    businesses.set_config(other, "alpha", {**config_for("WA_SECRET_ALPHA"), "daily_model_calls": 7})
    other.close()
    newer, cfg = businesses.get_config(spy, "alpha")
    assert newer == version + 1 and cfg.daily_model_calls == 7 and spy.config_loads() == 2


def test_businesses_and_databases_do_not_share_a_cached_config(conn, tmp_path):
    assert businesses.get_config(conn, "alpha")[1].whatsapp.app_secret_env == "WA_SECRET_ALPHA"
    assert businesses.get_config(conn, "beta")[1].whatsapp.app_secret_env == "WA_SECRET_BETA"
    second = db.connect(str(tmp_path / "second.db"))
    db.migrate(second)
    businesses.create_business(second, "alpha", "Other Alpha", "edtech", "PID_X", config_for("WA_OTHER"))
    assert businesses.get_config(second, "alpha")[1].whatsapp.app_secret_env == "WA_OTHER"
    assert businesses.get_config(conn, "alpha")[1].whatsapp.app_secret_env == "WA_SECRET_ALPHA"
    second.close()


def test_a_caller_cannot_change_the_cached_config(conn):
    businesses.get_config(conn, "alpha")[1].languages.append("xx")
    assert businesses.get_config(conn, "alpha")[1].languages == ["en"]


def test_unknown_business_still_fails(conn):
    with pytest.raises(ValueError):
        businesses.get_config(conn, "nobody")


# ── connection pool ─────────────────────────────────────────────────
class FakeRaw:
    def __init__(self):
        self.rollbacks, self.broken = 0, False

    def rollback(self):
        if self.broken:
            raise OSError("gone")
        self.rollbacks += 1


class FakePool:
    def __init__(self):
        self.idle, self.made = [], 0

    def getconn(self):
        if self.idle:
            return self.idle.pop()
        self.made += 1
        return FakeRaw()

    def putconn(self, raw):
        self.idle.append(raw)


@pytest.fixture
def fake_pool(monkeypatch):
    pool = FakePool()
    monkeypatch.setattr(db, "_pool", lambda url: pool)
    return pool


def test_closing_hands_the_connection_back_and_it_is_reused(fake_pool):
    for _ in range(5):
        db.connect("postgresql://fake/db").close()
    assert fake_pool.made == 1 and fake_pool.idle[0].rollbacks == 5


def test_closing_twice_returns_it_once_and_a_broken_one_is_still_returned(fake_pool):
    c = db.connect("postgresql://fake/db")
    c.close()
    c.close()
    assert len(fake_pool.idle) == 1
    c = db.connect("postgresql://fake/db")
    c._conn.broken = True
    c.close()
    assert len(fake_pool.idle) == 1       # given back so the pool can discard it, not leaked
