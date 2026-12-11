import json
from datetime import datetime, timedelta, timezone

from core import feedback
from core.db import connect
from core.store import BizStore


def lead(conn, phone, name, texts):
    store = BizStore(conn, "alpha")
    with conn:
        contact = store.upsert_contact("whatsapp", phone, name=name, phone=phone)
        conv = store.get_or_create_conversation(contact["contact_id"])
        conn.execute("INSERT INTO leads (biz_id, contact_id, conversation_id, first_message_at, answers_json, created_at, updated_at) "
                     "VALUES ('alpha',?,?,'t',?,'t','t')",
                     (contact["contact_id"], conv["conversation_id"],
                      json.dumps({"_last_asked": "education", "full_name": name, "goal": "work"})))
        ids = [store.add_message(conv["conversation_id"], d, None, "text", t, raw) for d, t, raw in texts]
    return store, conv, ids


def test_export_masks_and_finds_flags_and_drop_offs(conn, settings, tmp_path):
    store, conv, ids = lead(conn, "919812345678", "Priya Sharma", [
        ("in", "I am Priya, my number is +91 98123 45678, mail priya@x.com, see linkedin: https://in.link/priya", {}),
        ("out", "Thanks Priya. What is your education?", {"sent_by": "bot"})])
    with conn:
        store.set_reply_flag(conv["conversation_id"], ids[1], "tone", "Too curt for Priya", "root")
    later = datetime.now(timezone.utc) + timedelta(days=2)

    reader = connect(settings.db_path)
    folder = feedback.export(reader, tmp_path / "fb", now=later)
    text = (folder / "data.json").read_text()
    for secret in ("Priya", "Sharma", "98123", "919812345678", "priya@x.com", "in.link"):
        assert secret not in text
    alpha = json.loads(text)["businesses"][0]
    assert alpha["drop_offs"][0]["waiting_on"] == "education"
    assert alpha["chats"][0]["messages"][1]["flag"]["category"] == "tone"
    assert alpha["chats"][0]["answers"] == {"full_name": "[hidden]", "goal": "work"}
    assert "919812345678" in (folder / "links.md").read_text()

    # the connection it used can no longer write
    try:
        reader.execute("DELETE FROM reply_flags")
        raise AssertionError("the export connection could write")
    except Exception as exc:
        assert "readonly" in str(exc).replace("-", "").replace(" ", "").lower()
    reader.close()


def test_a_name_the_lead_typed_is_hidden_in_replies_too(conn, settings, tmp_path):
    lead(conn, "9001", "", [("in", "my name is Ravindra", {}), ("out", "Hello Ravindra, welcome.", {"sent_by": "bot"})])
    reader = connect(settings.db_path)
    folder = feedback.export(reader, tmp_path / "fb")
    assert "Ravindra" not in (folder / "data.json").read_text()
    reader.close()


def test_next_run_starts_where_the_last_report_ended(conn, settings, tmp_path):
    root = tmp_path / "fb"
    reader = connect(settings.db_path)
    first = feedback.export(reader, root, now=datetime(2026, 12, 14, tzinfo=timezone.utc))
    assert feedback.last_run(root) == ""          # no report yet, so nothing counts as reviewed
    (first / "report.md").write_text("done")
    assert feedback.last_run(root) == "2026-12-14T00:00:00+00:00"
    reader.close()


def test_the_business_own_contacts_stay_readable():
    mask = feedback.Mask(["Anna"], "call +91 98870 20529 or https://www.fhelios.com/services/german-a1")
    said = "Anna, call +91 98870 20529 or open https://www.fhelios.com/services/german-a1. Salary 2600 - 3200."
    assert mask.text(said) == said.replace("Anna", "[name]")
    assert mask.text("Anna: use 90000 11111", numbers=False) == "[name]: use 90000 11111"
