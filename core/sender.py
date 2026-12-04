"""Sending WhatsApp messages. Tests use a fake; the real sender calls Meta's Graph API."""
import os

import httpx

GRAPH_VERSION = os.getenv("WHATSAPP_GRAPH_VERSION", "v21.0")


class WindowClosed(Exception):
    """Meta refused a free-form message because the 24 hour window is closed."""


class SendError(Exception):
    pass


class WhatsAppSender:
    def send_text(self, phone_number_id: str, token: str, to: str, text: str,
                  reply_to_wa_id: str | None = None) -> str:
        """Send a text and return Meta's message ID."""
        body = {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}}
        if reply_to_wa_id:
            body["context"] = {"message_id": reply_to_wa_id}
        try:
            r = httpx.post(f"https://graph.facebook.com/{GRAPH_VERSION}/{phone_number_id}/messages",
                           json=body, headers={"Authorization": f"Bearer {token}"}, timeout=15)
        except httpx.HTTPError as exc:
            raise SendError(f"network error: {type(exc).__name__}") from exc
        if r.status_code == 200:
            try:
                return r.json()["messages"][0]["id"]
            except (KeyError, IndexError, ValueError) as exc:
                raise SendError("unexpected response from Meta") from exc
        code = None
        try:
            code = r.json().get("error", {}).get("code")
        except ValueError:
            pass
        if code == 131047:
            raise WindowClosed()
        raise SendError(f"Meta error {code or r.status_code}")
