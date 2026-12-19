"""Admin API used by the panel in admin/. Response shapes follow BKAI Vanika's so the panel needs few changes.

A session_id is "<biz_id>:wa_<number>" or "<biz_id>:web_<id>". The server checks it against the logged-in user on every request:
a business user reaches only their own business; the super admin reaches any.
"""
import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Iterator

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from core import auth, businesses, capi, channels, outbound, packs, sheets
from core.config import Settings
from core.db import connect_for
from core.sender import SendError, WindowClosed
from core.store import BizStore, StaleVersion
from core.net import client_ip
from core.statuses import STATUSES

router = APIRouter(prefix="/admin")



# ── plumbing ────────────────────────────────────────────────────────
def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect_for(request.app.state.settings)
    try:
        yield conn
    finally:
        conn.close()


def current_user(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> sqlite3.Row:
    secret = os.getenv("SESSION_SECRET", "")
    user = auth.read_token(secret, request.cookies.get(auth.COOKIE, ""), conn)
    if user is None:
        raise HTTPException(status_code=401, detail="Not logged in")
    return user


def _business(conn, biz_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM businesses WHERE biz_id = ? AND status = 'active'", (biz_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Business not found")
    return row


def store_for(conn, user, biz_id: str | None = None) -> BizStore:
    """The store a user may use. A business user always gets their own business; only the super admin chooses."""
    if user["role"] == "super_admin":
        if not biz_id:
            raise HTTPException(status_code=400, detail="biz_id is required")
        return BizStore(conn, _business(conn, biz_id)["biz_id"])
    return BizStore(conn, user["biz_id"])


def session_store(conn, user, session_id: str) -> tuple[BizStore, str, str, sqlite3.Row]:
    """Resolve a session_id to (store, channel, external_id, conversation).
    A session of another business, or one that does not exist, reads as not found."""
    parsed = channels.parse_session_id(session_id)
    if parsed is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    biz_id, channel, external_id = parsed
    if user["role"] != "super_admin" and user["biz_id"] != biz_id:
        raise HTTPException(status_code=404, detail="Chat not found")
    store = store_for(conn, user, biz_id)
    conv = store.get_conversation_by_external(channel, external_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    return store, channel, external_id, conv


def _lead(store: BizStore, conv) -> sqlite3.Row:
    lead = store.get_lead_by_contact(conv["contact_id"])
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead


def _save_lead(store: BizStore, conv, user, **fields) -> None:
    for _ in range(3):  # a clash with another save is retried on fresh data
        lead = _lead(store, conv)
        try:
            store.update_lead(lead["lead_id"], lead["version"], changed_by=f"human:{user['username']}", **fields)
            store.conn.commit()
            return
        except StaleVersion:
            store.conn.rollback()
    raise HTTPException(status_code=409, detail="The lead changed. Try again.")


def _role(direction: str) -> str:
    return "user" if direction == "in" else "assistant"


def _is_agent_reply(m) -> bool:
    if m["direction"] != "out":
        return False
    return not json.loads(m["raw_json"] or "{}").get("sent_by", "").startswith("human:")


# ── auth ────────────────────────────────────────────────────────────
class LoginBody(BaseModel):
    admin_username: str
    password: str


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_conn)):
    secret = os.getenv("SESSION_SECRET", "")
    if not secret:
        raise HTTPException(status_code=503, detail="Admin sessions are not configured (SESSION_SECRET missing)")
    limiter: auth.LoginLimiter = request.app.state.limiter
    key = (body.admin_username.strip().lower(), client_ip(request))
    if limiter.blocked(key):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again in a few minutes.")
    user = auth.authenticate(conn, body.admin_username, body.password)
    if user is None:
        limiter.record_failure(key)
        raise HTTPException(status_code=401, detail="Invalid credentials")
    limiter.clear(key)
    https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(auth.COOKIE, auth.make_token(secret, user), max_age=auth.SESSION_TTL,
                        httponly=True, secure=https, samesite="strict", path="/")
    return {"ok": True, "admin_username": user["username"]}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    if user["role"] == "super_admin":
        return {"username": user["username"], "role": "super_admin", "biz_id": None, "biz_name": None}
    biz = _business(conn, user["biz_id"])
    return {"username": user["username"], "role": user["role"], "biz_id": biz["biz_id"], "biz_name": biz["name"]}


def _super_only(user) -> None:
    if user["role"] != "super_admin":
        raise HTTPException(status_code=403, detail="Super admin only")


@router.get("/businesses")
def list_businesses(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    if user["role"] != "super_admin":
        raise HTTPException(status_code=403, detail="Super admin only")
    rows = conn.execute("SELECT biz_id, name FROM businesses WHERE status = 'active' ORDER BY name").fetchall()
    return [{"id": r["biz_id"], "name": r["name"]} for r in rows]


class NewAdminBody(BaseModel):
    username: str
    password: str


@router.get("/businesses/{biz_id}/admins")
def list_admins(biz_id: str, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    _super_only(user)
    _business(conn, biz_id)
    rows = conn.execute("SELECT username, role, created_at FROM users WHERE biz_id = ? ORDER BY user_id", (biz_id,)).fetchall()
    return [{"username": r["username"], "role": r["role"], "created_at": r["created_at"]} for r in rows]


@router.post("/businesses/{biz_id}/admins", status_code=201)
def create_admin(biz_id: str, body: NewAdminBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    """The super admin creates the login a business's sales team shares."""
    _super_only(user)
    _business(conn, biz_id)
    if auth.is_super_admin_name(body.username) or auth.find_user(conn, body.username) is not None:
        raise HTTPException(status_code=409, detail="That username is already taken.")
    try:
        auth.create_user(conn, body.username, body.password, "admin", biz_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "username": body.username.strip(), "biz_id": biz_id}


# ── chats ───────────────────────────────────────────────────────────
@router.get("/chats")
def chats(limit: int = 25, offset: int = 0, biz_id: str | None = None, search: str = "",
          user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    store = store_for(conn, user, biz_id)
    out = []
    for r in store.list_chat_summaries(max(1, min(limit, 100)), max(0, offset), search[:60]):
        out.append({
            "session_id": channels.session_id(store.biz_id, r["channel"], r["external_id"]),
            "guest_name": r["name"],
            "phone": r["phone"] or "",
            "last_message": (r["last_text"] or (f"[{r['last_type']}]" if r["last_type"] else "")),
            "role": _role(r["last_direction"] or "in"),
            "last_updated": r["last_updated"],
            "lead_status": r["result"] or "in_progress",
            # The panel's Actionables tab lists Hot and Warm chats: qualified and interested leads, and leads waiting for a person.
            "hot_label": "Hot" if r["result"] == "qualified" else
                         ("Warm" if r["bot_paused"] or r["result"] == "interested" else ""),
            "hot_score": 2 if r["result"] == "qualified" else (1 if r["bot_paused"] or r["result"] == "interested" else 0),
            "ai_paused": bool(r["bot_paused"]),
            "source": r["channel"],
            "remark": r["remark"] or "",
            "sales_outcome": {"outcome_code": r["outcome"]} if r["outcome"] else None,
        })
    return out


@router.get("/dashboard")
def dashboard(since: str, biz_id: str | None = None,
              user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    """Dashboard counts per status for chats active since `since` (an ISO time; the browser sends its local midnight).

    Counted in the database on every call, so the numbers do not depend on how many chats the panel has loaded."""
    try:
        start = datetime.fromisoformat(since.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail="since must be an ISO time")
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    store = store_for(conn, user, biz_id)
    counts = store.count_chats_by_status(start.astimezone(timezone.utc).isoformat(timespec="seconds"))
    return {"total": sum(counts.values()), **{s: counts.get(s, 0) for s in STATUSES}}


def _ad_of(m) -> dict:
    """The ad or post a lead wrote from: Meta puts it on the first message only. Shown to sales as a note."""
    if m["direction"] != "in" or not m["raw_json"]:
        return {}
    try:
        ref = (json.loads(m["raw_json"]) or {}).get("referral") or {}
    except ValueError:
        return {}
    if not ref:
        return {}
    return {"ad": {"headline": str(ref.get("headline") or "")[:200], "body": str(ref.get("body") or "")[:500],
                   "kind": str(ref.get("source_type") or "")}}


@router.get("/chat/{session_id}")
def chat(session_id: str, limit: int = 20, offset: int = 0,
         user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    store, channel, external_id, conv = session_store(conn, user, session_id)
    lead = _lead(store, conv)
    rows, has_more = store.list_messages_page(conv["conversation_id"], max(1, min(limit, 100)), max(0, offset))
    history = [{"role": _role(m["direction"]), "content": m["text"] or (f"[{m['msg_type']}]" if m["msg_type"] != "text" else ""),
                "created_at": m["created_at"], "message_id": m["wa_message_id"] if m["direction"] == "in" else None,
                **_ad_of(m)}
               for m in rows]
    if user["role"] == "super_admin":     # only the super admin sees or sets flags
        flags = store.reply_flags(conv["conversation_id"])
        for item, m in zip(history, rows):
            if _is_agent_reply(m):
                f = flags.get(m["message_id"])
                item["reply_id"] = m["message_id"]
                item["flag"] = {"category": f["category"], "note": f["note"], "status": f["status"]} if f else None
    contact = store.get_contact(conv["contact_id"])
    return {
        "history": history, "has_more": has_more, "source": conv["channel"], "origin": "",
        "ai_paused": bool(lead["bot_paused"]), "lead_status": lead["result"], "remark": lead["remark"],
        "sales_outcome": {"outcome_code": lead["outcome"]} if lead["outcome"] else None,
        "last_updated": history[-1]["created_at"] if history else conv["created_at"],
        "lead_context": {"name": contact["name"]},
        # What Meta has been told about this lead, with its reason when it refused.
        "meta": {"from_ad": bool(lead["ctwa_clid"]), "ad_without_click_id": bool(lead["ad_id"] and not lead["ctwa_clid"]),
                 "events": [{"name": e["event_name"], "status": e["status"], "error": e["error"],
                             "at": datetime.fromtimestamp(e["last_attempt_at"] or e["event_time"], timezone.utc).isoformat()}
                            for e in store.capi_events_of(lead["lead_id"])]},
    }


# ── sales actions ───────────────────────────────────────────────────
class PauseBody(BaseModel):
    session_id: str
    paused: bool


class StatusBody(BaseModel):
    session_id: str
    status: str
    value: float | None = None     # amount paid, required to confirm


class RemarkBody(BaseModel):
    session_id: str
    remark: str


class OutcomeBody(BaseModel):
    session_id: str
    outcome_code: str


class SendBody(BaseModel):
    session_id: str
    message: str
    reply_to_message_id: str | None = None
    image_url: str | None = None


@router.post("/pause")
def pause(body: PauseBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    store, _, _, conv = session_store(conn, user, body.session_id)
    _save_lead(store, conv, user, bot_paused=1 if body.paused else 0)
    return {"ok": True, "paused": body.paused}


@router.post("/lead-status")
def lead_status(body: StatusBody, request: Request, background: BackgroundTasks, user=Depends(current_user),
                conn: sqlite3.Connection = Depends(get_conn)):
    if body.status not in STATUSES:
        raise HTTPException(status_code=400, detail=f"status must be one of {STATUSES}")
    if body.status == "confirmed" and not (body.value and 0 < body.value < 1e9):
        raise HTTPException(status_code=400, detail="Enter the amount paid to confirm a lead")
    store, _, _, conv = session_store(conn, user, body.session_id)
    _save_lead(store, conv, user, result=body.status)
    capi.queue(conn, store.biz_id, _lead(store, conv)["lead_id"], body.value)
    sheets.queue(conn, store.biz_id, _lead(store, conv)["lead_id"])
    background.add_task(_send_events, request.app, store.biz_id)
    return {"ok": True, "status": body.status}


def _send_events(app, biz_id: str) -> None:
    conn = connect_for(app.state.settings)
    try:
        capi.send_pending(conn, app.state.capi, biz_id)
        sheets.send_pending(conn, app.state.sheets, biz_id)
    finally:
        conn.close()


@router.post("/lead-remark")
def lead_remark(body: RemarkBody, request: Request, background: BackgroundTasks, user=Depends(current_user),
                conn: sqlite3.Connection = Depends(get_conn)):
    store, _, _, conv = session_store(conn, user, body.session_id)
    _save_lead(store, conv, user, remark=body.remark.strip()[:2000])
    sheets.queue(conn, store.biz_id, _lead(store, conv)["lead_id"])
    background.add_task(_send_events, request.app, store.biz_id)
    return {"ok": True}


@router.post("/sales-outcome")
def sales_outcome(body: OutcomeBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    code = body.outcome_code.strip()
    if not code or len(code) > 60:
        raise HTTPException(status_code=400, detail="Invalid outcome")
    store, _, _, conv = session_store(conn, user, body.session_id)
    _save_lead(store, conv, user, outcome=code)
    return {"ok": True, "outcome": {"outcome_code": code}, "automation": {"state": "recorded"}}


@router.post("/send")
def send(body: SendBody, request: Request, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    text = body.message.strip()
    if body.image_url:
        raise HTTPException(status_code=501, detail="Sending images is not available yet")
    if not text:
        raise HTTPException(status_code=400, detail="Message is empty")
    store, channel, external_id, conv = session_store(conn, user, body.session_id)
    lead = _lead(store, conv)
    if not lead["bot_paused"]:
        raise HTTPException(status_code=409, detail={"code": "BOT_ACTIVE", "message": "Pause the bot before replying"})

    contact = store.get_contact(conv["contact_id"])
    try:
        msg_id = outbound.deliver(conn, request.app.state.sender, store, conv, contact, text,
                                  f"human:{user['username']}", body.reply_to_message_id)
    except WindowClosed:
        raise HTTPException(status_code=409, detail={"code": "WHATSAPP_24H_WINDOW_CLOSED"})
    except outbound.NotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except SendError as exc:
        raise HTTPException(status_code=502, detail=f"Send failed: {exc}")
    return {"ok": True, "message_id": msg_id}


@router.post("/upload")
def upload():
    raise HTTPException(status_code=501, detail="Image upload is not available yet")


class FlagBody(BaseModel):
    session_id: str
    reply_id: int
    category: str = ""     # facts, tone or other; empty removes the flag
    note: str = ""


@router.post("/reply-flag")
def reply_flag(body: FlagBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    if user["role"] != "super_admin":
        raise HTTPException(status_code=403, detail="Only the super admin can flag replies")
    if body.category not in ("", "facts", "tone", "other"):
        raise HTTPException(status_code=400, detail="category must be facts, tone or other")
    store, _, _, conv = session_store(conn, user, body.session_id)
    message = store.get_message(conv["conversation_id"], body.reply_id)
    if message is None or not _is_agent_reply(message):
        raise HTTPException(status_code=404, detail="Agent reply not found")
    with conn:
        if body.category:
            store.set_reply_flag(conv["conversation_id"], body.reply_id, body.category, body.note.strip()[:1000],
                                 user["username"])
        else:
            store.remove_reply_flag(conv["conversation_id"], body.reply_id)
    return {"ok": True}


# ── brief and traces ────────────────────────────────────────────────
@router.get("/lead-brief/{session_id}")
def lead_brief(session_id: str, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    store, channel, external_id, conv = session_store(conn, user, session_id)
    lead, contact = _lead(store, conv), store.get_contact(conv["contact_id"])
    if channel == channels.WHATSAPP:
        source = "Click-to-WhatsApp ad" if lead["ctwa_clid"] else "WhatsApp message"
    else:
        source = "Web chat"
    rows = [["Name", contact["name"] or "Not given"], ["Channel", "WhatsApp" if channel == channels.WHATSAPP else "Web chat"],
            ["Phone", ("+" + contact["phone"]) if contact["phone"] else "Not given"], ["Source", source]]
    if lead["ad_id"]:
        rows.append(["Ad ID", lead["ad_id"]])
    rows.append(["First message", lead["first_message_at"]])
    sections = [{"key": "lead", "title": "Lead", "rows": rows}]
    answers = json.loads(lead["answers_json"] or "{}")
    if answers:
        sections.append({"key": "answers", "title": "Answers", "rows": [[str(k), str(v)] for k, v in answers.items() if not str(k).startswith("_")]})
    pack = packs.load_pack(_business(conn, store.biz_id)["pack_id"])
    summary = pack.summary(businesses.get_config(conn, store.biz_id)[1].pack, answers)
    return {"sections": sections, "summary": summary, "last_updated": lead["updated_at"], "degraded": False}


def _trace_view(t) -> dict:
    inbound = json.loads(t["inbound_json"] or "{}")
    d = json.loads(t["detail_json"] or "{}")
    return {"created_at": t["created_at"], "user_message": d.get("user_message") or inbound.get("text", ""),
            "response_mode": t["status"], "persistence_status": t["status"], "error": t["error"],
            "decision": d.get("decision", {}), "nlu_output": d.get("understood"), "tool_output": d.get("check"),
            "state_before": d.get("state_before"), "state_after": d.get("state_after"),
            "reply": d.get("reply"), "config_version": t["config_version"], "code_version": t["code_version"],
            "timings": json.loads(t["timings_json"] or "{}")}


@router.get("/turn-traces/{session_id}")
def turn_traces(session_id: str, limit: int = 80, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    store, _, _, conv = session_store(conn, user, session_id)
    rows = store.list_traces_for_conversation(conv["conversation_id"], max(1, min(limit, 200)))
    return {"traces": [_trace_view(t) for t in rows]}


@router.get("/turn-traces-export/{session_id}")
def turn_traces_export(session_id: str, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    store, _, _, conv = session_store(conn, user, session_id)
    rows = store.list_traces_for_conversation(conv["conversation_id"], 1000)
    return {"session_id": session_id, "traces": [_trace_view(t) for t in rows]}
