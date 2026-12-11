import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import auth, businesses, channels
from core.app import create_app
from core.db import MIGRATIONS_DIR, connect, migrate
from core.store import BizStore
from tests.conftest import config_for, payload, post
from tests.test_admin_api import PW, FakeSender, login


@pytest.fixture
def app(settings, conn, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    auth.create_user(conn, "alpha_admin", PW, "admin", "alpha")
    a = create_app(settings)
    a.state.sender = FakeSender()
    return a


@pytest.fixture
def visitor(app):
    return TestClient(app)


def say(c, biz, text, token=None, **extra):
    return c.post(f"/chat/{biz}/messages", json={"text": text, **extra}, headers={"X-Visitor-Token": token} if token else {})


def poll(c, biz, token, after=0):
    return c.get(f"/chat/{biz}/messages", params={"after": after}, headers={"X-Visitor-Token": token})


# ── public page and config ──────────────────────────────────────────
def test_page_and_config(visitor, conn):
    r = visitor.get("/chat/alpha")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    cfg = visitor.get("/chat/alpha/config").json()
    assert cfg["name"] == "Alpha Edu" and cfg["welcome_message"]
    assert set(cfg) == {"biz_id", "name", "agent_name", "welcome_message", "status_text", "avatar_image_url", "contact_phone", "suggestion_chips"}
    assert visitor.get("/chat/nope").status_code == 404
    assert visitor.get("/chat/nope/config").status_code == 404


def test_disabled_business_has_no_chat(visitor, conn):
    conn.execute("UPDATE businesses SET status='disabled' WHERE biz_id='beta'"); conn.commit()
    assert visitor.get("/chat/beta").status_code == 404
    assert say(visitor, "beta", "hi").status_code == 404


def test_widget_assets_served(visitor):
    assert visitor.get("/chat-assets/script.js").status_code == 200
    assert visitor.get("/chat-assets/style.css").status_code == 200


def test_web_config_rejects_unsafe_avatar(conn):
    cfg = config_for("X") | {"web": {"avatar_image_url": "javascript:alert(1)"}}
    with pytest.raises(Exception):
        businesses.set_config(conn, "alpha", cfg)
    businesses.set_config(conn, "alpha", config_for("X") | {"web": {"avatar_image_url": "/media/a.png", "suggestion_chips": ["Study"]}})


# ── visitor conversation ────────────────────────────────────────────
def test_first_message_creates_visitor_token(visitor, conn):
    r = say(visitor, "alpha", "Hello", name="Asha")
    tok = r.json()["token"]
    assert r.status_code == 200 and channels.valid_visitor_token(tok)
    s = BizStore(conn, "alpha")
    c = s.list_chat_summaries(10, 0)[0]
    assert (c["channel"], c["name"], c["last_text"]) == ("web", "Asha", "Hello")
    assert c["external_id"] == channels.visitor_external_id(tok) and c["external_id"] != tok


def test_token_is_never_stored(visitor, tmp_path, settings):
    tok = say(visitor, "alpha", "Hello").json()["token"]
    assert tok.encode() not in Path(settings.db_path).read_bytes()


def test_same_token_continues_the_conversation(visitor, conn):
    tok = say(visitor, "alpha", "one").json()["token"]
    assert say(visitor, "alpha", "two", tok).json()["token"] == tok
    s = BizStore(conn, "alpha")
    assert len(s.list_conversations()) == 1 and len(s.list_leads()) == 1
    msgs = poll(visitor, "alpha", tok).json()["messages"]
    assert [(m["role"], m["content"]) for m in msgs] == [("user", "one"), ("user", "two")]
    later = poll(visitor, "alpha", tok, after=msgs[0]["id"]).json()["messages"]
    assert [m["content"] for m in later] == ["two"]


def test_repeated_text_is_not_treated_as_duplicate(visitor, conn):
    tok = say(visitor, "alpha", "hi").json()["token"]
    say(visitor, "alpha", "hi", tok)
    assert len(poll(visitor, "alpha", tok).json()["messages"]) == 2


def test_visitors_cannot_see_each_other(visitor, conn):
    a = say(visitor, "alpha", "secret from A").json()["token"]
    b = say(visitor, "alpha", "from B").json()["token"]
    assert [m["content"] for m in poll(visitor, "alpha", b).json()["messages"]] == ["from B"]
    assert [m["content"] for m in poll(visitor, "alpha", a).json()["messages"]] == ["secret from A"]


def test_token_does_not_work_on_another_business(visitor, conn):
    tok = say(visitor, "alpha", "hi").json()["token"]
    assert poll(visitor, "beta", tok).json()["messages"] == []
    say(visitor, "beta", "hello beta", tok)
    assert len(BizStore(conn, "beta").list_conversations()) == 1
    assert [m["content"] for m in poll(visitor, "alpha", tok).json()["messages"]] == ["hi"]


def test_poll_needs_a_valid_token(visitor):
    assert visitor.get("/chat/alpha/messages").status_code == 401
    assert poll(visitor, "alpha", "short").status_code == 401
    assert poll(visitor, "alpha", "x" * 30).json() == {"messages": []}  # well formed but unknown


def test_bad_messages(visitor):
    assert say(visitor, "alpha", "").status_code == 422
    assert say(visitor, "alpha", "   ").status_code == 400
    assert say(visitor, "alpha", "x" * 2001).status_code == 422


def test_phone_digits_kept(visitor, conn):
    say(visitor, "alpha", "call me", phone="+49 151-234 5678")
    c = BizStore(conn, "alpha").list_chat_summaries(10, 0)[0]
    assert c["phone"] == "491512345678"


def test_rate_limit_per_visitor(visitor):
    tok = say(visitor, "alpha", "m0").json()["token"]
    codes = [say(visitor, "alpha", f"m{i}", tok).status_code for i in range(1, 17)]
    assert codes[:14] == [200] * 14 and codes[14] == 429


def test_rate_limit_new_visitors_per_address(visitor):
    codes = [say(visitor, "alpha", "hi").status_code for _ in range(22)]
    assert codes[:20] == [200] * 20 and codes[20] == 429


# ── admin side ──────────────────────────────────────────────────────
def test_admin_sees_web_chat_and_replies(app, visitor, conn):
    tok = say(visitor, "alpha", "Hello", name="Asha").json()["token"]
    admin, _ = login(app)
    row = admin.get("/admin/chats").json()[0]
    sid = row["session_id"]
    assert row["source"] == "web" and sid == f"alpha:web_{channels.visitor_external_id(tok)}" and row["guest_name"] == "Asha"
    # the bot must be paused; there is no 24 hour window and no outside send for web
    assert admin.post("/admin/send", json={"session_id": sid, "message": "Hi Asha"}).status_code == 409
    admin.post("/admin/pause", json={"session_id": sid, "paused": True})
    conn.execute("UPDATE conversations SET last_user_message_at = '2020-01-01T00:00:00+00:00'"); conn.commit()
    r = admin.post("/admin/send", json={"session_id": sid, "message": "Hi Asha"})
    assert r.status_code == 200 and r.json()["message_id"] is None
    assert app.state.sender.sent == []
    msgs = poll(visitor, "alpha", tok).json()["messages"]
    assert [(m["role"], m["content"]) for m in msgs] == [("user", "Hello"), ("agent", "Hi Asha")]


def test_admin_brief_for_web_lead(app, visitor):
    say(visitor, "alpha", "Hello", name="Asha", phone="4915123")
    admin, _ = login(app)
    sid = admin.get("/admin/chats").json()[0]["session_id"]
    rows = dict(admin.get(f"/admin/lead-brief/{sid}").json()["sections"][0]["rows"])
    assert rows["Channel"] == "Web chat" and rows["Source"] == "Web chat" and rows["Phone"] == "+4915123" and "Ad ID" not in rows


def test_web_chat_of_one_business_is_hidden_from_another(app, visitor):
    say(visitor, "beta", "hello beta")
    admin, _ = login(app)  # alpha_admin
    assert admin.get("/admin/chats").json() == []


def test_whatsapp_and_web_contacts_coexist(app, visitor, conn):
    post(visitor, payload("PID_A", "9111", "wamid.1"), "secret-alpha")
    say(visitor, "alpha", "web hi")
    admin, _ = login(app)
    assert {r["source"] for r in admin.get("/admin/chats").json()} == {"whatsapp", "web"}


# ── channel ids and migration ───────────────────────────────────────
def test_session_id_parsing():
    assert channels.parse_session_id("alpha:wa_9111") == ("alpha", "whatsapp", "9111")
    assert channels.parse_session_id("alpha:web_abc") == ("alpha", "web", "abc")
    for bad in ("", "alpha", "alpha:wa_", "alpha:xx_1", ":wa_1", "wa_1"):
        assert channels.parse_session_id(bad) is None


def test_migration_keeps_existing_whatsapp_data(tmp_path):
    c = sqlite3.connect(tmp_path / "old.db")
    c.row_factory = sqlite3.Row
    c.executescript((MIGRATIONS_DIR / "001_init.sql").read_text())
    c.execute("CREATE TABLE schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
    c.execute("INSERT INTO schema_migrations VALUES ('001_init.sql', 't')")
    c.execute("INSERT INTO businesses VALUES ('alpha','A','edtech','PID','active','t')")
    c.execute("INSERT INTO contacts (biz_id, phone, name, created_at) VALUES ('alpha','9111','Anna','t')")
    c.execute("INSERT INTO conversations (biz_id, contact_id, created_at) VALUES ('alpha',1,'t')")
    c.execute("INSERT INTO leads (biz_id, contact_id, conversation_id, first_message_at, created_at, updated_at) VALUES ('alpha',1,1,'t','t','t')")
    c.commit()
    assert migrate(c) == ["002_channels.sql", "003_turn_detail.sql", "004_model_usage.sql", "005_lead_statuses.sql", "006_capi_events.sql", "007_sheet_sync.sql", "008_feedback.sql"]
    row = c.execute("SELECT * FROM contacts").fetchone()
    assert (row["contact_id"], row["channel"], row["external_id"], row["phone"], row["name"]) == (1, "whatsapp", "9111", "9111", "Anna")
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    s = BizStore(c, "alpha")
    assert s.get_conversation_by_external("whatsapp", "9111") is not None and s.list_leads()[0]["lead_id"] == 1


def test_same_id_on_two_channels_is_two_contacts(conn):
    s = BizStore(conn, "alpha")
    a, b = s.upsert_contact("whatsapp", "abc"), s.upsert_contact("web", "abc")
    assert a["contact_id"] != b["contact_id"]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO contacts (biz_id, channel, external_id, created_at) VALUES ('alpha','web','abc','t')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO contacts (biz_id, channel, external_id, created_at) VALUES ('alpha','sms','x','t')")
