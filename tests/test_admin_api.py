import pytest
from fastapi.testclient import TestClient

from core import auth
from core.app import create_app
from core.db import now
from core.sender import SendError, WindowClosed
from core.store import BizStore
from tests.conftest import payload, post

PW = "correct-horse"


class FakeSender:
    def __init__(self):
        self.sent, self.fail = [], None

    def send_text(self, phone_number_id, token, to, text, reply_to_wa_id=None):
        if self.fail:
            raise self.fail
        self.sent.append((phone_number_id, to, text, reply_to_wa_id))
        return f"wamid.out{len(self.sent)}"


@pytest.fixture
def api(settings, conn, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    monkeypatch.setenv("WA_TOKEN_ALPHA", "tok")
    from core import businesses
    cfg = businesses.get_config(conn, "alpha")[1].model_dump()
    cfg["whatsapp"]["access_token_env"] = "WA_TOKEN_ALPHA"
    businesses.set_config(conn, "alpha", cfg)
    auth.create_user(conn, "alpha_admin", PW, "admin", "alpha")
    auth.create_user(conn, "beta_admin", PW, "admin", "beta")
    monkeypatch.setenv("SUPER_ADMIN_USERNAME", "root")
    monkeypatch.setenv("SUPER_ADMIN_PASSWORD_HASH", auth.hash_password(PW))
    app = create_app(settings)
    app.state.sender = FakeSender()
    return app


def login(app, username="alpha_admin", password=PW):
    c = TestClient(app)
    r = c.post("/admin/login", json={"admin_username": username, "password": password})
    return c, r


@pytest.fixture
def alpha(api):
    c, r = login(api)
    assert r.status_code == 200
    return c


def seed(api):
    c = TestClient(api)
    post(c, payload("PID_A", "9111", "wamid.a1", text="Hi alpha", referral={"ctwa_clid": "C1", "source_id": "AD1", "source_type": "ad", "headline": "Nursing jobs", "body": "Apply now"}, name="Anna"), "secret-alpha")
    post(c, payload("PID_A", "9111", "wamid.a2", text="B.Tech", name="Anna"), "secret-alpha")
    post(c, payload("PID_B", "9222", "wamid.b1", text="Hi beta", name="Ben"), "secret-beta")


# ── login ───────────────────────────────────────────────────────────
def test_password_is_hashed(conn):
    auth.create_user(conn, "u1", PW, "admin", "alpha")
    h = conn.execute("SELECT password_hash FROM users WHERE username='u1'").fetchone()[0]
    assert PW not in h and auth.verify_password(PW, h) and not auth.verify_password("nope", h)
    with pytest.raises(ValueError):
        auth.create_user(conn, "u2", "short", "admin", "alpha")


def test_login_ok_sets_http_only_cookie(api):
    c, r = login(api)
    assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower()
    assert c.get("/admin/me").json()["biz_id"] == "alpha"


def test_login_is_case_insensitive_on_username(api):
    assert login(api, "ALPHA_ADMIN")[1].status_code == 200


def test_bad_login_and_unknown_user(api):
    assert login(api, password="wrong")[1].status_code == 401
    assert login(api, "nobody")[1].status_code == 401


def test_login_rate_limit(api):
    for _ in range(5):
        login(api, password="wrong")
    assert login(api, password="wrong")[1].status_code == 429
    assert login(api)[1].status_code == 429  # even the right password waits


def test_login_needs_session_secret(api, monkeypatch):
    monkeypatch.delenv("SESSION_SECRET")
    assert login(api)[1].status_code == 503


def test_endpoints_need_login(api):
    c = TestClient(api)
    for path in ("/admin/me", "/admin/chats", "/admin/businesses", "/admin/chat/alpha:wa_9111"):
        assert c.get(path).status_code == 401
    assert c.post("/admin/pause", json={"session_id": "alpha:wa_9111", "paused": True}).status_code == 401


def test_tampered_or_old_session_rejected(api, conn):
    c, _ = login(api)
    c.cookies.set("vyapo_admin", c.cookies.get("vyapo_admin")[:-3] + "xxx")
    assert c.get("/admin/me").status_code == 401
    c2, _ = login(api)
    conn.execute("UPDATE users SET password_hash = ? WHERE username='alpha_admin'", (auth.hash_password("brand-new-pass"),))
    conn.commit()
    assert c2.get("/admin/me").status_code == 401  # changing the password logs everyone out


def test_logout(alpha):
    alpha.post("/admin/logout")
    assert alpha.get("/admin/me").status_code == 401


# ── business scoping ────────────────────────────────────────────────
def test_chats_show_only_own_business(api, alpha):
    seed(api)
    rows = alpha.get("/admin/chats").json()
    assert [r["session_id"] for r in rows] == ["alpha:wa_9111"]
    r = rows[0]
    assert r["guest_name"] == "Anna" and r["last_message"] == "B.Tech" and r["lead_status"] == "in_progress" and r["ai_paused"] is False


def test_dashboard_counts_come_from_the_database(api, alpha, conn):
    seed(api)
    c = TestClient(api)
    post(c, payload("PID_A", "9333", "wamid.a3", text="Hello", name="Cara"), "secret-alpha")
    BizStore(conn, "alpha").conn.execute(
        "UPDATE leads SET result = 'junk' WHERE biz_id = 'alpha' AND contact_id = (SELECT contact_id FROM contacts WHERE biz_id = 'alpha' AND phone = '9333')")
    conn.commit()
    d = alpha.get("/admin/dashboard", params={"since": "2000-01-01T00:00:00Z"}).json()
    assert d == {"total": 2, "in_progress": 1, "interested": 0, "qualified": 0, "confirmed": 0, "junk": 1}   # beta's chat not counted
    future = alpha.get("/admin/dashboard", params={"since": "2999-01-01T00:00:00Z"}).json()
    assert future["total"] == 0


def test_dashboard_rejects_bad_time_and_needs_login(api, alpha):
    assert alpha.get("/admin/dashboard", params={"since": "yesterday"}).status_code == 400
    assert TestClient(api).get("/admin/dashboard", params={"since": "2000-01-01T00:00:00Z"}).status_code == 401


def test_business_user_cannot_pick_another_business(api, alpha):
    seed(api)
    rows = alpha.get("/admin/chats", params={"biz_id": "beta"}).json()  # ignored for business users
    assert [r["session_id"] for r in rows] == ["alpha:wa_9111"]


def test_cannot_touch_other_business_chat(api, alpha, conn):
    seed(api)
    other = "beta:wa_9222"
    assert alpha.get(f"/admin/chat/{other}").status_code == 404
    for path, body in [("/admin/pause", {"paused": True}), ("/admin/lead-status", {"status": "junk"}),
                       ("/admin/lead-remark", {"remark": "x"}), ("/admin/sales-outcome", {"outcome_code": "x"}),
                       ("/admin/send", {"message": "hi"})]:
        assert alpha.post(path, json={"session_id": other, **body}).status_code == 404, path
    for path in ("/admin/lead-brief/", "/admin/turn-traces/", "/admin/turn-traces-export/"):
        assert alpha.get(path + other).status_code == 404, path
    lead = BizStore(conn, "beta").list_leads()[0]
    assert lead["result"] == "in_progress" and lead["bot_paused"] == 0 and lead["remark"] == ""


def test_business_list_is_super_admin_only(api, alpha):
    assert alpha.get("/admin/businesses").status_code == 403
    root, _ = login(api, "root")
    assert {b["id"] for b in root.get("/admin/businesses").json()} == {"alpha", "beta"}


def test_super_admin_reaches_any_business(api):
    seed(api)
    root, _ = login(api, "root")
    assert root.get("/admin/chats").status_code == 400  # must choose
    assert root.get("/admin/chats", params={"biz_id": "nope"}).status_code == 404
    assert [r["session_id"] for r in root.get("/admin/chats", params={"biz_id": "beta"}).json()] == ["beta:wa_9222"]
    assert root.get("/admin/chat/beta:wa_9222").status_code == 200
    assert root.post("/admin/lead-status", json={"session_id": "beta:wa_9222", "status": "junk"}).status_code == 200


def test_bad_session_ids(alpha):
    for sid in ("alpha:9111", "alpha:wa_", "9111", "alpha:wa_0000"):
        assert alpha.get(f"/admin/chat/{sid}").status_code == 404


# ── chat and sales actions ──────────────────────────────────────────
def test_chat_history_paging(api, alpha):
    seed(api)
    c = TestClient(api)
    for i in range(3, 8):
        post(c, payload("PID_A", "9111", f"wamid.a{i}", text=f"m{i}", name="Anna"), "secret-alpha")
    first = alpha.get("/admin/chat/alpha:wa_9111", params={"limit": 3, "offset": 0}).json()
    assert [m["content"] for m in first["history"]] == ["m5", "m6", "m7"] and first["has_more"] is True
    assert first["history"][0]["role"] == "user" and first["history"][0]["message_id"] == "wamid.a5"
    older = alpha.get("/admin/chat/alpha:wa_9111", params={"limit": 10, "offset": 3}).json()
    assert [m["content"] for m in older["history"]] == ["Hi alpha", "B.Tech", "m3", "m4"] and older["has_more"] is False
    assert first["lead_context"]["name"] == "Anna"


def test_status_remark_outcome_pause(api, alpha):
    seed(api)
    sid = "alpha:wa_9111"
    assert alpha.post("/admin/lead-status", json={"session_id": sid, "status": "qualified"}).status_code == 200
    assert alpha.post("/admin/lead-status", json={"session_id": sid, "status": "booked"}).status_code == 400
    assert alpha.post("/admin/lead-remark", json={"session_id": sid, "remark": " Oct intake "}).status_code == 200
    assert alpha.post("/admin/sales-outcome", json={"session_id": sid, "outcome_code": "callback_requested"}).json()["outcome"] == {"outcome_code": "callback_requested"}
    assert alpha.post("/admin/pause", json={"session_id": sid, "paused": True}).status_code == 200
    d = alpha.get(f"/admin/chat/{sid}").json()
    assert (d["lead_status"], d["remark"], d["ai_paused"]) == ("qualified", "Oct intake", True)
    row = alpha.get("/admin/chats").json()[0]
    assert row["sales_outcome"] == {"outcome_code": "callback_requested"} and row["ai_paused"] is True


def test_send_needs_paused_bot(api, alpha):
    seed(api)
    r = alpha.post("/admin/send", json={"session_id": "alpha:wa_9111", "message": "hello"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "BOT_ACTIVE"
    assert api.state.sender.sent == []


def test_send_saves_outbound_message(api, alpha):
    seed(api)
    sid = "alpha:wa_9111"
    alpha.post("/admin/pause", json={"session_id": sid, "paused": True})
    r = alpha.post("/admin/send", json={"session_id": sid, "message": " Hello Anna ", "reply_to_message_id": "wamid.a2"})
    assert r.status_code == 200
    assert api.state.sender.sent == [("PID_A", "9111", "Hello Anna", "wamid.a2")]
    last = alpha.get(f"/admin/chat/{sid}").json()["history"][-1]
    assert last["role"] == "assistant" and last["content"] == "Hello Anna"


def test_send_failures(api, alpha, conn):
    seed(api)
    sid = "alpha:wa_9111"
    alpha.post("/admin/pause", json={"session_id": sid, "paused": True})
    assert alpha.post("/admin/send", json={"session_id": sid, "message": "  "}).status_code == 400
    assert alpha.post("/admin/send", json={"session_id": sid, "message": "x", "image_url": "http://i/x.png"}).status_code == 501
    api.state.sender.fail = WindowClosed()
    r = alpha.post("/admin/send", json={"session_id": sid, "message": "x"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "WHATSAPP_24H_WINDOW_CLOSED"
    api.state.sender.fail = SendError("Meta error 190")
    assert alpha.post("/admin/send", json={"session_id": sid, "message": "x"}).status_code == 502
    # nothing saved for failed sends
    assert [m["content"] for m in alpha.get(f"/admin/chat/{sid}").json()["history"]] == ["Hi alpha", "B.Tech"]


def test_send_blocked_after_24_hours_without_calling_meta(api, alpha, conn):
    seed(api)
    sid = "alpha:wa_9111"
    alpha.post("/admin/pause", json={"session_id": sid, "paused": True})
    conn.execute("UPDATE conversations SET last_user_message_at = '2020-01-01T00:00:00+00:00' WHERE biz_id='alpha'")
    conn.commit()
    r = alpha.post("/admin/send", json={"session_id": sid, "message": "x"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "WHATSAPP_24H_WINDOW_CLOSED"
    assert api.state.sender.sent == []


def test_send_without_token_is_refused(api, alpha, monkeypatch):
    seed(api)
    monkeypatch.delenv("WA_TOKEN_ALPHA")
    alpha.post("/admin/pause", json={"session_id": "alpha:wa_9111", "paused": True})
    assert alpha.post("/admin/send", json={"session_id": "alpha:wa_9111", "message": "x"}).status_code == 503


def test_upload_not_available(alpha):
    assert alpha.post("/admin/upload", files={"file": ("a.png", b"x")}).status_code == 501


# ── brief and traces ────────────────────────────────────────────────
def test_lead_brief(api, alpha):
    seed(api)
    b = alpha.get("/admin/lead-brief/alpha:wa_9111").json()
    rows = dict(b["sections"][0]["rows"])
    assert rows["Name"] == "Anna" and rows["Phone"] == "+9111" and rows["Source"] == "Click-to-WhatsApp ad" and rows["Ad ID"] == "AD1"


def test_turn_traces(api, alpha):
    seed(api)
    t = alpha.get("/admin/turn-traces/alpha:wa_9111").json()["traces"]
    assert [x["user_message"] for x in t] == ["Hi alpha", "B.Tech"] and t[0]["response_mode"] == "stored"
    assert len(alpha.get("/admin/turn-traces-export/alpha:wa_9111").json()["traces"]) == 2


def test_connection_can_be_used_from_another_thread(settings, conn):
    """FastAPI opens the request's connection in one worker thread and may use it in another."""
    import threading
    from core.db import connect
    c = connect(settings.db_path)
    out = []
    t = threading.Thread(target=lambda: out.append(c.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]))
    t.start(); t.join()
    assert out == [2]


def test_chat_shows_the_ad_the_lead_came_from(api, alpha):
    seed(api)
    h = alpha.get("/admin/chat/alpha:wa_9111").json()["history"]
    assert h[0]["ad"] == {"headline": "Nursing jobs", "body": "Apply now", "kind": "ad"}
    assert "ad" not in h[1]
