from datetime import datetime, timedelta, timezone

from core import businesses, followup
from core.store import BizStore

TEXT = "Salary and mentorship details. Reply to continue."


class Sender:
    def __init__(self):
        self.sent = []

    def send_text(self, phone_number_id, token, to, text, reply_to_wa_id=None):
        self.sent.append((to, text))
        return f"wamid.f{len(self.sent)}"


def setup(conn, monkeypatch, **follow):
    monkeypatch.setenv("WA_TOKEN_ALPHA", "tok")
    cfg = businesses.get_config(conn, "alpha")[1].model_dump()
    cfg["whatsapp"]["access_token_env"] = "WA_TOKEN_ALPHA"
    cfg["followup"] = follow or None
    businesses.set_config(conn, "alpha", cfg)


def chat(conn, phone, messages, ad_id="", paused=0):
    store = BizStore(conn, "alpha")
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with conn:
        contact = store.upsert_contact("whatsapp", phone, phone=phone)
        conv = store.get_or_create_conversation(contact["contact_id"])
        conn.execute("INSERT INTO leads (biz_id, contact_id, conversation_id, ad_id, bot_paused, first_message_at, created_at, updated_at) "
                     "VALUES ('alpha',?,?,?,?,?,?,?)", (contact["contact_id"], conv["conversation_id"], ad_id, paused, at, at, at))
        store.touch_user_message(conv["conversation_id"], at)
        for direction, sent_by in messages:
            store.add_message(conv["conversation_id"], direction, None, "text", "x", {"sent_by": sent_by} if sent_by else {})


def later(minutes):
    return datetime.now(timezone.utc) + timedelta(minutes=minutes)


QUIET = [("in", ""), ("out", "bot")]


def test_sent_once_after_the_wait_with_the_ads_text(conn, monkeypatch):
    setup(conn, monkeypatch, after_minutes=10, text=TEXT, by_ad={"AD1": "Physio text"})
    chat(conn, "9001", QUIET, ad_id="AD1")
    chat(conn, "9002", QUIET)
    sender = Sender()
    assert followup.send_due(conn, sender, later(5)) == 0
    assert followup.send_due(conn, sender, later(11)) == 2
    assert sorted(sender.sent) == [("9001", "Physio text"), ("9002", TEXT)]
    assert followup.send_due(conn, sender, later(12)) == 0


def test_not_sent_to_others(conn, monkeypatch):
    setup(conn, monkeypatch, after_minutes=10, text=TEXT)
    chat(conn, "9001", [*QUIET, ("in", "")])                       # the lead answered
    chat(conn, "9002", [("in", ""), ("out", "human:sales")])       # a person is talking to them
    chat(conn, "9003", QUIET, paused=1)
    chat(conn, "9004", [*QUIET, ("in", ""), ("out", "bot")])       # quiet later in the chat, not after the first message
    sender = Sender()
    assert followup.send_due(conn, sender, later(11)) == 0 and not sender.sent


def test_old_chats_and_unconfigured_businesses_get_nothing(conn, monkeypatch):
    setup(conn, monkeypatch)
    chat(conn, "9001", QUIET)
    assert followup.send_due(conn, Sender(), later(11)) == 0
    setup(conn, monkeypatch, after_minutes=10, text=TEXT)
    assert followup.send_due(conn, Sender(), later(90)) == 0       # long past the moment
