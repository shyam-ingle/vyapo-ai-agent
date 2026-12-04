"""Channels are the ways a lead reaches us. The pipeline is shared; only the way in and out differs."""
import hashlib
import re
import secrets

WHATSAPP = "whatsapp"
WEB = "web"
CHANNELS = (WHATSAPP, WEB)
_PREFIX = {WHATSAPP: "wa_", WEB: "web_"}
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")


def session_id(biz_id: str, channel: str, external_id: str) -> str:
    """The ID the admin panel uses for a chat: <biz_id>:wa_<number> or <biz_id>:web_<id>."""
    return f"{biz_id}:{_PREFIX[channel]}{external_id}"


def parse_session_id(sid: str) -> tuple[str, str, str] | None:
    """Return (biz_id, channel, external_id), or None if it is not a valid session ID."""
    biz_id, _, rest = sid.partition(":")
    for channel, prefix in _PREFIX.items():
        if biz_id and rest.startswith(prefix) and len(rest) > len(prefix):
            return biz_id, channel, rest[len(prefix):]
    return None


def new_visitor_token() -> str:
    return secrets.token_urlsafe(24)


def valid_visitor_token(token: str | None) -> bool:
    return bool(token and _TOKEN_RE.match(token))


def visitor_external_id(token: str) -> str:
    """Only a hash of the browser token is stored, so a database leak does not expose visitor credentials."""
    return hashlib.sha256(token.encode()).hexdigest()[:32]
