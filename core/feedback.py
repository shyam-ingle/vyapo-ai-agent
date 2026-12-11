"""Gathers what the feedback review reads: flags, chats, drop-offs, failures and status changes.

It only reads from the database. Names, phone numbers, emails and unapproved links are masked before anything is
written, because the file is read by a model. Masking is by pattern: a name a lead types that differs from their
profile name can get through.

Written to feedback/<stamp>/ (git-ignored): data.json (masked, for the review) and links.md (lead reference to panel
chat, for the owner only: it holds phone numbers).
"""
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core import businesses, channels
from core.db import make_read_only

SILENT_AFTER = timedelta(hours=24)
MAX_MESSAGES = 80

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>\"')\]]+", re.IGNORECASE)
_NUMBER = re.compile(r"\+?\d(?:[ \-.()]?\d){6,}")       # 7 or more digits: phone, passport or account numbers
_TOLD_NAME = re.compile(r"\b((?:my name is|mera naam|name\s*[:\-])\s*)([^\W\d_]+(?: [^\W\d_]+)?)", re.IGNORECASE)
_PERSONAL_KEY = re.compile(r"name|phone|mobile|email", re.IGNORECASE)


class Mask:
    """Hides one lead's personal details. What the business itself publishes (its config) stays readable."""

    def __init__(self, names: list[str], approved: str):
        words = {w for n in names for w in re.findall(r"[^\W\d_]{3,}", n or "")}
        self.names = re.compile(r"\b(" + "|".join(map(re.escape, sorted(words, key=len, reverse=True))) + r")\b",
                                re.IGNORECASE) if words else None
        self.approved = approved.lower()
        self.approved_digits = re.sub(r"\D", "", approved)

    def text(self, s: str, numbers: bool = True) -> str:
        """`numbers=False` keeps numbers: for the owner's own flag notes, which may give the right one."""
        s = _EMAIL.sub(lambda m: m[0] if m[0].lower() in self.approved else "[email]", s)
        s = _URL.sub(lambda m: m[0] if m[0].rstrip(".,").lower() in self.approved else "[link]", s)
        if numbers:
            s = _NUMBER.sub(lambda m: m[0] if re.sub(r"\D", "", m[0]) in self.approved_digits else "[number]", s)
        s = _TOLD_NAME.sub(r"\1[name]", s)
        return self.names.sub("[name]", s) if self.names else s

    def any(self, value):
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {k: "[hidden]" if _PERSONAL_KEY.search(str(k)) and v else self.any(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.any(v) for v in value]
        return value


def _who(m) -> str:
    if m["direction"] == "in":
        return "lead"
    return "team" if json.loads(m["raw_json"] or "{}").get("sent_by", "").startswith("human:") else "agent"


def _by(changed_by: str) -> str:
    return "team" if changed_by.startswith("human:") else changed_by


def _rows(conn, sql: str, *params) -> list:
    return conn.execute(sql, params).fetchall()


def _business(conn, biz, since: str, now: datetime) -> tuple[dict, list[tuple[str, str]]]:
    biz_id = biz["biz_id"]
    config = businesses.get_config(conn, biz_id)[1]
    approved = json.dumps(config.model_dump(), ensure_ascii=False)

    leads = _rows(conn, "SELECT * FROM leads WHERE biz_id = ? ORDER BY lead_id", biz_id)
    contacts = {r["contact_id"]: r for r in _rows(conn, "SELECT * FROM contacts WHERE biz_id = ?", biz_id)}
    messages: dict = {}
    for m in _rows(conn, "SELECT * FROM messages WHERE biz_id = ? ORDER BY message_id", biz_id):
        messages.setdefault(m["conversation_id"], []).append(m)
    flags: dict = {}
    for f in _rows(conn, "SELECT * FROM reply_flags WHERE biz_id = ? AND status = 'open'", biz_id):
        flags.setdefault(f["conversation_id"], {})[f["message_id"]] = f
    history: dict = {}
    for h in _rows(conn, "SELECT * FROM lead_status_history WHERE biz_id = ? ORDER BY history_id", biz_id):
        history.setdefault(h["lead_id"], []).append(h)
    traces: dict = {}
    for t in _rows(conn, "SELECT * FROM turn_traces WHERE biz_id = ? AND created_at >= ? ORDER BY trace_id",
                   biz_id, since):
        traces.setdefault(t["conversation_id"], []).append(t)

    chats, drop_offs, links = [], [], []
    for lead in leads:
        conv_id, contact = lead["conversation_id"], contacts[lead["contact_id"]]
        thread = messages.get(conv_id, [])
        answers = json.loads(lead["answers_json"] or "{}")
        # A name the lead typed is hidden everywhere in their chat, so a reply that repeats it does not give it away.
        told = [n for m in thread if m["direction"] == "in" for _, n in _TOLD_NAME.findall(m["text"])]
        mask = Mask([contact["name"], *told], approved)
        ref = f"{biz_id}-L{lead['lead_id']}"
        last = thread[-1] if thread else None
        silent = bool(last and last["direction"] == "out" and not lead["bot_paused"] and lead["result"] != "junk"
                      and now - datetime.fromisoformat(last["created_at"]) >= SILENT_AFTER)
        if silent:
            drop_offs.append({"ref": ref, "status": lead["result"], "waiting_on": answers.get("_last_asked"),
                              "ad_id": lead["ad_id"], "silent_since": last["created_at"],
                              "lead_messages": sum(m["direction"] == "in" for m in thread),
                              "last_message": mask.text(last["text"])})
        new = any(m["created_at"] >= since for m in thread)
        changed = [h for h in history.get(lead["lead_id"], []) if h["created_at"] >= since]
        problems = []
        for t in traces.get(conv_id, []):
            detail = json.loads(t["detail_json"] or "{}")
            check = detail.get("check") or {}
            if t["error"] or detail.get("rejected_reply") or check.get("passed") is False:
                problems.append({"at": t["created_at"], **mask.any({
                    "turn": t["status"], "error": t["error"],
                    "lead_said": detail.get("user_message"), "understood": detail.get("understood"),
                    "next_action": (detail.get("decision") or {}).get("next_action"),
                    "blocked_reply": detail.get("rejected_reply"), "check": check})})
        flagged = flags.get(conv_id, {})
        if not (new or flagged or changed or problems or silent):
            continue
        transcript = []
        for i, m in enumerate(thread):
            flag = flagged.get(m["message_id"])
            if i < len(thread) - MAX_MESSAGES and not flag:
                continue
            item = {"at": m["created_at"], "from": _who(m),
                    "text": mask.text(m["text"]) if m["text"] else f"[{m['msg_type']}]"}
            if flag:
                item["flag"] = {"category": flag["category"], "note": mask.text(flag["note"], numbers=False)}
            transcript.append(item)
        chats.append({
            "ref": ref, "channel": contact["channel"], "status": lead["result"], "ad_id": lead["ad_id"],
            "handed_over": bool(lead["bot_paused"]), "outcome": lead["outcome"], "remark": mask.text(lead["remark"]),
            "answers": mask.any({k: v for k, v in answers.items() if not str(k).startswith("_")}),
            "new_since_last_run": new,
            "status_changes": [{"at": h["created_at"], "from": h["from_status"], "to": h["to_status"],
                                "by": _by(h["changed_by"])} for h in changed],
            "problems": problems, "messages": transcript})
        panel = config.sheets.panel_url if config.sheets else ""
        session = channels.session_id(biz_id, contact["channel"], contact["external_id"])
        links.append((ref, f"{panel}/admin/?chat={session}" if panel else session))

    by_ad: dict = {}
    for lead in leads:
        by_ad.setdefault(lead["ad_id"] or "no ad", Counter())[lead["result"]] += 1
    return {
        "biz_id": biz_id, "pack": biz["pack_id"], "config_version": businesses.get_config(conn, biz_id)[0],
        "totals": {"leads": len(leads), "by_status": dict(Counter(l["result"] for l in leads)),
                   "by_ad": {ad: dict(c) for ad, c in by_ad.items()},
                   "drop_offs_by_question": dict(Counter(str(d["waiting_on"]) for d in drop_offs))},
        "drop_offs": drop_offs, "chats": chats}, links


def last_run(root: Path) -> str:
    """The cut-off of the latest run that ended in a report, or "" for everything."""
    done = sorted(root.glob("*/report.md"))
    if not done:
        return ""
    return json.loads((done[-1].parent / "data.json").read_text())["until"]


def export(conn, root: Path, since: str | None = None, now: datetime | None = None) -> Path:
    """Write one run's files and return its folder. The database is made read-only for this connection first."""
    make_read_only(conn)
    now = now or datetime.now(timezone.utc)
    since = last_run(root) if since is None else since
    data = {"since": since, "until": now.isoformat(timespec="seconds"), "businesses": []}
    links = []
    for biz in _rows(conn, "SELECT biz_id, pack_id FROM businesses WHERE status = 'active' ORDER BY biz_id"):
        business, found = _business(conn, biz, since, now)
        data["businesses"].append(business)
        links += found
    folder = root / f"{now:%Y-%m-%d_%H%M%S}"
    folder.mkdir(parents=True)
    (folder / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    (folder / "links.md").write_text("# Chats in this run (holds phone numbers)\n\n"
                                     + "".join(f"- {ref}: {url}\n" for ref, url in links))
    return folder
