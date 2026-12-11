"""One turn: Understand (AI) -> Remember (code) -> Decide (code) -> Compose (AI) -> Check (code) -> Send.

The core owns the plumbing: find the unanswered messages, call the pack, save the lead, send, trace.
The pack owns what to understand, decide, say and check. The core knows no industry.
"""
import json
import logging
import time
from dataclasses import dataclass, field

from core import businesses, capi, channels, outbound, packs, sheets, statuses, whatsapp
from core.budget import CappedLLM
from core.db import connect_for, now
from core.locks import conversation_lock
from core.sender import SendError, WindowClosed
from core.store import BizStore, StaleVersion

log = logging.getLogger("vyapo.pipeline")
HISTORY = 12   # messages the pack sees for context


@dataclass
class TurnContext:
    biz_id: str
    business_name: str
    channel: str
    pack_config: dict          # the business's `pack` values, already validated
    answers: dict              # what we know about the lead so far
    result: str                # one of core.statuses.STATUSES
    contact_name: str
    history: list              # [(role, text)] role is "lead", "bot" or "human", oldest first
    new_text: str              # the lead's unanswered message(s), joined
    first_reply: bool          # nothing has been sent to this lead yet
    llm: object
    greeting: str = ""         # a welcome the lead has already read that is not in `history` (web chat page)
    ad_id: str = ""            # the Click-to-WhatsApp ad the lead came from, if any
    ad_text: str = ""          # that ad's headline and body, if Meta sent them


@dataclass
class TurnOutcome:
    reply: str | None          # None = say nothing
    answers: dict              # the lead's answers after this turn
    result: str
    pause: bool = False        # hand the chat to a person
    detail: dict = field(default_factory=dict)   # for the turn trace


def _role(m) -> str:
    if m["direction"] == "in":
        return "lead"
    sent_by = json.loads(m["raw_json"] or "{}").get("sent_by", "")
    return "human" if sent_by.startswith("human:") else "bot"


def _save_lead(store: BizStore, conn, lead_id: int, **fields) -> None:
    for _ in range(3):
        lead = store.get_lead(lead_id)
        try:
            store.update_lead(lead_id, lead["version"], changed_by="agent", **fields)
            conn.commit()
            return
        except StaleVersion:
            conn.rollback()
    raise RuntimeError("the lead kept changing; not saved")


def run_job(app, biz_id: str, conversation_id: int | None, message_id: int | None, trace_id: int | None) -> None:
    """Background entry. Never raises: a failure is written to the turn trace."""
    llm = getattr(app.state, "llm", None)
    if llm is None or conversation_id is None or message_id is None or trace_id is None:
        return
    conn = None
    try:
        conn = connect_for(app.state.settings)
        run(conn, app.state.sender, llm, biz_id, conversation_id, message_id, trace_id)
        capi.send_pending(conn, getattr(app.state, "capi", None), biz_id)     # after the reply has gone
        sheets.send_pending(conn, getattr(app.state, "sheets", None), biz_id)
    except Exception as exc:  # noqa: BLE001
        log.exception("pipeline failed for %s", biz_id)
        try:
            if conn is None:
                conn = connect_for(app.state.settings)
            else:
                conn.rollback()     # Postgres refuses further work in a failed transaction
                conn.release()      # and the connection itself may be the thing that broke
            with conn:
                BizStore(conn, biz_id).set_trace_result(trace_id, "error", {}, error=f"{type(exc).__name__}: {exc}")
        except Exception:  # noqa: BLE001
            log.exception("could not record the failed turn %s for %s", trace_id, biz_id)
    finally:
        if conn is not None:
            conn.close()


def run(conn, sender, llm, biz_id: str, conversation_id: int, message_id: int, trace_id: int) -> str:
    """Answer the lead's latest message. Returns what happened (also written to the trace)."""
    store = BizStore(conn, biz_id)
    started = time.perf_counter()

    def finish(status: str, detail: dict | None = None, error: str = "") -> str:
        with conn:
            store.set_trace_result(trace_id, status, detail or {}, {"turn_ms": round((time.perf_counter() - started) * 1000, 1)}, error)
        return status

    conv = store.get_conversation(conversation_id)
    contact = store.get_contact(conv["contact_id"])
    version, config = businesses.get_config(conn, biz_id)
    biz = conn.execute("SELECT name, pack_id FROM businesses WHERE biz_id = ?", (biz_id,)).fetchone()
    pack = packs.load_pack(biz["pack_id"])
    if not config.pack or not hasattr(pack, "run_turn"):
        return finish("skipped_no_agent")

    conn.release()      # only reads so far; do not hold a pooled connection while waiting for an earlier turn
    with conversation_lock(biz_id, f"turn:{contact['channel']}:{contact['external_id']}"):
        last_in = store.last_message(conversation_id, "in")
        if last_in is None or last_in["message_id"] != message_id:
            return finish("skipped_newer_message")       # the newer message starts its own turn
        last_out = store.last_message(conversation_id, "out")
        if last_out and json.loads(last_out["raw_json"] or "{}").get("answers_up_to", 0) >= message_id:
            return finish("skipped_already_answered")
        lead = store.get_lead_by_contact(contact["contact_id"])
        if lead is None:
            return finish("skipped_bot_paused")
        answers = json.loads(lead["answers_json"] or "{}")
        if lead["bot_paused"]:
            # The agent is off. Once after a handover it confirms the message was passed on; a person who has
            # already written to this lead is left alone.
            hook = getattr(pack, "paused_reply", None)
            said = hook(config.pack, answers) if hook and not (last_out and _role(last_out) == "human") else None
            if not said:
                return finish("skipped_bot_paused")
            try:
                outbound.deliver(conn, sender, store, conv, contact, said[0], "bot", extra={"answers_up_to": message_id})
            except (WindowClosed, SendError, outbound.NotConfigured) as exc:
                return finish("send_failed", {"send_error": str(exc)}, str(exc))
            _save_lead(store, conn, lead["lead_id"], answers_json=json.dumps(said[1]))
            return finish("paused_acknowledged")
        if answers.get("opted_out"):
            return finish("skipped_opted_out")

        recent = store.recent_messages(conversation_id, 60)
        floor = last_out["message_id"] if last_out else 0
        new_text = "\n".join(m["text"] for m in recent if m["direction"] == "in" and m["message_id"] > floor and m["text"])
        history = [(_role(m), m["text"]) for m in recent if m["text"] and m["message_id"] <= (last_out["message_id"] if last_out else 0)][-HISTORY:]
        first_reply = not any(_role(m) == "bot" for m in recent)
        greeting = config.web.welcome_message if first_reply and contact["channel"] == channels.WEB else ""
        ad_text = next((t for m in reversed(recent) if m["direction"] == "in"
                        for t in [whatsapp.ad_text(json.loads(m["raw_json"] or "{}"))] if t), "")
        ctx = TurnContext(biz_id=biz_id, business_name=biz["name"], channel=contact["channel"], pack_config=config.pack,
                          answers=answers, result=lead["result"], contact_name=contact["name"] or "", history=history,
                          new_text=new_text, first_reply=first_reply, greeting=greeting, ad_id=lead["ad_id"] or "",
                          ad_text=ad_text,
                          llm=CappedLLM(llm, store, config.daily_model_calls))
        out: TurnOutcome = pack.run_turn(ctx)
        detail = {**out.detail, "user_message": new_text, "state_before": {"active_flow": "lead", "slots": {"lead": answers}}}

        # Someone else may have answered, or the lead written again, while the model was working.
        latest = store.last_message(conversation_id, "in")
        newer_out = store.last_message(conversation_id, "out")
        if latest["message_id"] != message_id or (newer_out and (last_out is None or newer_out["message_id"] != last_out["message_id"])):
            return finish("skipped_overtaken", detail)

        status, sent_id = "no_reply", None
        if out.reply:
            try:
                sent_id = outbound.deliver(conn, sender, store, conv, contact, out.reply, "bot",
                                           extra={"answers_up_to": message_id})
                status = "replied"
            except WindowClosed:
                status, detail["send_error"] = "send_failed", "WhatsApp 24 hour window closed"
            except (SendError, outbound.NotConfigured) as exc:
                status, detail["send_error"] = "send_failed", str(exc)
        after = dict(out.answers)
        if out.reply and status != "replied":
            after["_last_asked"] = answers.get("_last_asked")   # the question did not reach the lead
        current = store.get_lead(lead["lead_id"])["result"]      # a person may have changed it meanwhile
        fields = {"answers_json": json.dumps(after), "result": statuses.after_agent_turn(current, out.result)}
        if out.pause:
            fields["bot_paused"] = 1
        _save_lead(store, conn, lead["lead_id"], **fields)
        capi.queue(conn, biz_id, lead["lead_id"])
        sheets.queue(conn, biz_id, lead["lead_id"])
        detail["state_after"] = {"active_flow": "lead", "slots": {"lead": after}}
        detail["reply"] = out.reply
        if out.pause and status == "replied":
            status = "handover"
        return finish(status, detail, detail.get("send_error", ""))
