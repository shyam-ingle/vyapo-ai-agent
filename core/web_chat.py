"""Public browser chat, like BKAI Vanika's /chat/{hotel_id}, with the weak parts fixed:
- the visitor is a long random token kept in the browser; only its hash is stored
- the server keeps the history; the browser never sends it
- there is no endpoint that lists chats by guessable ID
- sends are rate limited per visitor, new visitors per address
"""
import sqlite3
import json
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from core import businesses, channels, pipeline
from core.admin_api import get_conn
from core.inbound import Inbound, store_inbound
from core.store import BizStore
from core.net import client_ip

router = APIRouter()
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MAX_TEXT = 2000


def _active_business(conn: sqlite3.Connection, biz_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM businesses WHERE biz_id = ? AND status = 'active'", (biz_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    return row


@router.get("/chat/{biz_id}")
def page(biz_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    _active_business(conn, biz_id)
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@router.get("/chat/{biz_id}/config")
def config(biz_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    biz = _active_business(conn, biz_id)
    web = businesses.get_config(conn, biz_id)[1].web
    return {"biz_id": biz_id, "name": biz["name"], **web.model_dump()}


class MessageBody(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    name: str = Field(default="", max_length=60)
    phone: str = Field(default="", max_length=20)


@router.post("/chat/{biz_id}/messages")
def send(biz_id: str, body: MessageBody, request: Request, background: BackgroundTasks, conn: sqlite3.Connection = Depends(get_conn),
         x_visitor_token: str | None = Header(default=None)):
    _active_business(conn, biz_id)
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Message is empty")
    lim = request.app.state.web_limits
    ip = client_ip(request)
    token = x_visitor_token
    if not channels.valid_visitor_token(token):
        if lim["new_visitor"].blocked(ip):
            raise HTTPException(status_code=429, detail="Too many new chats from this address. Try again later.")
        lim["new_visitor"].record_failure(ip)
        token = channels.new_visitor_token()
    external_id = channels.visitor_external_id(token)
    key = (biz_id, external_id)
    if lim["send"].blocked(key):
        raise HTTPException(status_code=429, detail="You are sending messages too fast. Please wait a moment.")
    lim["send"].record_failure(key)

    phone = "".join(c for c in body.phone if c.isdigit())[:15]
    version, _ = businesses.get_config(conn, biz_id)
    status = store_inbound(conn, biz_id, version, Inbound(
        channel=channels.WEB, external_id=external_id, text=text, name=body.name.strip(), phone=phone))
    if status == "error":
        raise HTTPException(status_code=500, detail="Could not save your message")
    if status == "stored":
        background.add_task(pipeline.run_job, request.app, biz_id, status.conversation_id, status.message_id, status.trace_id)
    return {"ok": True, "token": token}


@router.get("/chat/{biz_id}/messages")
def poll(biz_id: str, after: int = 0, conn: sqlite3.Connection = Depends(get_conn),
         x_visitor_token: str | None = Header(default=None)):
    """The visitor's own messages and replies, newer than `after`. A token only opens its own chat."""
    _active_business(conn, biz_id)
    if not channels.valid_visitor_token(x_visitor_token):
        raise HTTPException(status_code=401, detail="Missing visitor token")
    store = BizStore(conn, biz_id)
    conv = store.get_conversation_by_external(channels.WEB, channels.visitor_external_id(x_visitor_token))
    if conv is None:
        return {"messages": []}
    rows = store.messages_after(conv["conversation_id"], max(0, after))
    return {"messages": [{"id": m["message_id"], "role": _role(m), "content": m["text"], "created_at": m["created_at"]}
                         for m in rows]}


def _role(m) -> str:
    """user, agent (a salesperson) or bot (the AI)."""
    if m["direction"] == "in":
        return "user"
    sent_by = json.loads(m["raw_json"] or "{}").get("sent_by", "")
    return "agent" if sent_by.startswith("human:") else "bot"
