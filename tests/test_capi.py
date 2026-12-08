"""Meta Conversions API events. Fake Meta and fake model only."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import auth, businesses, capi, statuses
from core.app import create_app
from core.db import connect
from tests.conftest import payload, post
from tests.fakes import FakeLLM
from tests.test_admin_api import PW, FakeSender, login

CONFIG = json.loads((Path(__file__).resolve().parent.parent / "config/businesses/mindbiz.json").read_text())
AD = {"source_type": "ad", "source_id": "1", "ctwa_clid": "CLICK123", "headline": "Physiotherapy jobs"}


class FakeMeta:
    def __init__(self, fail=False):
        self.fail, self.sent = fail, []

    def send(self, dataset_id, token, body):
        if self.fail:
            raise capi.CapiError("Meta error 100/-: no permission")
        self.sent.append((dataset_id, token, body))


@pytest.fixture
def mb(settings, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    monkeypatch.setenv("WA_APP_SECRET_MINDBIZ", "secret-mb")
    monkeypatch.setenv("WA_TOKEN_MINDBIZ", "tok")
    app = create_app(settings)
    conn = connect(settings.db_path)
    businesses.create_business(conn, "mindbiz", "Mindbiz", "edtech", "PID_MB", CONFIG)
    auth.create_user(conn, "mb_admin", PW, "admin", "mindbiz")
    app.state.sender, app.state.capi = FakeSender(), FakeMeta()
    app.state.llm = FakeLLM([{"programme": "physiotherapist"}] * 4)
    app.state.conn = conn
    return app


def say(app, wa_id, referral=None):
    assert post(TestClient(app), payload("PID_MB", "9190000", wa_id, referral=referral), "secret-mb").status_code == 200


def rows(app):
    return [dict(r) for r in app.state.conn.execute("SELECT * FROM capi_events").fetchall()]


def test_ad_lead_that_qualifies_is_reported_once_with_no_personal_details(mb):
    say(mb, "wamid.1", AD)
    say(mb, "wamid.2")
    assert len(mb.state.capi.sent) == 1
    dataset, token, body = mb.state.capi.sent[0]
    event = body["data"][0]
    assert (dataset, token, event["event_name"]) == ("1152303087398954", "tok", "LeadSubmitted")
    assert event["user_data"] == {"whatsapp_business_account_id": "2324767821407204", "ctwa_clid": "CLICK123"}
    assert "9190000" not in json.dumps(body) and "test_event_code" not in body
    assert [r["status"] for r in rows(mb)] == ["sent"]


def test_lead_that_did_not_come_from_an_ad_is_not_reported(mb):
    say(mb, "wamid.1")
    assert mb.state.capi.sent == [] and rows(mb) == []


def test_refusal_by_meta_is_recorded_retried_and_given_up(mb, monkeypatch):
    mb.state.capi = FakeMeta(fail=True)
    say(mb, "wamid.1", AD)
    assert len(mb.state.sender.sent) == 1                      # the lead was still answered
    assert rows(mb)[0]["status"] == "pending" and "no permission" in rows(mb)[0]["error"]
    monkeypatch.setattr(capi, "RETRY_AFTER", -1)
    for _ in range(capi.MAX_ATTEMPTS):
        capi.send_pending(mb.state.conn, mb.state.capi, "mindbiz")
    assert rows(mb)[0]["status"] == "failed" and rows(mb)[0]["attempts"] == capi.MAX_ATTEMPTS


def test_salesperson_marking_qualified_reports_it_and_junk_does_not(mb):
    mb.state.llm = None                                        # the agent is off: only the panel changes the status
    say(mb, "wamid.1", AD)
    c, _ = login(mb, "mb_admin")
    for status in ("junk", "qualified"):
        r = c.post("/admin/lead-status", json={"session_id": "mindbiz:wa_9190000", "status": status})
        assert r.status_code == 200, r.text
        assert len(mb.state.capi.sent) == (2 if status == "qualified" else 0)      # interested, then qualified


def test_unknown_meta_event_name_is_refused():
    with pytest.raises(ValueError):
        businesses.MetaConfig(capi_events={"junk": "JunkLead"})


def test_each_stage_is_reported_once_and_a_purchase_carries_the_amount(mb):
    mb.state.llm = None
    say(mb, "wamid.1", AD)
    c, _ = login(mb, "mb_admin")
    change = lambda **kw: c.post("/admin/lead-status", json={"session_id": "mindbiz:wa_9190000", **kw})
    assert change(status="confirmed").status_code == 400           # no amount
    assert change(status="interested").status_code == 200
    assert change(status="confirmed", value=45000).status_code == 200
    assert change(status="qualified").status_code == 200           # moving back sends nothing again
    events = [b["data"][0] for _, _, b in mb.state.capi.sent]
    assert sorted(e["event_name"] for e in events) == ["LeadSubmitted", "Purchase", "QualifiedLead"]
    money = {e["event_name"]: e.get("custom_data") for e in events}
    assert money == {"LeadSubmitted": None, "QualifiedLead": None, "Purchase": {"currency": "INR", "value": 45000.0}}


@pytest.mark.parametrize("current,proposed,kept", [
    ("in_progress", "interested", "interested"), ("interested", "in_progress", "interested"),
    ("interested", "junk", "junk"), ("qualified", "interested", "qualified"), ("qualified", "junk", "qualified"),
    ("confirmed", "qualified", "confirmed"), ("junk", "in_progress", "in_progress"),
])
def test_the_agent_never_moves_a_lead_back(current, proposed, kept):
    assert statuses.after_agent_turn(current, proposed) == kept


def test_panel_shows_what_meta_was_told_and_why_it_refused(mb):
    mb.state.capi = FakeMeta(fail=True)
    say(mb, "wamid.1", AD)
    c, _ = login(mb, "mb_admin")
    meta = c.get("/admin/chat/mindbiz:wa_9190000").json()["meta"]
    assert meta["from_ad"] and [(e["name"], e["status"]) for e in meta["events"]] == [("LeadSubmitted", "pending")]
    assert "no permission" in meta["events"][0]["error"] and meta["events"][0]["at"].startswith("20")
