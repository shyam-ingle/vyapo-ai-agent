"""Answer leads left without a reply, once after the app starts.

A restart while a reply was being written, or a failed send, leaves the lead's message last in its chat. This finds
those and runs the normal turn for them. It only runs at startup, so a failure between two restarts waits for the next.

Limits: messages from the last 24 hours (WhatsApp's free window), at most MAX_ATTEMPTS tries for one message (so
repeated restarts cannot keep spending model calls), and at most LIMIT chats per business. It starts after a short
delay so a previous instance that is still shutting down can finish its own replies first.
"""
import json
import logging
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from core import capi, followup, pipeline, sheets
from core.db import connect_for
from core.store import BizStore

log = logging.getLogger("vyapo.recovery")
DELAY_SECONDS = 60
MIN_AGE = timedelta(seconds=60)
MAX_AGE = timedelta(hours=24)
MAX_ATTEMPTS = 2
LIMIT = 50


def _stamp(at: datetime) -> str:
    return at.isoformat(timespec="seconds")


def _pending(settings) -> list[tuple]:
    """Collect the work and count the attempt before doing it, so a crash during a turn still counts."""
    at = datetime.now(timezone.utc)
    jobs = []
    conn = connect_for(settings)
    try:
        for biz in conn.execute("SELECT biz_id FROM businesses WHERE status = 'active'").fetchall():
            store = BizStore(conn, biz["biz_id"])
            for row in store.unanswered(_stamp(at - MAX_AGE), _stamp(at - MIN_AGE), LIMIT):
                timings = json.loads(row["timings_json"] or "{}")
                tries = timings.get("recovery_attempts", 0)
                if tries >= MAX_ATTEMPTS:
                    continue
                with conn:
                    store.set_trace_timings(row["trace_id"], {**timings, "recovery_attempts": tries + 1})
                jobs.append((store.biz_id, row["conversation_id"], row["message_id"], row["trace_id"]))
    finally:
        conn.close()
    return jobs


def recover(app) -> int:
    """Run one pass. Returns how many turns were started. Never raises."""
    send_events(app)
    if getattr(app.state, "llm", None) is None:      # the agent is off: nothing to answer with
        return 0
    try:
        jobs = _pending(app.state.settings)
    except Exception:  # noqa: BLE001
        log.exception("could not look for unanswered messages")
        return 0
    if jobs:
        log.warning("answering %d chat(s) left without a reply", len(jobs))
    for job in jobs:      # one at a time: no burst of model calls
        pipeline.run_job(app, *job)
    return len(jobs)


def send_events(app) -> None:
    """Meta events still owed from before the restart. Never raises."""
    try:
        conn = connect_for(app.state.settings)
        try:
            for biz in conn.execute("SELECT biz_id FROM businesses WHERE status = 'active'").fetchall():
                capi.send_pending(conn, getattr(app.state, "capi", None), biz["biz_id"])
                sheets.send_pending(conn, getattr(app.state, "sheets", None), biz["biz_id"])
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        log.exception("could not look for unsent Meta events")


@asynccontextmanager
async def lifespan(app):
    timer = threading.Timer(DELAY_SECONDS, recover, args=(app,))
    timer.daemon = True
    timer.start()
    stop = threading.Event()
    threading.Thread(target=followup.run_forever, args=(app, stop), daemon=True).start()
    try:
        yield
    finally:
        stop.set()
        timer.cancel()
