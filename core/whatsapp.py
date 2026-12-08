"""Reading Meta's WhatsApp webhook payloads and checking their signature."""
import hashlib
import hmac
from dataclasses import dataclass, field


def verify_signature(app_secret: str, body: bytes, header: str) -> bool:
    expected = "sha256=" + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header or "", expected)


def sign(app_secret: str, body: bytes) -> str:
    """Build a signature header. Used by tests to simulate Meta."""
    return "sha256=" + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()


@dataclass
class InboundMessage:
    wa_message_id: str
    phone: str
    name: str
    msg_type: str
    text: str
    timestamp: str
    ctwa_clid: str = ""
    ad_id: str = ""
    source_type: str = ""
    raw: dict = field(default_factory=dict)


def phone_number_ids(payload: dict) -> set[str]:
    out = set()
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            pid = ((change.get("value") or {}).get("metadata") or {}).get("phone_number_id")
            if pid:
                out.add(str(pid))
    return out


def only_number(payload: dict, phone_number_id: str) -> dict:
    """The part of a webhook that belongs to one of our numbers."""
    entries = []
    for entry in payload.get("entry") or []:
        changes = [c for c in entry.get("changes") or []
                   if str(((c.get("value") or {}).get("metadata") or {}).get("phone_number_id")) == phone_number_id]
        if changes:
            entries.append({**entry, "changes": changes})
    return {**payload, "entry": entries}


def ad_text(msg: dict) -> str:
    """The words of the ad or post the lead wrote from: Meta sends them with that message."""
    ref = msg.get("referral") or {}
    return "\n".join(str(ref[k]) for k in ("headline", "body") if ref.get(k))[:1000]


def _text_of(msg: dict) -> str:
    t = msg.get("type", "")
    if t == "text":
        return (msg.get("text") or {}).get("body", "")
    if t == "button":
        return (msg.get("button") or {}).get("text", "")
    if t == "interactive":
        inter = msg.get("interactive") or {}
        reply = inter.get("button_reply") or inter.get("list_reply") or {}
        return reply.get("title", "")
    if t in ("image", "video", "document"):
        return (msg.get(t) or {}).get("caption", "")
    return ""


def inbound_messages(payload: dict) -> list[InboundMessage]:
    """All customer messages in a payload. Status callbacks (delivered, read) are ignored in Phase 1."""
    out = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in value.get("contacts") or []}
            for msg in value.get("messages") or []:
                ref = msg.get("referral") or {}
                phone = str(msg.get("from", ""))
                out.append(InboundMessage(
                    wa_message_id=str(msg.get("id", "")),
                    phone=phone,
                    name=names.get(phone, ""),
                    msg_type=msg.get("type", "unknown"),
                    text=_text_of(msg),
                    timestamp=str(msg.get("timestamp", "")),
                    ctwa_clid=str(ref.get("ctwa_clid") or ""),
                    ad_id=str(ref.get("source_id") or ""),
                    source_type=str(ref.get("source_type") or ""),
                    raw=msg,
                ))
    return out
