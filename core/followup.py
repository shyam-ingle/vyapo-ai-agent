"""One fixed follow-up to a lead who sent a first message, got our reply and went quiet.

The wording is the business's config (`followup`), chosen by the ad the lead came from; without it nothing is sent.
No model is called. A lead gets it once, and only soon after our reply, so turning it on or restarting never
messages old chats.
"""
import json
import logging
import threading
from datetime import datetime, timedelta, timezone

from core import businesses, outbound
from core.db import connect_for
from core.locks import conversation_lock
from core.store import BizStore

log = logging.getLogger("vyapo.followup")
EVERY_SECONDS = 60
LATE_BY = timedelta(minutes=60)      # past `after_minutes` by more than this, the moment has gone


def _sent_by(m) -> str:
    return json.loads(m["raw_json"] or "{}").get("sent_by", "")


def _quiet_after_first_message(messages: list, after: timedelta, now: datetime) -> bool:
    """The lead wrote, only the agent answered, once or more without them writing again, and the wait has passed."""
    first_out = next((i for i, m in enumerate(messages) if m["direction"] == "out"), None)
    if not first_out:                # nothing sent, or we wrote first
        return False
    replies = messages[first_out:]
    if any(m["direction"] == "in" or _sent_by(m) != "bot" or json.loads(m["raw_json"]).get("followup")
           for m in replies):
        return False
    return after <= now - datetime.fromisoformat(replies[-1]["created_at"]) <= after + LATE_BY


def send_due(conn, sender, now: datetime | None = None) -> int:
    """Send every follow-up now due. Returns how many were sent. One failed send does not stop the others."""
    now = now or datetime.now(timezone.utc)
    sent = 0
    for biz in conn.execute("SELECT biz_id FROM businesses WHERE status = 'active'").fetchall():
        biz_id = biz["biz_id"]
        cfg = businesses.get_config(conn, biz_id)[1].followup
        if not cfg:
            continue
        store, after = BizStore(conn, biz_id), timedelta(minutes=cfg.after_minutes)
        recent = (now - after - LATE_BY).isoformat(timespec="seconds")
        # Only chats the lead wrote in lately, so a check every minute reads little.
        for conv in store.conversations_active_since((now - after - 2 * LATE_BY).isoformat(timespec="seconds")):
            contact = store.get_contact(conv["contact_id"])
            with conversation_lock(biz_id, f"turn:{contact['channel']}:{contact['external_id']}"):
                last = store.last_message(conv["conversation_id"], "out")
                if not last or last["created_at"] < recent:
                    continue
                lead = store.get_lead_by_contact(contact["contact_id"])
                if (lead is None or lead["bot_paused"] or lead["result"] not in ("in_progress", "interested")
                        or json.loads(lead["answers_json"] or "{}").get("opted_out")):
                    continue
                text = cfg.by_ad.get(lead["ad_id"]) or cfg.text
                if not text or not _quiet_after_first_message(store.list_messages(conv["conversation_id"]), after, now):
                    continue
                try:
                    outbound.deliver(conn, sender, store, conv, contact, text, "bot", extra={"followup": True})
                    sent += 1
                except (outbound.WindowClosed, outbound.SendError, outbound.NotConfigured) as exc:
                    log.warning("follow-up not sent for %s conversation %s: %s", biz_id, conv["conversation_id"], exc)
    return sent


def run_forever(app, stop: threading.Event) -> None:
    """Background loop. Never raises. One instance only, like the conversation lock it relies on."""
    while not stop.wait(EVERY_SECONDS):
        try:
            conn = connect_for(app.state.settings)
            try:
                send_due(conn, app.state.sender)
            finally:
                conn.close()
        except Exception:  # noqa: BLE001
            log.exception("could not send follow-ups")
