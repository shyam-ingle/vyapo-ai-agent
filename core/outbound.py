"""Sending one message to a lead on its channel and saving it. Used by the pipeline and by the admin panel."""
import os
from datetime import datetime, timedelta, timezone

from core import businesses, channels
from core.sender import SendError, WindowClosed  # noqa: F401  (re-exported for callers)

WINDOW = timedelta(hours=24)


class NotConfigured(Exception):
    """The business has no WhatsApp token or phone number ID yet."""


def window_open(conv) -> bool:
    last = conv["last_user_message_at"]
    return bool(last) and datetime.now(timezone.utc) - datetime.fromisoformat(last) <= WINDOW


def deliver(conn, sender, store, conv, contact, text: str, sent_by: str,
            reply_to: str | None = None, extra: dict | None = None) -> str | None:
    """Send `text` and save it. Raises WindowClosed, SendError or NotConfigured; nothing is saved then.

    Web chat has no window and no outside sender: saving the message is delivery, the page polls for it.
    Returns the channel's own message ID (None for web)."""
    msg_id = None
    if contact["channel"] == channels.WHATSAPP:
        if not window_open(conv):
            raise WindowClosed()
        config = businesses.get_config(conn, store.biz_id)[1]
        token = os.getenv(config.whatsapp.access_token_env or "", "")
        pid = conn.execute("SELECT phone_number_id FROM businesses WHERE biz_id = ?", (store.biz_id,)).fetchone()[0]
        if not token or not pid:
            raise NotConfigured("WhatsApp access token or phone number ID is not set for this business")
        conn.release()      # only reads so far; do not hold a pooled connection while Meta answers
        msg_id = sender.send_text(pid, token, contact["external_id"], text, reply_to)
    with conn:
        store.add_message(conv["conversation_id"], "out", msg_id, "text", text, {"sent_by": sent_by, **(extra or {})})
    return msg_id
