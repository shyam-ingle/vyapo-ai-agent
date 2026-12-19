"""Business-scoped data layer.

A BizStore is bound to one biz_id and puts it on every query. Application code
reads and writes chats, leads and traces only through it (the same idea as
hotel_id in BKAI Vanika, in one place instead of scattered over the app).
"""
import json
import re
import sqlite3
from typing import Any

from core.db import now


class StaleVersion(Exception):
    """The lead changed since it was read. Reload and try again."""


LEAD_UPDATABLE = {"answers_json", "result", "owner", "bot_paused", "remark", "outcome"}


class BizStore:
    def __init__(self, conn: sqlite3.Connection, biz_id: str):
        if not biz_id or not isinstance(biz_id, str):
            raise ValueError("BizStore needs a biz_id")
        self.conn = conn
        self.biz_id = biz_id

    # model usage
    def take_model_call(self, cap: int) -> bool:
        """Count one paid model call for today (UTC). False when the cap is already reached."""
        day = now()[:10]
        with self.conn:
            self.conn.execute("INSERT INTO model_usage (biz_id, day, calls) VALUES (?,?,0) ON CONFLICT (biz_id, day) DO NOTHING",
                              (self.biz_id, day))
            cur = self.conn.execute("UPDATE model_usage SET calls = calls + 1 WHERE biz_id = ? AND day = ? AND calls < ?",
                                    (self.biz_id, day, cap))
        return cur.rowcount == 1

    # contacts
    def upsert_contact(self, channel: str, external_id: str, name: str = "", phone: str = "") -> sqlite3.Row:
        """A contact is one sender on one channel. A later name or phone only fills in, it never blanks."""
        self.conn.execute(
            "INSERT INTO contacts (biz_id, channel, external_id, phone, name, created_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT (biz_id, channel, external_id) DO UPDATE SET "
            "name = CASE WHEN excluded.name <> '' THEN excluded.name ELSE contacts.name END, "
            "phone = CASE WHEN excluded.phone <> '' THEN excluded.phone ELSE contacts.phone END",
            (self.biz_id, channel, external_id, phone, name, now()),
        )
        return self.conn.execute(
            "SELECT * FROM contacts WHERE biz_id = ? AND channel = ? AND external_id = ?",
            (self.biz_id, channel, external_id),
        ).fetchone()

    def get_contact(self, contact_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM contacts WHERE biz_id = ? AND contact_id = ?", (self.biz_id, contact_id)
        ).fetchone()

    # conversations
    def get_or_create_conversation(self, contact_id: int) -> sqlite3.Row:
        self.conn.execute(
            "INSERT OR IGNORE INTO conversations (biz_id, contact_id, channel, created_at) "
            "SELECT biz_id, contact_id, channel, CAST(? AS TEXT) FROM contacts WHERE biz_id = ? AND contact_id = ?",
            (now(), self.biz_id, contact_id),
        )
        return self.conn.execute(
            "SELECT * FROM conversations WHERE biz_id = ? AND contact_id = ?", (self.biz_id, contact_id)
        ).fetchone()

    def get_conversation(self, conversation_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM conversations WHERE biz_id = ? AND conversation_id = ?",
            (self.biz_id, conversation_id),
        ).fetchone()

    def list_conversations(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM conversations WHERE biz_id = ? ORDER BY conversation_id", (self.biz_id,)
        ).fetchall()

    def conversations_active_since(self, since: str) -> list[sqlite3.Row]:
        """Chats where the lead has written since `since`."""
        return self.conn.execute(
            "SELECT * FROM conversations WHERE biz_id = ? AND last_user_message_at >= ?", (self.biz_id, since)
        ).fetchall()

    def get_conversation_by_external(self, channel: str, external_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT c.* FROM conversations c JOIN contacts ct ON ct.biz_id = c.biz_id AND ct.contact_id = c.contact_id "
            "WHERE c.biz_id = ? AND ct.channel = ? AND ct.external_id = ?", (self.biz_id, channel, external_id)
        ).fetchone()

    def list_chat_summaries(self, limit: int, offset: int, search: str = "") -> list[sqlite3.Row]:
        """Inbox rows, newest activity first: contact, lead and the last message.

        `search` narrows them: a phone number looks at the number, anything else at the contact name.
        Under 3 characters it is ignored."""
        where, params = "", ()
        text = (search or "").strip().lower()
        if re.fullmatch(r"[\d\s+\-()]+", text):
            text = re.sub(r"\D", "", text)
            if len(text) >= 3:
                where = " AND (ct.phone LIKE ? OR (ct.channel = 'whatsapp' AND ct.external_id LIKE ?))"
                params = (f"%{text}%", f"%{text}%")
        else:
            text = re.sub(r"[%_\\]", "", text)
            if len(text) >= 3:
                where, params = " AND LOWER(ct.name) LIKE ?", (f"%{text}%",)
        return self.conn.execute(
            f"""
            SELECT ct.channel, ct.external_id, ct.phone, ct.name, l.result, l.bot_paused, l.remark, l.outcome,
                   m.text AS last_text, m.msg_type AS last_type, m.direction AS last_direction,
                   m.created_at AS last_updated
            FROM conversations c
            JOIN contacts ct ON ct.biz_id = c.biz_id AND ct.contact_id = c.contact_id
            LEFT JOIN leads l ON l.biz_id = c.biz_id AND l.contact_id = c.contact_id
            LEFT JOIN messages m ON m.biz_id = c.biz_id AND m.message_id = (
                SELECT MAX(message_id) FROM messages WHERE biz_id = c.biz_id AND conversation_id = c.conversation_id)
            WHERE c.biz_id = ?{where}
            ORDER BY COALESCE(m.created_at, c.created_at) DESC, c.conversation_id DESC
            LIMIT ? OFFSET ?
            """,
            (self.biz_id, *params, limit, offset),
        ).fetchall()

    def count_chats_by_status(self, since: str) -> dict[str, int]:
        """Chats with activity (last message, else creation) at or after `since`, counted per lead status.

        Same rule as the inbox's date filter, but counted by the database: a few small rows come back, not every chat."""
        rows = self.conn.execute(
            """
            SELECT COALESCE(l.result, 'in_progress') AS status, COUNT(*) AS n
            FROM conversations c
            LEFT JOIN leads l ON l.biz_id = c.biz_id AND l.contact_id = c.contact_id
            LEFT JOIN messages m ON m.biz_id = c.biz_id AND m.message_id = (
                SELECT MAX(message_id) FROM messages WHERE biz_id = c.biz_id AND conversation_id = c.conversation_id)
            WHERE c.biz_id = ? AND COALESCE(m.created_at, c.created_at) >= ?
            GROUP BY COALESCE(l.result, 'in_progress')
            """,
            (self.biz_id, since),
        ).fetchall()
        return {r["status"]: r["n"] for r in rows}

    def touch_user_message(self, conversation_id: int, at: str) -> None:
        self.conn.execute(
            "UPDATE conversations SET last_user_message_at = ? WHERE biz_id = ? AND conversation_id = ?",
            (at, self.biz_id, conversation_id),
        )

    # messages
    def add_message(self, conversation_id: int, direction: str, wa_message_id: str | None,
                    msg_type: str, text: str, raw: dict) -> int | None:
        """Save a message. Returns its id, or None if this wa_message_id was already saved."""
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO messages (biz_id, conversation_id, direction, wa_message_id, msg_type, text, raw_json, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (self.biz_id, conversation_id, direction, wa_message_id, msg_type, text, json.dumps(raw), now()),
        )
        return cur.lastrowid if cur.rowcount else None

    def list_messages(self, conversation_id: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM messages WHERE biz_id = ? AND conversation_id = ? ORDER BY message_id",
            (self.biz_id, conversation_id),
        ).fetchall()

    def messages_after(self, conversation_id: int, after_id: int, limit: int = 100) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM messages WHERE biz_id = ? AND conversation_id = ? AND message_id > ? ORDER BY message_id LIMIT ?",
            (self.biz_id, conversation_id, after_id, limit),
        ).fetchall()

    def list_messages_page(self, conversation_id: int, limit: int, offset: int) -> tuple[list[sqlite3.Row], bool]:
        """Newest-first paging, returned oldest-first. The flag says whether older messages remain."""
        rows = self.conn.execute(
            "SELECT * FROM messages WHERE biz_id = ? AND conversation_id = ? ORDER BY message_id DESC LIMIT ? OFFSET ?",
            (self.biz_id, conversation_id, limit + 1, offset),
        ).fetchall()
        return list(reversed(rows[:limit])), len(rows) > limit

    # leads
    def get_or_create_lead(self, contact_id: int, conversation_id: int, first_message_at: str,
                           ctwa_clid: str = "", ad_id: str = "", source_type: str = "") -> sqlite3.Row:
        """One lead per contact. The click ID and ad ID come from the first message and are never overwritten,
        except to fill them in if the first message had none."""
        ts = now()
        self.conn.execute(
            "INSERT OR IGNORE INTO leads (biz_id, contact_id, conversation_id, ctwa_clid, ad_id, source_type, "
            "first_message_at, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (self.biz_id, contact_id, conversation_id, ctwa_clid, ad_id, source_type, first_message_at, ts, ts),
        )
        if ctwa_clid:
            self.conn.execute(
                "UPDATE leads SET ctwa_clid = ?, ad_id = ?, source_type = ?, updated_at = ? "
                "WHERE biz_id = ? AND contact_id = ? AND ctwa_clid = ''",
                (ctwa_clid, ad_id, source_type, ts, self.biz_id, contact_id),
            )
        return self.conn.execute(
            "SELECT * FROM leads WHERE biz_id = ? AND contact_id = ?", (self.biz_id, contact_id)
        ).fetchone()

    # Conversions API events
    def add_capi_event(self, lead_id: int, event_name: str, event_time: int, value: float | None = None) -> None:
        """Does nothing if this lead already has this event."""
        self.conn.execute(
            "INSERT OR IGNORE INTO capi_events (biz_id, lead_id, event_name, event_time, value, created_at) "
            "VALUES (?,?,?,?,?,?)", (self.biz_id, lead_id, event_name, event_time, value, now()))

    def due_capi_events(self, tried_before: int, limit: int = 20) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT e.*, l.ctwa_clid FROM capi_events e JOIN leads l ON l.biz_id = e.biz_id AND l.lead_id = e.lead_id "
            "WHERE e.biz_id = ? AND e.status = 'pending' AND e.last_attempt_at <= ? ORDER BY e.event_time LIMIT ?",
            (self.biz_id, tried_before, limit)).fetchall()

    def claim_capi_event(self, lead_id: int, event_name: str, attempts: int, at: int) -> bool:
        """Count the attempt before making it. False means someone else is sending this one."""
        return self.conn.execute(
            "UPDATE capi_events SET attempts = ?, last_attempt_at = ? "
            "WHERE biz_id = ? AND lead_id = ? AND event_name = ? AND status = 'pending' AND attempts = ?",
            (attempts + 1, at, self.biz_id, lead_id, event_name, attempts)).rowcount == 1

    def finish_capi_event(self, lead_id: int, event_name: str, status: str, error: str = "") -> None:
        self.conn.execute(
            "UPDATE capi_events SET status = ?, error = ? WHERE biz_id = ? AND lead_id = ? AND event_name = ?",
            (status, error[:500], self.biz_id, lead_id, event_name))

    def capi_events_of(self, lead_id: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT event_name, status, error, event_time, last_attempt_at FROM capi_events "
            "WHERE biz_id = ? AND lead_id = ? ORDER BY event_time", (self.biz_id, lead_id)).fetchall()

    # Google Sheet rows owed
    def sheet_row(self, lead_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM sheet_sync WHERE biz_id = ? AND lead_id = ?", (self.biz_id, lead_id)).fetchone()

    def queue_sheet_row(self, lead_id: int, content_hash: str) -> None:
        """Owe this lead's row to the sheet again, with the content it now has."""
        self.conn.execute(
            "INSERT INTO sheet_sync (biz_id, lead_id, status, content_hash, updated_at) VALUES (?,?,'pending',?,?) "
            "ON CONFLICT (biz_id, lead_id) DO UPDATE SET status = 'pending', content_hash = excluded.content_hash, "
            "attempts = 0, last_attempt_at = 0, error = '', updated_at = excluded.updated_at",
            (self.biz_id, lead_id, content_hash, now()))

    def due_sheet_rows(self, tried_before: int, limit: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM sheet_sync WHERE biz_id = ? AND status = 'pending' AND last_attempt_at <= ? "
            "ORDER BY lead_id LIMIT ?", (self.biz_id, tried_before, limit)).fetchall()

    def claim_sheet_row(self, lead_id: int, attempts: int, at: int) -> bool:
        """True for the one worker that gets to send this row now."""
        cur = self.conn.execute(
            "UPDATE sheet_sync SET attempts = ?, last_attempt_at = ? WHERE biz_id = ? AND lead_id = ? "
            "AND status = 'pending' AND attempts = ?", (attempts + 1, at, self.biz_id, lead_id, attempts))
        return cur.rowcount == 1

    def finish_sheet_row(self, lead_id: int, content_hash: str, status: str, error: str = "") -> None:
        """Only if the row has not been queued again with newer content meanwhile."""
        self.conn.execute(
            "UPDATE sheet_sync SET status = ?, error = ? WHERE biz_id = ? AND lead_id = ? AND content_hash = ?",
            (status, error, self.biz_id, lead_id, content_hash))

    def get_lead_by_contact(self, contact_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM leads WHERE biz_id = ? AND contact_id = ?", (self.biz_id, contact_id)
        ).fetchone()

    def get_lead(self, lead_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM leads WHERE biz_id = ? AND lead_id = ?", (self.biz_id, lead_id)
        ).fetchone()

    def list_leads(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM leads WHERE biz_id = ? ORDER BY lead_id", (self.biz_id,)
        ).fetchall()

    def update_lead(self, lead_id: int, expected_version: int, changed_by: str = "system", **fields: Any) -> int:
        """Versioned save. Raises StaleVersion if someone else saved first. Returns the new version."""
        bad = set(fields) - LEAD_UPDATABLE
        if bad or not fields:
            raise ValueError(f"Cannot update lead fields: {sorted(bad) or 'none given'}")
        before = self.get_lead(lead_id) if "result" in fields else None
        sets = ", ".join(f"{k} = ?" for k in fields)
        cur = self.conn.execute(
            f"UPDATE leads SET {sets}, version = version + 1, updated_at = ? "
            "WHERE biz_id = ? AND lead_id = ? AND version = ?",
            (*fields.values(), now(), self.biz_id, lead_id, expected_version),
        )
        if cur.rowcount == 0:
            raise StaleVersion(f"lead {lead_id} is not at version {expected_version}")
        # In the same transaction as the save. The version check above means `before` is what was replaced.
        if before is not None and before["result"] != fields["result"]:
            self.conn.execute(
                "INSERT INTO lead_status_history (biz_id, lead_id, from_status, to_status, changed_by, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (self.biz_id, lead_id, before["result"], fields["result"], changed_by, now()))
        return expected_version + 1

    def status_history(self, lead_id: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM lead_status_history WHERE biz_id = ? AND lead_id = ? ORDER BY history_id",
            (self.biz_id, lead_id)).fetchall()

    # reply flags
    def get_message(self, conversation_id: int, message_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM messages WHERE biz_id = ? AND conversation_id = ? AND message_id = ?",
            (self.biz_id, conversation_id, message_id)).fetchone()

    def set_reply_flag(self, conversation_id: int, message_id: int, category: str, note: str, by: str) -> None:
        """Flag a reply, or change its flag. A changed flag is open again."""
        at = now()
        self.conn.execute(
            "INSERT INTO reply_flags (biz_id, message_id, conversation_id, category, note, flagged_by, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (biz_id, message_id) DO UPDATE SET category = excluded.category, "
            "note = excluded.note, flagged_by = excluded.flagged_by, status = 'open', updated_at = excluded.updated_at",
            (self.biz_id, message_id, conversation_id, category, note, by, at, at))

    def remove_reply_flag(self, conversation_id: int, message_id: int) -> None:
        self.conn.execute("DELETE FROM reply_flags WHERE biz_id = ? AND conversation_id = ? AND message_id = ?",
                          (self.biz_id, conversation_id, message_id))

    def reply_flags(self, conversation_id: int) -> dict[int, sqlite3.Row]:
        rows = self.conn.execute("SELECT * FROM reply_flags WHERE biz_id = ? AND conversation_id = ?",
                                 (self.biz_id, conversation_id)).fetchall()
        return {r["message_id"]: r for r in rows}

    # traces
    def start_trace(self, wa_message_id: str | None, config_version: int | None, code_version: str,
                    inbound: dict) -> int:
        cur = self.conn.execute(
            "INSERT INTO turn_traces (biz_id, wa_message_id, config_version, code_version, status, inbound_json, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (self.biz_id, wa_message_id, config_version, code_version, "received", json.dumps(inbound), now()),
        )
        return cur.lastrowid

    def finish_trace(self, trace_id: int, status: str, conversation_id: int | None = None,
                     error: str = "", timings: dict | None = None) -> None:
        self.conn.execute(
            "UPDATE turn_traces SET status = ?, conversation_id = ?, error = ?, timings_json = ? "
            "WHERE biz_id = ? AND trace_id = ?",
            (status, conversation_id, error, json.dumps(timings or {}), self.biz_id, trace_id),
        )

    def set_trace_result(self, trace_id: int, status: str, detail: dict, timings: dict | None = None,
                         error: str = "") -> None:
        row = self.conn.execute("SELECT timings_json FROM turn_traces WHERE biz_id = ? AND trace_id = ?",
                                (self.biz_id, trace_id)).fetchone()
        merged = {**json.loads(row["timings_json"] or "{}"), **(timings or {})} if row else (timings or {})
        self.conn.execute(
            "UPDATE turn_traces SET status = ?, detail_json = ?, timings_json = ?, error = ? "
            "WHERE biz_id = ? AND trace_id = ?",
            (status, json.dumps(detail), json.dumps(merged), error, self.biz_id, trace_id))

    def last_message(self, conversation_id: int, direction: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM messages WHERE biz_id = ? AND conversation_id = ? AND direction = ? "
            "ORDER BY message_id DESC LIMIT 1", (self.biz_id, conversation_id, direction)).fetchone()

    def recent_messages(self, conversation_id: int, limit: int) -> list[sqlite3.Row]:
        rows = self.conn.execute(
            "SELECT * FROM messages WHERE biz_id = ? AND conversation_id = ? ORDER BY message_id DESC LIMIT ?",
            (self.biz_id, conversation_id, limit)).fetchall()
        return list(reversed(rows))

    def list_traces_for_conversation(self, conversation_id: int, limit: int) -> list[sqlite3.Row]:
        rows = self.conn.execute(
            "SELECT * FROM turn_traces WHERE biz_id = ? AND conversation_id = ? ORDER BY trace_id DESC LIMIT ?",
            (self.biz_id, conversation_id, limit),
        ).fetchall()
        return list(reversed(rows))

    def unanswered(self, since: str, until: str, limit: int) -> list[sqlite3.Row]:
        """Chats whose last message is the lead's, written between `since` and `until`, whose turn never finished or
        failed. Turns that ended in silence on purpose (paused, opted out) are not listed."""
        return self.conn.execute(
            """
            SELECT m.conversation_id, m.message_id, t.trace_id, t.timings_json
            FROM messages m
            JOIN turn_traces t ON t.biz_id = m.biz_id AND t.trace_id = (
                SELECT MAX(trace_id) FROM turn_traces
                WHERE biz_id = m.biz_id AND conversation_id = m.conversation_id AND status <> 'duplicate')
            WHERE m.biz_id = ? AND m.direction = 'in' AND m.created_at >= ? AND m.created_at <= ?
              AND m.message_id = (SELECT MAX(message_id) FROM messages
                                  WHERE biz_id = m.biz_id AND conversation_id = m.conversation_id)
              AND t.status IN ('stored', 'send_failed', 'error')
            ORDER BY m.message_id LIMIT ?
            """,
            (self.biz_id, since, until, limit),
        ).fetchall()

    def set_trace_timings(self, trace_id: int, timings: dict) -> None:
        self.conn.execute("UPDATE turn_traces SET timings_json = ? WHERE biz_id = ? AND trace_id = ?",
                          (json.dumps(timings), self.biz_id, trace_id))

    def list_traces(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM turn_traces WHERE biz_id = ? ORDER BY trace_id", (self.biz_id,)
        ).fetchall()
