"""The Google Sheet of leads. A fake Google only; nothing is sent anywhere."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import auth, businesses, sheets
from core.app import create_app
from core.db import connect
from core.store import BizStore
from tests.conftest import payload, post
from tests.fakes import FakeLLM
from tests.test_admin_api import PW, FakeSender, login

CONFIG = json.loads((Path(__file__).resolve().parent.parent / "config/businesses/mindbiz.json").read_text())


class FakeGoogle:
    def __init__(self, fail=False):
        self.fail, self.rows, self.setups = fail, [], 0     # rows: what the sheet holds under its header

    def available(self):
        return True

    def setup(self, cfg, header, force=False):
        self.setups += 1
        self.header = header

    def ids(self, cfg, id_col):
        if self.fail:
            raise sheets.SheetsError("Google error 403: no access")
        return {r[-1]: i + 2 for i, r in enumerate(self.rows)}

    def write(self, cfg, updates, appends, removals):
        for n, row in updates.items():
            self.rows[n - 2] = row
        for n in sorted(removals, reverse=True):
            del self.rows[n - 2]
        self.rows += appends


@pytest.fixture
def mb(settings, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    monkeypatch.setenv("WA_APP_SECRET_MINDBIZ", "secret-mb")
    monkeypatch.setenv("WA_TOKEN_MINDBIZ", "tok")
    app = create_app(settings)
    conn = connect(settings.db_path)
    businesses.create_business(conn, "mindbiz", "Mindbiz", "edtech", "PID_MB", CONFIG)
    auth.create_user(conn, "mb_admin", PW, "admin", "mindbiz")
    app.state.sender, app.state.sheets = FakeSender(), FakeGoogle()
    app.state.llm = FakeLLM([{}] * 6)
    app.state.conn = conn
    return app


def lead_of(app, wa_id="wamid.1", phone="9190000", name="Asha"):
    post(TestClient(app), payload("PID_MB", phone, wa_id, name=name), "secret-mb")
    store = BizStore(app.state.conn, "mindbiz")
    return store, store.list_leads()[-1]


def set_lead(app, store, lead, result, answers, remark=""):
    store.update_lead(lead["lead_id"], store.get_lead(lead["lead_id"])["version"], result=result,
                      answers_json=json.dumps(answers), remark=remark)
    app.state.conn.commit()


def push(app, lead_id):
    sheets.queue(app.state.conn, "mindbiz", lead_id)
    return sheets.send_pending(app.state.conn, app.state.sheets, "mindbiz")


ANSWERS = {"programme": "food_production", "name": "Asha Rao", "city": "Jaipur", "german_level": "B2",
           "experience_years": 3, "agrees_to_call": True}


def test_config_checks_its_columns_and_statuses():
    bad = json.loads(json.dumps(CONFIG["sheets"]))
    for change in ({"statuses": ["interested", "hot"]}, {"columns": [{"title": "X", "field": "time"}]},
                   {"columns": [{"title": "S", "field": "status"}, {"title": "T", "field": "time", "answers": ["a"]}]},
                   {"timezone": "Mars/Base"}):
        with pytest.raises(Exception):
            businesses.SheetsConfig(**{**bad, **change})


def test_an_interested_lead_becomes_one_row_in_the_agreed_columns(mb):
    store, lead = lead_of(mb)
    set_lead(mb, store, lead, "interested", ANSWERS, remark="Call after 5 pm")
    assert push(mb, lead["lead_id"]) == 1
    g = mb.state.sheets
    assert g.header == ["Time", "Name", "Phone", "City", "Education", "Language & level", "Interested for",
                        "Other details / remarks", "Status", "Chat", "Lead ID"]
    time_, name, phone, city, edu, lang, service, other, status, chat, lead_id = g.rows[0]
    assert (name, phone, city, lang, service, status) == ("Asha Rao", "+9190000", "Jaipur", "B2", "Food production jobs in Germany", "Interested")
    assert other.startswith("Remark: Call after 5 pm") and "Experience years: 3" in other and "Jaipur" not in other
    assert lead_id == str(lead["lead_id"]) and len(time_) == 16


def test_a_lead_that_is_only_in_progress_or_junk_is_not_listed(mb):
    store, lead = lead_of(mb)
    for status in ("in_progress", "junk"):
        set_lead(mb, store, lead, status, ANSWERS)
        assert push(mb, lead["lead_id"]) == 0
    assert mb.state.sheets.rows == []


def test_a_change_updates_the_same_row_and_no_change_writes_nothing(mb):
    store, lead = lead_of(mb)
    set_lead(mb, store, lead, "interested", ANSWERS)
    push(mb, lead["lead_id"])
    assert push(mb, lead["lead_id"]) == 0                                      # nothing changed
    set_lead(mb, store, lead, "qualified", {**ANSWERS, "experience_years": 5})
    assert push(mb, lead["lead_id"]) == 1
    assert len(mb.state.sheets.rows) == 1 and mb.state.sheets.rows[0][8] == "Qualified"


def test_a_listed_lead_that_turns_junk_is_taken_out_and_comes_back_if_revived(mb):
    a_store, a = lead_of(mb, "wamid.1", "9190001", "A")
    set_lead(mb, a_store, a, "interested", ANSWERS)
    push(mb, a["lead_id"])
    b_store, b = lead_of(mb, "wamid.2", "9190002", "B")
    set_lead(mb, b_store, b, "interested", ANSWERS)
    push(mb, b["lead_id"])
    set_lead(mb, a_store, a, "junk", ANSWERS)
    push(mb, a["lead_id"])
    assert [r[-1] for r in mb.state.sheets.rows] == [str(b["lead_id"])]
    assert push(mb, a["lead_id"]) == 0
    set_lead(mb, a_store, a, "interested", ANSWERS)
    push(mb, a["lead_id"])
    assert sorted(r[-1] for r in mb.state.sheets.rows) == sorted([str(a["lead_id"]), str(b["lead_id"])])


def test_a_lead_junked_before_its_row_was_sent_is_never_written(mb):
    store, lead = lead_of(mb)
    set_lead(mb, store, lead, "interested", ANSWERS)
    sheets.queue(mb.state.conn, "mindbiz", lead["lead_id"])
    set_lead(mb, store, lead, "junk", ANSWERS)
    push(mb, lead["lead_id"])
    assert mb.state.sheets.rows == [] and store.sheet_row(lead["lead_id"])["status"] == "synced"


def test_the_row_is_found_by_lead_id_even_if_the_sheet_was_sorted(mb):
    a_store, a = lead_of(mb, "wamid.1", "9190001", "A")
    set_lead(mb, a_store, a, "interested", ANSWERS)
    push(mb, a["lead_id"])
    b_store, b = lead_of(mb, "wamid.2", "9190002", "B")
    set_lead(mb, b_store, b, "interested", {**ANSWERS, "name": "Ben"})
    push(mb, b["lead_id"])
    mb.state.sheets.rows.reverse()                                             # someone sorted the sheet
    set_lead(mb, a_store, a, "qualified", ANSWERS)
    push(mb, a["lead_id"])
    by_id = {r[-1]: r for r in mb.state.sheets.rows}
    assert by_id[str(a["lead_id"])][8] == "Qualified" and by_id[str(b["lead_id"])][8] == "Interested"


def test_a_google_failure_is_retried_and_never_stops_anything(mb, monkeypatch):
    store, lead = lead_of(mb)
    set_lead(mb, store, lead, "qualified", ANSWERS)
    mb.state.sheets = FakeGoogle(fail=True)
    assert push(mb, lead["lead_id"]) == 0
    row = store.sheet_row(lead["lead_id"])
    assert row["status"] == "pending" and "403" in row["error"]
    monkeypatch.setattr(sheets, "RETRY_AFTER", -1)
    mb.state.sheets = FakeGoogle()
    assert sheets.send_pending(mb.state.conn, mb.state.sheets, "mindbiz") == 1
    assert store.sheet_row(lead["lead_id"])["status"] == "synced"


def test_giving_up_after_five_tries(mb, monkeypatch):
    store, lead = lead_of(mb)
    set_lead(mb, store, lead, "qualified", ANSWERS)
    mb.state.sheets = FakeGoogle(fail=True)
    monkeypatch.setattr(sheets, "RETRY_AFTER", -1)
    sheets.queue(mb.state.conn, "mindbiz", lead["lead_id"])
    for _ in range(sheets.MAX_ATTEMPTS + 2):
        sheets.send_pending(mb.state.conn, mb.state.sheets, "mindbiz")
    assert store.sheet_row(lead["lead_id"])["status"] == "failed" and store.sheet_row(lead["lead_id"])["attempts"] == 5


def test_existing_leads_are_added_in_one_go(mb):
    stores = []
    for i in range(3):
        store, lead = lead_of(mb, f"wamid.{i}", f"91900{i}", f"L{i}")
        set_lead(mb, store, lead, ("interested", "qualified", "in_progress")[i], ANSWERS)
    assert sheets.queue_all(mb.state.conn, "mindbiz") == 2
    assert sheets.send_pending(mb.state.conn, mb.state.sheets, "mindbiz") == 2
    assert len(mb.state.sheets.rows) == 2


def test_status_remark_and_agent_turns_reach_the_sheet(mb):
    c, r = login(mb, "mb_admin")
    assert r.status_code == 200
    store, lead = lead_of(mb)
    sid = f"mindbiz:wa_9190000"
    assert c.post("/admin/lead-status", json={"session_id": sid, "status": "interested"}).status_code == 200
    assert [r[8] for r in mb.state.sheets.rows] == ["Interested"]
    assert c.post("/admin/lead-remark", json={"session_id": sid, "remark": "Strong profile"}).status_code == 200
    assert "Remark: Strong profile" in mb.state.sheets.rows[0][7] and len(mb.state.sheets.rows) == 1


def test_no_key_or_no_sheet_config_means_nothing_happens(mb):
    store, lead = lead_of(mb)
    set_lead(mb, store, lead, "qualified", ANSWERS)
    sheets.queue(mb.state.conn, "mindbiz", lead["lead_id"])
    class NoKey(FakeGoogle):
        def available(self):
            return False
    assert sheets.send_pending(mb.state.conn, NoKey(), "mindbiz") == 0
    assert store.sheet_row(lead["lead_id"])["status"] == "pending"


def test_layout_has_a_status_dropdown_chips_a_hidden_id_and_frozen_header():
    cfg = businesses.SheetsConfig(**CONFIG["sheets"])
    reqs = sheets.layout_requests(7, cfg, {"rules": 2, "bands": [11]})
    kinds = [next(iter(r)) for r in reqs]
    assert kinds[:3] == ["deleteConditionalFormatRule", "deleteConditionalFormatRule", "deleteBanding"]
    dv = next(r["setDataValidation"] for r in reqs if "setDataValidation" in r)
    assert dv["rule"]["showCustomUi"] and dv["range"]["startColumnIndex"] == 8
    assert [r["addConditionalFormatRule"]["rule"]["booleanRule"]["condition"]["values"][0]["userEnteredValue"]
            for r in reqs if "addConditionalFormatRule" in r] == ["Interested", "Qualified", "Confirmed", "In progress", "Junk"]
    shown = [r["updateDimensionProperties"]["range"]["startIndex"] for r in reqs
             if r.get("updateDimensionProperties", {}).get("properties", {}).get("hiddenByUser") is True]
    assert shown == [10]                                                       # the lead id column, last of all
    assert any("addBanding" in r for r in reqs) and any("setBasicFilter" in r for r in reqs)


def with_link(mb):
    config = json.loads(json.dumps(CONFIG))
    config["sheets"]["panel_url"] = "https://vyapo.example.com/"
    businesses.set_config(mb.state.conn, "mindbiz", config)


def test_a_chat_link_column_needs_the_panel_address():
    bad = {k: v for k, v in CONFIG["sheets"].items() if k != "panel_url"}
    with pytest.raises(Exception):
        businesses.SheetsConfig(**bad)
    with pytest.raises(Exception):
        businesses.SheetsConfig(**{**bad, "panel_url": "http://insecure.example.com"})
    assert businesses.SheetsConfig(**{**bad, "panel_url": "https://vyapo.example.com/"}).panel_url == "https://vyapo.example.com"


def test_the_chat_link_opens_that_leads_chat_in_the_panel(mb):
    with_link(mb)
    store, lead = lead_of(mb)
    set_lead(mb, store, lead, "interested", ANSWERS)
    push(mb, lead["lead_id"])
    row = mb.state.sheets.rows[0]
    assert row[9] == "https://vyapo.example.com/admin/?chat=mindbiz:wa_9190000" and row[10] == str(lead["lead_id"])
    assert row[8] == "Interested"                              # status stays in its place, before the link


def test_what_a_lead_wrote_can_never_become_a_formula_in_the_sheet(mb):
    with_link(mb)
    cfg = businesses.get_config(mb.state.conn, "mindbiz")[1].sheets
    cells = sheets.entered(cfg, ["=IMPORTXML(1)", "+91 99", "-5", "@x", "2026-12-09 08:26", "", "", "", "", "https://v.example/admin/?chat=a:b", "7"])
    assert cells[:5] == ["'=IMPORTXML(1)", "'+91 99", "'-5", "'@x", "'2026-12-09 08:26"] and cells[5] == ""
    assert cells[9] == '=HYPERLINK("https://v.example/admin/?chat=a:b","Open chat")' and cells[10] == "'7"
    # content never decides what is a formula: the same text in another column stays text
    assert sheets.entered(cfg, ["x"] * 9 + ['=HYPERLINK("evil")', "7"])[9].startswith('=HYPERLINK("=HYPERLINK')
