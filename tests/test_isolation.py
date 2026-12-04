"""Two businesses must not see or touch each other's data."""
import sqlite3

import pytest

from core import businesses
from core.store import BizStore, StaleVersion
from tests.conftest import config_for, payload, post


def seed(client):
    # Same customer phone and same WhatsApp message id arrive at both businesses.
    post(client, payload("PID_A", "9111", "wamid.same", text="to alpha", referral={"ctwa_clid": "A_CLID", "source_type": "ad"}), "secret-alpha")
    post(client, payload("PID_B", "9111", "wamid.same", text="to beta"), "secret-beta")


def test_same_phone_and_message_id_live_separately(client, conn):
    seed(client)
    a, b = BizStore(conn, "alpha"), BizStore(conn, "beta")
    ca, cb = a.list_conversations()[0], b.list_conversations()[0]
    assert ca["conversation_id"] != cb["conversation_id"]
    assert [m["text"] for m in a.list_messages(ca["conversation_id"])] == ["to alpha"]
    assert [m["text"] for m in b.list_messages(cb["conversation_id"])] == ["to beta"]
    assert a.list_leads()[0]["ctwa_clid"] == "A_CLID" and b.list_leads()[0]["ctwa_clid"] == ""


def test_reading_other_business_ids_returns_nothing(client, conn):
    seed(client)
    a, b = BizStore(conn, "alpha"), BizStore(conn, "beta")
    cb, lb = b.list_conversations()[0], b.list_leads()[0]
    assert a.get_conversation(cb["conversation_id"]) is None
    assert a.list_messages(cb["conversation_id"]) == []
    assert a.get_lead(lb["lead_id"]) is None
    assert a.get_contact(lb["contact_id"]) is None


def test_cannot_update_other_business_lead(client, conn):
    seed(client)
    a, b = BizStore(conn, "alpha"), BizStore(conn, "beta")
    lb = b.list_leads()[0]
    with pytest.raises(StaleVersion):
        a.update_lead(lb["lead_id"], lb["version"], result="junk")
    assert b.get_lead(lb["lead_id"])["result"] == "in_progress"


def test_traces_are_per_business(client, conn):
    seed(client)
    assert len(BizStore(conn, "alpha").list_traces()) == 1
    assert len(BizStore(conn, "beta").list_traces()) == 1


def test_database_refuses_cross_business_references(client, conn):
    """Even a buggy query cannot attach a row to another business's conversation."""
    seed(client)
    cb = BizStore(conn, "beta").list_conversations()[0]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO messages (biz_id, conversation_id, direction, msg_type, text, created_at) VALUES ('alpha', ?, 'in', 'text', 'x', 'now')",
            (cb["conversation_id"],),
        )


def test_every_business_table_has_biz_id():
    import sqlite3 as s
    from core.db import migrate
    c = s.connect(":memory:")
    migrate(c)
    exempt = {"schema_migrations", "businesses"}
    for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
        if name in exempt:
            continue
        cols = {r[1]: r for r in c.execute(f"PRAGMA table_info({name})")}
        assert "biz_id" in cols, f"{name} has no biz_id"


def test_store_requires_biz_id(conn):
    for bad in ("", None):
        with pytest.raises(ValueError):
            BizStore(conn, bad)


def test_config_is_versioned_and_validated(conn):
    v, cfg = businesses.get_config(conn, "alpha")
    assert v == 1
    assert businesses.set_config(conn, "alpha", config_for("WA_SECRET_ALPHA") | {"languages": ["en", "de"]}) == 2
    assert businesses.get_config(conn, "alpha")[0] == 2 and businesses.get_config(conn, "beta")[0] == 1
    with pytest.raises(Exception):
        businesses.set_config(conn, "alpha", {"languages": [], "whatsapp": {"app_secret_env": "X"}})
    with pytest.raises(ValueError):
        businesses.create_business(conn, "gamma", "G", "no_such_pack", "PID_G", config_for("X"))
    with pytest.raises(ValueError):
        businesses.create_business(conn, "Bad Id", "G", "edtech", "PID_G", config_for("X"))


def test_phone_number_cannot_belong_to_two_businesses(conn):
    with pytest.raises(sqlite3.IntegrityError):
        businesses.create_business(conn, "gamma", "G", "edtech", "PID_A", config_for("X"))


def test_super_admin_has_no_business_and_others_must(conn):
    conn.execute("INSERT INTO users (biz_id, username, password_hash, role, created_at) VALUES (NULL,'root','h','super_admin','t')")
    conn.execute("INSERT INTO users (biz_id, username, password_hash, role, created_at) VALUES ('alpha','a1','h','admin','t')")
    for biz, role in (("alpha", "super_admin"), (None, "sales")):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO users (biz_id, username, password_hash, role, created_at) VALUES (?,?,?,?,?)",
                         (biz, f"u_{role}", "h", role, "t"))


def test_versioned_lead_save(client, conn):
    seed(client)
    a = BizStore(conn, "alpha")
    lead = a.list_leads()[0]
    assert a.update_lead(lead["lead_id"], lead["version"], result="qualified") == 2
    with pytest.raises(StaleVersion):
        a.update_lead(lead["lead_id"], 1, remark="late")
    with pytest.raises(ValueError):
        a.update_lead(lead["lead_id"], 2, biz_id="beta")


def test_phone_number_id_can_be_updated_but_not_to_a_taken_one(conn):
    businesses.set_phone_number_id(conn, "alpha", "PID_A2")
    assert businesses.find_by_phone_number_id(conn, "PID_A2")["biz_id"] == "alpha"
    assert businesses.find_by_phone_number_id(conn, "PID_A") is None
    with pytest.raises(sqlite3.IntegrityError):
        businesses.set_phone_number_id(conn, "alpha", "PID_B")
    with pytest.raises(ValueError):
        businesses.set_phone_number_id(conn, "nope", "PID_Z")
