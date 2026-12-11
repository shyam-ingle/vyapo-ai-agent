"""A business's leads in a Google Sheet: one row per lead, updated in place as its status and answers change.
A lead that turns junk is taken out of the sheet.

Which statuses are listed and which columns are shown is the business's config (`sheets`). The service account key
is in the environment, never in the config. The row is found by lead id (a hidden last column), so people may sort,
filter and add their own columns to the right. Nothing here may stop a reply or a status change: failures are only
recorded and retried.
"""
import hashlib
import json
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from core import businesses, channels, packs
from core.summary import readable
from core.store import BizStore

log = logging.getLogger("vyapo.sheets")
MAX_ATTEMPTS = 5
RETRY_AFTER = 60                 # seconds; also keeps two workers off the same row
BATCH = 40                       # rows per Google round trip
ID_TITLE = "Lead ID"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
STATUS_LABELS = ["Interested", "Qualified", "Confirmed", "In progress", "Junk"]
# (background, text) of each status chip
CHIPS = {"Interested": ("#DCEBFF", "#1A56B0"), "Qualified": ("#D8F3E3", "#17693A"), "Confirmed": ("#FFE9A8", "#7A5A00"),
         "In progress": ("#EDEFF0", "#555B60"), "Junk": ("#FBDADA", "#9B1C1C")}
HEADER_BG, HEADER_FG, BAND = "#0E7C7B", "#FFFFFF", "#F2F8F8"
ROWS = 3000                      # rows given the dropdown and formatting
_writing = threading.Lock()


class SheetsError(Exception):
    pass


# ── what goes in a row ──────────────────────────────────────────────
def titles(cfg) -> list[str]:
    return [c.title for c in cfg.columns] + [ID_TITLE]


def build_row(conn, store: BizStore, config, lead) -> list[str]:
    """The lead as sheet cells (all text), the lead id last."""
    cfg = config.sheets
    contact = store.get_contact(lead["contact_id"])
    answers = json.loads(lead["answers_json"] or "{}")
    biz = conn.execute("SELECT pack_id FROM businesses WHERE biz_id = ?", (store.biz_id,)).fetchone()
    summary = packs.load_pack(biz["pack_id"]).summary(config.pack, answers)
    used = {"name"} | {k for c in cfg.columns for k in c.answers}
    values = {
        "time": _local(lead["first_message_at"], cfg.timezone),
        "name": str(answers.get("name") or contact["name"] or ""),
        "phone": ("+" + contact["phone"]) if contact["phone"] else "",
        "status": readable(lead["result"]),
        "service": summary.get("service", ""),
        "chat_link": (f"{cfg.panel_url}/admin/?chat={channels.session_id(store.biz_id, contact['channel'], contact['external_id'])}"
                      if cfg.panel_url else ""),
    }
    other = [f"{label}: {value}" for label, value in summary.get("rows", [])
             if label not in {readable(k) for k in used} and label != "Why"]
    if lead["remark"]:
        other.insert(0, f"Remark: {lead['remark']}")
    values["other"] = "\n".join(other)
    row = []
    for c in cfg.columns:
        if c.field:
            row.append(values[c.field])
        else:
            row.append(" · ".join(readable(answers[k]) for k in c.answers if answers.get(k) not in (None, "")))
    return [*row, str(lead["lead_id"])]


def _local(stamp: str, zone: str) -> str:
    try:
        return datetime.fromisoformat(stamp).astimezone(ZoneInfo(zone)).isoformat(sep=" ", timespec="minutes")[:16]
    except (TypeError, ValueError):
        return stamp or ""


def _hash(row: list[str]) -> str:
    return hashlib.sha1(json.dumps(row, ensure_ascii=False).encode()).hexdigest()


# ── queue and send ──────────────────────────────────────────────────
def queue(conn, biz_id: str, lead_id: int) -> None:
    """Note that this lead's row is owed, if it is listed or already in the sheet and has changed. Never raises."""
    try:
        config = businesses.get_config(conn, biz_id)[1]
        if not config.sheets:
            return
        store = BizStore(conn, biz_id)
        lead = store.get_lead(lead_id)
        tracked = store.sheet_row(lead_id)
        if lead["result"] not in config.sheets.statuses and not tracked:
            return
        digest = _hash(build_row(conn, store, config, lead))
        if tracked and tracked["content_hash"] == digest:
            return
        with conn:
            store.queue_sheet_row(lead_id, digest)
    except Exception:  # noqa: BLE001
        conn.rollback()
        log.exception("could not queue a sheet row for %s", biz_id)


def queue_all(conn, biz_id: str) -> int:
    """Every listed lead, for a business that already has leads when its sheet is connected."""
    before = len(_owed(conn, biz_id))
    store = BizStore(conn, biz_id)
    for lead in store.list_leads():
        queue(conn, biz_id, lead["lead_id"])
    return len(_owed(conn, biz_id)) - before


def _owed(conn, biz_id: str) -> list:
    return conn.execute("SELECT lead_id FROM sheet_sync WHERE biz_id = ? AND status = 'pending'", (biz_id,)).fetchall()


def send_pending(conn, sender, biz_id: str) -> int:
    """Write the rows owed for one business. Returns how many reached the sheet. Never raises."""
    try:
        config = businesses.get_config(conn, biz_id)[1]
        cfg = config.sheets
        if not (cfg and sender and sender.available()):
            return 0
        store = BizStore(conn, biz_id)
        at = int(time.time())
        mine = []
        for r in store.due_sheet_rows(at - RETRY_AFTER, BATCH):
            with conn:
                if not store.claim_sheet_row(r["lead_id"], r["attempts"], at):
                    continue
            lead = store.get_lead(r["lead_id"])
            row = build_row(conn, store, config, lead)
            mine.append((r["lead_id"], r["attempts"] + 1, row, _hash(row), lead["result"] == "junk"))
        if not mine:
            return 0
        conn.release()      # do not hold a pooled connection while Google answers
        error = ""
        try:
            sender.setup(cfg, titles(cfg))
            with _writing:      # a removal moves the rows below it, so row numbers must not go stale in between
                where = sender.ids(cfg, len(cfg.columns))
                updates = {where[row[-1]]: row for _, _, row, _, junk in mine if not junk and row[-1] in where}
                appends = [row for _, _, row, _, junk in mine if not junk and row[-1] not in where]
                removals = [where[row[-1]] for _, _, row, _, junk in mine if junk and row[-1] in where]
                sender.write(cfg, updates, appends, removals)
        except SheetsError as exc:
            error = str(exc)
            log.warning("sheet not updated for %s: %s", biz_id, exc)
        with conn:
            for lead_id, attempts, _, digest, _ in mine:
                store.finish_sheet_row(lead_id, digest, "synced" if not error
                                       else ("failed" if attempts >= MAX_ATTEMPTS else "pending"), error)
        return 0 if error else len(mine)
    except Exception:  # noqa: BLE001
        conn.rollback()
        log.exception("could not write sheet rows for %s", biz_id)
        return 0


# ── Google ──────────────────────────────────────────────────────────
def _col(n: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA"""
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _rgb(hex_: str) -> dict:
    h = hex_.lstrip("#")
    return {"red": int(h[0:2], 16) / 255, "green": int(h[2:4], 16) / 255, "blue": int(h[4:6], 16) / 255}


def layout_requests(sheet_id: int, cfg, existing: dict) -> list[dict]:
    """The look of the sheet: header, frozen row, widths, wrapped text, a status dropdown with coloured chips,
    banded rows, a filter, and the hidden lead id column. `existing` holds what to remove first."""
    n = len(cfg.columns) + 1
    status = next(i for i, c in enumerate(cfg.columns) if c.field == "status")
    rng = lambda c0, c1, r0=0, r1=ROWS: {"sheetId": sheet_id, "startRowIndex": r0, "endRowIndex": r1,
                                          "startColumnIndex": c0, "endColumnIndex": c1}
    out = []
    out += [{"deleteConditionalFormatRule": {"sheetId": sheet_id, "index": 0}} for _ in range(existing.get("rules", 0))]
    out += [{"deleteBanding": {"bandedRangeId": b}} for b in existing.get("bands", [])]
    out.append({"updateSheetProperties": {"properties": {"sheetId": sheet_id, "gridProperties": {"frozenRowCount": 1}},
                                          "fields": "gridProperties.frozenRowCount"}})
    out.append({"repeatCell": {"range": rng(0, n, 1, ROWS), "cell": {"userEnteredFormat": {
        "verticalAlignment": "MIDDLE", "wrapStrategy": "WRAP", "textFormat": {"fontSize": 10}}},
        "fields": "userEnteredFormat(verticalAlignment,wrapStrategy,textFormat.fontSize)"}})
    out.append({"repeatCell": {"range": rng(0, n, 0, 1), "cell": {"userEnteredFormat": {
        "backgroundColor": _rgb(HEADER_BG), "horizontalAlignment": "LEFT", "verticalAlignment": "MIDDLE",
        "textFormat": {"bold": True, "fontSize": 11, "foregroundColor": _rgb(HEADER_FG)}}},
        "fields": "userEnteredFormat(backgroundColor,horizontalAlignment,verticalAlignment,textFormat)"}})
    out.append({"updateDimensionProperties": {"range": {"sheetId": sheet_id, "dimension": "ROWS", "startIndex": 0, "endIndex": 1},
                                              "properties": {"pixelSize": 38}, "fields": "pixelSize"}})
    for i, c in enumerate(cfg.columns):
        out.append({"updateDimensionProperties": {"range": {"sheetId": sheet_id, "dimension": "COLUMNS", "startIndex": i, "endIndex": i + 1},
                                                  "properties": {"pixelSize": c.width}, "fields": "pixelSize"}})
        if c.field == "phone":      # keep the + and the digits exactly as sent
            out.append({"repeatCell": {"range": rng(i, i + 1, 1, ROWS), "cell": {"userEnteredFormat": {
                "numberFormat": {"type": "TEXT"}}}, "fields": "userEnteredFormat.numberFormat"}})
    for hidden, (lo, hi) in ((False, (0, n - 1)), (True, (n - 1, n))):      # only the lead id column is hidden
        out.append({"updateDimensionProperties": {"range": {"sheetId": sheet_id, "dimension": "COLUMNS", "startIndex": lo, "endIndex": hi},
                                                  "properties": {"hiddenByUser": hidden}, "fields": "hiddenByUser"}})
    out.append({"setDataValidation": {"range": rng(status, status + 1, 1, ROWS), "rule": {
        "condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": s} for s in STATUS_LABELS]},
        "showCustomUi": True, "strict": False}}})
    for label, (bg, fg) in CHIPS.items():
        out.append({"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [rng(status, status + 1, 1, ROWS)], "booleanRule": {
            "condition": {"type": "TEXT_EQ", "values": [{"userEnteredValue": label}]},
            "format": {"backgroundColor": _rgb(bg), "textFormat": {"foregroundColor": _rgb(fg), "bold": True}}}}}})
    out.append({"addBanding": {"bandedRange": {"range": rng(0, n - 1, 1, ROWS), "rowProperties": {
        "firstBandColor": _rgb("#FFFFFF"), "secondBandColor": _rgb(BAND)}}}})
    out.append({"setBasicFilter": {"filter": {"range": rng(0, n - 1, 0, ROWS)}}})
    return out


def entered(cfg, row: list[str]) -> list[str]:
    """Cells as typed into Google. Everything is forced to plain text (a leading apostrophe), so nothing a lead wrote
    can become a formula or a date; only the chat link column is a formula, chosen by its place, never by its content."""
    links = {i for i, c in enumerate(cfg.columns) if c.field == "chat_link"}
    out = []
    for i, cell in enumerate(row):
        if i in links and cell:
            url = cell.replace('"', "%22")
            out.append(f'=HYPERLINK("{url}","Open chat")')
        else:
            out.append(f"'{cell}" if cell else "")
    return out


class SheetsSender:
    """The Google Sheets REST API, signed in as a service account."""

    def __init__(self):
        self._session = None
        self._ready: dict[str, int] = {}     # spreadsheet/tab -> the tab's id

    def available(self) -> bool:
        return bool(os.getenv("GOOGLE_SHEETS_CREDENTIALS_JSON") or Path(self._key_path()).is_file())

    @staticmethod
    def _key_path() -> str:
        return os.getenv("GOOGLE_SHEETS_CREDENTIALS") or str(Path(__file__).resolve().parent.parent / "google-credentials.json")

    def _http(self):
        if self._session is None:
            from google.auth.transport.requests import AuthorizedSession
            from google.oauth2 import service_account
            raw = os.getenv("GOOGLE_SHEETS_CREDENTIALS_JSON")
            try:
                creds = (service_account.Credentials.from_service_account_info(json.loads(raw), scopes=SCOPES) if raw
                         else service_account.Credentials.from_service_account_file(self._key_path(), scopes=SCOPES))
            except (ValueError, OSError) as exc:
                raise SheetsError("the Google key file could not be read") from exc
            self._session = AuthorizedSession(creds)
        return self._session

    def _call(self, method: str, url: str, **kw) -> dict:
        try:
            r = self._http().request(method, f"https://sheets.googleapis.com/v4/spreadsheets/{url}", timeout=25, **kw)
        except SheetsError:
            raise
        except Exception as exc:  # noqa: BLE001 (network and auth errors)
            raise SheetsError(f"network or sign-in error: {type(exc).__name__}") from exc
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400:
            e = data.get("error") or {}
            raise SheetsError(f"Google error {e.get('code', r.status_code)}: {e.get('message', 'no detail')}")
        return data

    def setup(self, cfg, header: list[str], force: bool = False) -> None:
        """Make sure the tab exists with its header and look. Once per start, unless forced."""
        key = f"{cfg.spreadsheet_id}/{cfg.tab}"
        if key in self._ready and not force:
            return
        meta = self._call("GET", cfg.spreadsheet_id, params={
            "fields": "sheets(properties(sheetId,title),conditionalFormats,bandedRanges(bandedRangeId))"})
        tab = next((s for s in meta.get("sheets", []) if s["properties"]["title"] == cfg.tab), None)
        if tab is None:
            made = self._call("POST", f"{cfg.spreadsheet_id}:batchUpdate",
                              json={"requests": [{"addSheet": {"properties": {"title": cfg.tab}}}]})
            tab = {"properties": made["replies"][0]["addSheet"]["properties"]}
        sheet_id = tab["properties"]["sheetId"]
        first = self._call("GET", f"{cfg.spreadsheet_id}/values/{self._range(cfg, 'A1:' + _col(len(header) - 1) + '1')}")
        if force or first.get("values", [[]])[0] != header:
            self._call("PUT", f"{cfg.spreadsheet_id}/values/{self._range(cfg, 'A1')}",
                       params={"valueInputOption": "RAW"}, json={"values": [header]})
            existing = {"rules": len(tab.get("conditionalFormats", [])),
                        "bands": [b["bandedRangeId"] for b in tab.get("bandedRanges", [])]}
            self._call("POST", f"{cfg.spreadsheet_id}:batchUpdate", json={"requests": layout_requests(sheet_id, cfg, existing)})
        self._ready[key] = sheet_id

    @staticmethod
    def _range(cfg, cells: str) -> str:
        return f"'{cfg.tab}'!{cells}"

    def ids(self, cfg, id_col: int) -> dict[str, int]:
        """Lead id -> sheet row number, for the rows already there."""
        col = _col(id_col)
        data = self._call("GET", f"{cfg.spreadsheet_id}/values/{self._range(cfg, f'{col}2:{col}')}")
        return {str(v[0]): i + 2 for i, v in enumerate(data.get("values", [])) if v}

    def write(self, cfg, updates: dict[int, list[str]], appends: list[list[str]], removals: list[int]) -> None:
        last = _col(len(cfg.columns))
        if updates:
            self._call("POST", f"{cfg.spreadsheet_id}/values:batchUpdate", json={"valueInputOption": "USER_ENTERED", "data": [
                {"range": self._range(cfg, f"A{r}:{last}{r}"), "values": [entered(cfg, row)]} for r, row in updates.items()]})
        if appends:
            self._call("POST", f"{cfg.spreadsheet_id}/values/{self._range(cfg, 'A1')}:append",
                       params={"valueInputOption": "USER_ENTERED", "insertDataOption": "INSERT_ROWS"},
                       json={"values": [entered(cfg, row) for row in appends]})
        if removals:        # after the updates, which use the old row numbers; bottom up for the same reason
            sheet_id = self._ready[f"{cfg.spreadsheet_id}/{cfg.tab}"]
            self._call("POST", f"{cfg.spreadsheet_id}:batchUpdate", json={"requests": [
                {"deleteDimension": {"range": {"sheetId": sheet_id, "dimension": "ROWS", "startIndex": r - 1, "endIndex": r}}}
                for r in sorted(removals, reverse=True)]})
