from fastapi.testclient import TestClient

from core.store import BizStore
from tests.test_admin_api import PW, alpha, api, login, seed  # noqa: F401  (fixtures)

SESSION = "alpha:wa_9111"


def reply(conn, sent_by, text):
    store = BizStore(conn, "alpha")
    conv = store.get_conversation_by_external("whatsapp", "9111")
    with conn:
        return store.add_message(conv["conversation_id"], "out", None, "text", text, {"sent_by": sent_by})


def history(client, biz="alpha"):
    return client.get(f"/admin/chat/{SESSION}").json()["history"]


def test_super_admin_flags_an_agent_reply(api, conn):
    seed(api)
    bot, human = reply(conn, "bot", "Bot says"), reply(conn, "human:alpha_admin", "Person says")
    root = login(api, "root", PW)[0]
    items = {m["content"]: m for m in history(root)}
    assert items["Bot says"]["reply_id"] == bot and items["Bot says"]["flag"] is None
    assert "reply_id" not in items["Person says"] and "reply_id" not in items["B.Tech"]

    body = {"session_id": SESSION, "reply_id": bot, "category": "facts", "note": "Wrong fee"}
    assert root.post("/admin/reply-flag", json=body).status_code == 200
    assert history(root)[-2]["flag"] == {"category": "facts", "note": "Wrong fee", "status": "open"}
    assert root.post("/admin/reply-flag", json={**body, "category": "tone", "note": ""}).status_code == 200
    assert history(root)[-2]["flag"]["category"] == "tone"
    assert conn.execute("SELECT COUNT(*) FROM reply_flags").fetchone()[0] == 1
    assert root.post("/admin/reply-flag", json={**body, "category": ""}).status_code == 200
    assert history(root)[-2]["flag"] is None

    assert root.post("/admin/reply-flag", json={**body, "reply_id": human}).status_code == 404
    assert root.post("/admin/reply-flag", json={**body, "category": "rude"}).status_code == 400


def test_business_admin_cannot_see_or_set_flags(api, alpha, conn):
    seed(api)
    bot = reply(conn, "bot", "Bot says")
    assert all("reply_id" not in m and "flag" not in m for m in history(alpha))
    r = alpha.post("/admin/reply-flag", json={"session_id": SESSION, "reply_id": bot, "category": "facts"})
    assert r.status_code == 403
    assert TestClient(api).post("/admin/reply-flag", json={"session_id": SESSION, "reply_id": bot}).status_code == 401


def test_status_changes_are_kept(api, alpha, conn):
    seed(api)
    for status in ("qualified", "qualified", "junk"):
        assert alpha.post("/admin/lead-status", json={"session_id": SESSION, "status": status}).status_code == 200
    alpha.post("/admin/lead-remark", json={"session_id": SESSION, "remark": "called"})
    store = BizStore(conn, "alpha")
    rows = store.status_history(store.list_leads()[0]["lead_id"])
    assert [(r["from_status"], r["to_status"], r["changed_by"]) for r in rows] == [
        ("in_progress", "qualified", "human:alpha_admin"), ("qualified", "junk", "human:alpha_admin")]
    assert BizStore(conn, "beta").status_history(rows[0]["lead_id"]) == []
