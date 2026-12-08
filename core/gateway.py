"""WhatsApp webhook: verify, find the business, de-duplicate, save the message, capture the ad click ID, trace."""
import json
import logging
import os

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from core import businesses, pipeline, whatsapp
from core.config import Settings
from core.db import connect_for, now
from core.channels import WHATSAPP
from core.inbound import Inbound, store_inbound

router = APIRouter()
log = logging.getLogger("vyapo.gateway")


def _to_inbound(m: whatsapp.InboundMessage) -> Inbound:
    return Inbound(channel=WHATSAPP, external_id=m.phone, phone=m.phone, text=m.text, msg_type=m.msg_type,
                   name=m.name, message_id=m.wa_message_id, ctwa_clid=m.ctwa_clid, ad_id=m.ad_id,
                   source_type=m.source_type, raw=m.raw)


def _audit(conn, biz_id, phone_number_id, result, reason, body: bytes) -> None:
    with conn:
        conn.execute(
            "INSERT INTO webhook_audit (biz_id, phone_number_id, result, reason, payload_json, created_at) VALUES (?,?,?,?,?,?)",
            (biz_id, phone_number_id, result, reason, body.decode("utf-8", "replace"), now()),
        )


@router.get("/webhooks/whatsapp")
def verify(request: Request):
    settings: Settings = request.app.state.settings
    q = request.query_params
    if (settings.verify_token and q.get("hub.mode") == "subscribe"
            and q.get("hub.verify_token") == settings.verify_token):
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(status_code=403, detail="Verification failed")


@router.post("/webhooks/whatsapp")
async def receive(request: Request, background: BackgroundTasks):
    body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256", "")
    settings: Settings = request.app.state.settings
    jobs: list = []
    response = _handle(settings, body, signature, jobs)
    for biz_id, stored in jobs:   # answered after the webhook has replied, so Meta is never kept waiting
        background.add_task(pipeline.run_job, request.app, biz_id, stored.conversation_id, stored.message_id, stored.trace_id)
    if "error" in response.get("results", []):
        # Not saved: an error status makes Meta send the webhook again. Messages that were saved are still answered
        # (the background tasks run), and come back as duplicates.
        return JSONResponse(response, status_code=500)
    return response


def _handle(settings: Settings, body: bytes, signature: str, jobs: list | None = None) -> dict:
    conn = connect_for(settings)
    try:
        try:
            payload = json.loads(body)
            if not isinstance(payload, dict):
                raise ValueError
        except ValueError:
            _audit(conn, None, "", "invalid_json", "", body)
            return {"status": "invalid_json"}

        pids = whatsapp.phone_number_ids(payload)
        if len(pids) < 2:
            return _handle_number(conn, settings, next(iter(pids), ""), payload, body, body, signature, jobs)

        # Meta bundled several numbers into one request. Each business gets, and has recorded, only its own part.
        # The signature covers the request as sent, so it is checked against the whole body.
        results = []
        for pid in sorted(pids):
            part = whatsapp.only_number(payload, pid)
            try:
                out = _handle_number(conn, settings, pid, part, json.dumps(part).encode(), body, signature, jobs)
                results += out.get("results", [])
            except Exception:  # noqa: BLE001  one business's problem must not lose another's messages
                log.exception("could not handle phone number %s in a bundled webhook", pid)
                results.append("error")          # answered with 500: Meta sends it again, saved ones are duplicates
        return {"status": "ok", "results": results}
    finally:
        conn.close()


def _handle_number(conn, settings: Settings, pid: str, payload: dict, record: bytes, signed: bytes, signature: str,
                   jobs: list | None) -> dict:
    """One phone number's webhook. `record` is what goes in the audit, `signed` what Meta signed."""
    biz = businesses.find_by_phone_number_id(conn, pid)
    if biz is None:
        _audit(conn, None, pid, "ignored_unknown_number", f"{1 if pid else 0} number(s) in payload", record)
        return {"status": "ignored_unknown_number"}
    biz_id = biz["biz_id"]

    config_version, config = businesses.get_config(conn, biz_id)
    secret = os.getenv(config.whatsapp.app_secret_env, "")
    if secret:
        if not whatsapp.verify_signature(secret, signed, signature):
            _audit(conn, biz_id, pid, "invalid_signature", "", record)
            raise HTTPException(status_code=403, detail="Invalid webhook signature")
    elif settings.allow_unsigned_webhooks:
        pass  # dev only
    else:
        _audit(conn, biz_id, pid, "missing_secret", config.whatsapp.app_secret_env, record)
        raise HTTPException(status_code=503, detail="Webhook secret not configured")

    messages = whatsapp.inbound_messages(payload)
    results = [store_inbound(conn, biz_id, config_version, _to_inbound(m)) for m in messages]
    if jobs is not None:
        jobs.extend((biz_id, r) for r in results if r == "stored")
    try:
        _audit(conn, biz_id, pid, "ok" if messages else "no_messages", f"{len(messages)} message(s)", record)
    except Exception:  # noqa: BLE001  the messages are saved; a missing audit row must not stop their replies
        log.exception("could not write the webhook audit for %s", biz_id)
    return {"status": "ok", "results": results}
