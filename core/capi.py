"""Telling Meta what became of a Click-to-WhatsApp lead (Conversions API for Business Messaging).

Only leads that came from an ad (they carry its click ID) are sent, and only the click ID and the WhatsApp account:
no phone number, name or chat text. Which lead result sends which event is the business's config. A business
without a dataset ID sends nothing. Nothing here may stop a reply or a status change, so failures are only recorded.
"""
import logging
import os
import time

import httpx

from core import businesses
from core.sender import GRAPH_VERSION
from core.statuses import STAGES
from core.store import BizStore

log = logging.getLogger("vyapo.capi")
MAX_ATTEMPTS = 5
RETRY_AFTER = 60                 # seconds; also keeps two workers off the same event
MAX_AGE = 7 * 24 * 3600          # Meta refuses events older than a week


class CapiError(Exception):
    pass


class CapiSender:
    def send(self, dataset_id: str, token: str, payload: dict) -> None:
        try:
            r = httpx.post(f"https://graph.facebook.com/{GRAPH_VERSION}/{dataset_id}/events",
                           json=payload, headers={"Authorization": f"Bearer {token}"}, timeout=15)
        except httpx.HTTPError as exc:
            raise CapiError(f"network error: {type(exc).__name__}") from exc
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code == 200 and data.get("events_received"):
            return
        e = data.get("error") or {}
        why = e.get("error_user_msg") or e.get("message") or "no events received"
        raise CapiError(f"Meta error {e.get('code', r.status_code)}/{e.get('error_subcode', '-')}: {why}")


def queue(conn, biz_id: str, lead_id: int, value: float | None = None) -> None:
    """Note the events this lead's status calls for: its own and those of the stages it passed. Never raises."""
    try:
        meta = businesses.get_config(conn, biz_id)[1].meta
        if not (meta.capi_dataset_id and meta.waba_id):
            return
        store = BizStore(conn, biz_id)
        lead = store.get_lead(lead_id)
        status = lead["result"]
        if status not in STAGES or not lead["ctwa_clid"]:
            return
        at = int(time.time())
        with conn:
            for stage in STAGES[:STAGES.index(status) + 1]:
                name = meta.capi_events.get(stage)
                if not name or (name == "Purchase" and (stage != status or not value)):
                    continue                    # a purchase is only reported with its amount
                store.add_capi_event(lead_id, name, at, value if name == "Purchase" else None)
    except Exception:  # noqa: BLE001
        conn.rollback()
        log.exception("could not queue a Meta event for %s", biz_id)


def send_pending(conn, sender, biz_id: str) -> int:
    """Send what is owed for one business. Returns how many Meta accepted. Never raises."""
    sent = 0
    try:
        store = BizStore(conn, biz_id)
        at = int(time.time())
        due = store.due_capi_events(at - RETRY_AFTER)
        if not due:
            return 0
        config = businesses.get_config(conn, biz_id)[1]
        meta = config.meta
        token = os.getenv(config.whatsapp.access_token_env or "", "")
        if not (sender and token and meta.capi_dataset_id and meta.waba_id):
            return 0
        for e in due:
            key = (e["lead_id"], e["event_name"])
            if at - e["event_time"] > MAX_AGE:
                with conn:
                    store.finish_capi_event(*key, "failed", "older than 7 days, not sent")
                continue
            with conn:
                mine = store.claim_capi_event(*key, e["attempts"], at)
            if not mine:
                continue
            payload = {"data": [{
                "event_name": e["event_name"], "event_time": e["event_time"],
                "event_id": f"{biz_id}-{e['lead_id']}-{e['event_name']}",
                "action_source": "business_messaging", "messaging_channel": "whatsapp",
                "user_data": {"whatsapp_business_account_id": meta.waba_id, "ctwa_clid": e["ctwa_clid"]}}]}
            if e["value"] is not None:
                payload["data"][0]["custom_data"] = {"currency": meta.currency, "value": e["value"]}
            if meta.capi_test_code:
                payload["test_event_code"] = meta.capi_test_code
            conn.release()      # do not hold a pooled connection while Meta answers
            try:
                sender.send(meta.capi_dataset_id, token, payload)
            except CapiError as exc:
                log.warning("Meta event not accepted for %s: %s", biz_id, exc)
                with conn:
                    store.finish_capi_event(*key, "failed" if e["attempts"] + 1 >= MAX_ATTEMPTS else "pending", str(exc))
                continue
            with conn:
                store.finish_capi_event(*key, "sent")
            sent += 1
    except Exception:  # noqa: BLE001
        conn.rollback()
        log.exception("could not send Meta events for %s", biz_id)
    return sent
