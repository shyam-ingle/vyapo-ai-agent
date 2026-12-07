from core import whatsapp
from core.store import BizStore
from tests.conftest import payload, post

AD = {"source_type": "ad", "source_id": "AD1", "ctwa_clid": "CLID_1"}


def test_verify_handshake(client):
    ok = client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "vt", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    bad = client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "no", "hub.challenge": "42"})
    assert bad.status_code == 403


def test_message_is_stored_with_click_id_and_trace(client, conn):
    r = post(client, payload("PID_A", "9111", "wamid.1", referral=AD), "secret-alpha")
    assert r.status_code == 200 and r.json()["results"] == ["stored"]
    s = BizStore(conn, "alpha")
    lead = s.list_leads()[0]
    assert (lead["ctwa_clid"], lead["ad_id"], lead["source_type"]) == ("CLID_1", "AD1", "ad")
    assert [m["text"] for m in s.list_messages(s.list_conversations()[0]["conversation_id"])] == ["Hi"]
    trace = s.list_traces()[0]
    assert trace["status"] == "stored" and trace["config_version"] == 1 and trace["code_version"]


def test_click_id_is_not_overwritten_by_later_messages(client, conn):
    post(client, payload("PID_A", "9111", "wamid.1", referral=AD), "secret-alpha")
    post(client, payload("PID_A", "9111", "wamid.2", referral={**AD, "ctwa_clid": "CLID_2"}), "secret-alpha")
    leads = BizStore(conn, "alpha").list_leads()
    assert len(leads) == 1 and leads[0]["ctwa_clid"] == "CLID_1"


def test_click_id_filled_in_if_first_message_had_none(client, conn):
    post(client, payload("PID_A", "9111", "wamid.1"), "secret-alpha")
    post(client, payload("PID_A", "9111", "wamid.2", referral=AD), "secret-alpha")
    assert BizStore(conn, "alpha").list_leads()[0]["ctwa_clid"] == "CLID_1"


def test_duplicate_message_id_is_saved_once(client, conn):
    p = payload("PID_A", "9111", "wamid.1")
    assert post(client, p, "secret-alpha").json()["results"] == ["stored"]
    assert post(client, p, "secret-alpha").json()["results"] == ["duplicate"]
    s = BizStore(conn, "alpha")
    assert len(s.list_messages(s.list_conversations()[0]["conversation_id"])) == 1


def test_forged_signature_is_rejected_and_nothing_saved(client, conn):
    p = payload("PID_A", "9111", "wamid.1")
    assert post(client, p, "wrong-secret").status_code == 403
    assert post(client, p, None).status_code == 403
    assert BizStore(conn, "alpha").list_conversations() == []


def test_other_business_secret_does_not_work(client, conn):
    assert post(client, payload("PID_A", "9111", "wamid.1"), "secret-beta").status_code == 403


def test_unknown_number_is_ignored(client, conn):
    r = post(client, payload("PID_X", "9111", "wamid.1"), "secret-alpha")
    assert r.json() == {"status": "ignored_unknown_number"}


def test_missing_secret_is_refused(client, conn, monkeypatch):
    monkeypatch.delenv("WA_SECRET_ALPHA")
    assert post(client, payload("PID_A", "9111", "wamid.1"), None).status_code == 503


def test_invalid_json_is_answered(client):
    r = client.post("/webhooks/whatsapp", content=b"not json")
    assert r.status_code == 200 and r.json()["status"] == "invalid_json"


def test_status_callback_saves_no_message(client, conn):
    p = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "PID_A"},
                                           "statuses": [{"id": "x", "status": "delivered"}]}}]}]}
    assert post(client, p, "secret-alpha").json()["results"] == []
    assert BizStore(conn, "alpha").list_conversations() == []


def test_failure_is_traced_and_meta_is_told_to_resend(client, conn, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(BizStore, "add_message", boom)
    r = post(client, payload("PID_A", "9111", "wamid.1"), "secret-alpha")
    assert r.status_code == 500 and r.json()["results"] == ["error"]
    t = BizStore(conn, "alpha").list_traces()[0]
    assert t["status"] == "error" and "disk full" in t["error"]


def test_signature_helper_roundtrip():
    sig = whatsapp.sign("k", b"abc")
    assert whatsapp.verify_signature("k", b"abc", sig) and not whatsapp.verify_signature("k", b"abd", sig)
