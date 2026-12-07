"""Saving one inbound message from any channel: contact, conversation, message, lead and trace."""
import logging
import time
from dataclasses import dataclass, field

from core import code_version
from core.db import now
from core.locks import conversation_lock
from core.store import BizStore

log = logging.getLogger("vyapo.inbound")


@dataclass
class Inbound:
    channel: str
    external_id: str          # WhatsApp number, or hash of the web visitor token
    text: str
    msg_type: str = "text"
    name: str = ""
    phone: str = ""           # a number sales can call, if known
    message_id: str | None = None   # the channel's own message ID, used to drop duplicates
    ctwa_clid: str = ""
    ad_id: str = ""
    source_type: str = ""
    raw: dict = field(default_factory=dict)


class Stored(str):
    """The result word (stored, duplicate, error) plus the ids the pipeline needs."""
    trace_id: int | None = None
    conversation_id: int | None = None
    message_id: int | None = None


def _result(status: str, trace_id, conv_id=None, msg_id=None) -> Stored:
    out = Stored(status)
    out.trace_id, out.conversation_id, out.message_id = trace_id, conv_id, msg_id
    return out


def store_inbound(conn, biz_id: str, config_version: int, m: Inbound) -> Stored:
    """Save the message and trace it. Returns stored, duplicate or error. "error" means the message is NOT saved,
    so the caller must tell the sender to send it again."""
    store = BizStore(conn, biz_id)
    started = time.perf_counter()
    with conn:
        trace_id = store.start_trace(m.message_id, config_version, code_version(),
                                     {"from": m.external_id, "channel": m.channel, "type": m.msg_type, "text": m.text})
    conv_id = msg_id = status = None
    saved = False            # True once the message is committed
    try:
        with conversation_lock(biz_id, f"{m.channel}:{m.external_id}"):
            with conn:
                contact = store.upsert_contact(m.channel, m.external_id, m.name, m.phone)
                conv = store.get_or_create_conversation(contact["contact_id"])
                conv_id = conv["conversation_id"]
                msg_id = store.add_message(conv_id, "in", m.message_id, m.msg_type, m.text, m.raw)
                if msg_id is None:
                    status = "duplicate"
                else:
                    store.touch_user_message(conv_id, now())
                    store.get_or_create_lead(contact["contact_id"], conv_id, now(),
                                             m.ctwa_clid, m.ad_id, m.source_type)
                    status = "stored"
        saved = True
        with conn:
            store.finish_trace(trace_id, status, conv_id,
                               timings={"store_ms": round((time.perf_counter() - started) * 1000, 1)})
        return _result(status, trace_id, conv_id, msg_id)
    except Exception as exc:  # noqa: BLE001
        if saved:    # only the trace failed: a resend would be dropped as a duplicate and never answered
            log.exception("message saved but its trace was not updated for %s", biz_id)
            return _result(status, trace_id, conv_id, msg_id)
        with conn:
            store.finish_trace(trace_id, "error", None, error=f"{type(exc).__name__}: {exc}")
        return _result("error", trace_id)
