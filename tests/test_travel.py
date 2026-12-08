"""Travel pack and The Indian Voyage (tiv) config. Fake model only."""
import copy
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import auth, businesses, channels
from core.app import create_app
from core.db import connect, migrate
from core.store import BizStore
from packs.travel import check, compose, decide, understand, validate_config
from tests.fakes import FakeLLM
from tests.conftest import payload, post
from tests.test_admin_api import PW, FakeSender

CONFIG = json.loads((Path(__file__).resolve().parent.parent / "config/businesses/tiv.json").read_text())
PACK = validate_config(CONFIG["pack"])


def pack_with(**phones) -> dict:
    """The pack with test numbers filled in (the real ones are not given yet)."""
    p = copy.deepcopy(PACK)
    for pid, phone in phones.items():
        if pid == "default":
            p["handover"]["human_contact"]["phone"] = phone
        else:
            next(x for x in p["packages"] if x["id"] == pid)["sales_phone"] = phone
    return p


class Chat:
    """Drives Decide turn by turn and requires every fixed reply to pass the check."""

    def __init__(self, pack=PACK, ad_id="", ad_text=""):
        self.pack, self.ad_id = pack, ad_id
        self.ad_text = ad_text
        self.answers, self.result, self.first, self.d = {}, "in_progress", True, None

    def turn(self, text="", **model_output):
        u = understand.menu_choice(self.pack, self.answers, text)
        u = understand.Understood(package=u[0], picked=u[1]) if u else understand.parse(model_output, self.pack)
        assert not u.rejected, u.rejected
        self.d = d = decide.decide(self.pack, self.answers, u, False, not self.first, self.result, self.ad_id, self.ad_text)
        reply = compose.fallback(self.pack, d, self.first, "")
        assert check.check_reply(reply, d, self.pack, text, self.first) == [], reply
        self.answers, self.result, self.first = {**d.answers, "_last_asked": d.ask}, d.result, False
        return reply


# ── config ──────────────────────────────────────────────────────────
@pytest.fixture
def db(tmp_path):
    c = connect(str(tmp_path / "t.db"))
    migrate(c)
    yield c
    c.close()


def test_config_loads_into_a_fresh_database(db):
    businesses.create_business(db, "tiv", "The Indian Voyage", "travel", "PID_TIV", CONFIG)
    _, loaded = businesses.get_config(db, "tiv")
    assert loaded.pack["business"]["name"] == "The Indian Voyage"
    assert [p["id"] for p in loaded.pack["packages"]] == ["pilibhit", "corbett"]


def test_gaps_are_null_not_invented():
    text = json.dumps(CONFIG)
    assert "TODO" not in text and "EAA" not in text
    for p in PACK["packages"]:
        assert set(p["facts"].values()) == {None} and set(p["materials"].values()) == {None}
        assert p["ad_ids"] == []
    assert [p["sales_phone"] for p in PACK["packages"]] == ["+91 92685 65536", None]
    assert PACK["handover"]["human_contact"]["phone"] is None


@pytest.mark.parametrize("mutate", [
    lambda p: p.update(typo_key=1),
    lambda p: p["packages"][0].update(sales_phone="92685 6536"),           # 9 digits: incomplete
    lambda p: p["packages"].append(copy.deepcopy(p["packages"][0])),       # duplicate id
    lambda p: [x.update(ad_ids=["123"]) for x in p["packages"]],           # one ad, two tours
    lambda p: p.update(package_options=["pilibhit", "ranthambore", "unsure"]),
    lambda p: p["packages"][0]["facts"].update(visa="x"),
    lambda p: p["results"].pop("junk"),
    lambda p: p.update(must_have=["budget"]),
    lambda p: p["slots"]["adults"].update(ask="How many? Any kids?"),
])
def test_bad_pack_values_are_refused(mutate):
    p = copy.deepcopy(CONFIG["pack"])
    mutate(p)
    with pytest.raises(Exception):
        validate_config(p)


# ── flow ────────────────────────────────────────────────────────────
def test_first_message_shows_the_tours():
    reply = Chat().turn("hi")
    assert "AI assistant" in reply and "1) Pilibhit Tiger Reserve safari" in reply


def test_menu_number_needs_no_model_call():
    assert understand.understand(FakeLLM(fail=True), PACK, {}, [], "1").package == "pilibhit"


def test_full_chat_reaches_handover():
    chat = Chat()
    chat.turn("hi")
    chat.turn("1")
    assert chat.answers["package"] == "pilibhit" and chat.d.ask == "travel_month"
    chat.turn(slots={"travel_month": "March 2027"})
    assert chat.d.ask == "adults" and chat.result == "interested"
    chat.turn(slots={"adults": 2, "children": 1})                # both from one answer
    assert chat.result == "interested" and chat.d.ask == "departure_city"
    chat.turn(slots={"departure_city": "Delhi"})
    chat.turn(slots={"stay_type": "Luxury"})
    assert chat.d.ask == "name" and chat.answers["material_sent"] == "pending"
    reply = chat.turn(slots={"name": "Asha"})
    assert chat.d.ask == "agrees_to_call" and "Pilibhit Tiger Reserve tour" in reply
    chat.turn(slots={"agrees_to_call": "yes"})
    assert chat.d.ask == "preferred_call_time"
    chat.turn(slots={"preferred_call_time": "after 6 pm"})
    assert chat.d.step == "handover" and chat.d.pause and chat.result == "qualified"


def test_ad_id_picks_the_tour():
    p = copy.deepcopy(PACK)
    p["packages"][1]["ad_ids"] = ["120210000000001"]
    chat = Chat(p, ad_id="120210000000001")
    chat.turn("Hi, I want details")
    assert chat.answers["package"] == "corbett" and chat.answers["package_source"] == "ad"
    assert chat.d.ask == "travel_month"


def test_prefilled_ad_text_picks_the_tour():
    chat = Chat()
    chat.turn("I'm interested in the Pilibhit safari", package="pilibhit")
    assert chat.d.ask == "travel_month"


@pytest.mark.parametrize("model_output", [{}, {"unclear": True}, {"package": "unsure"}])
def test_ad_words_pick_the_tour_without_an_ad_id(model_output):
    chat = Chat(ad_text="Jim Corbett safari\nBook your weekend in the jungle")
    chat.turn("Hi, can I get more info?", **model_output)
    d = chat.d
    assert d.answers["package"] == "corbett" and d.ask == "travel_month"


def test_what_the_lead_says_beats_the_ad():
    chat = Chat(ad_text="Corbett safari")
    chat.turn("Pilibhit please", package="pilibhit")
    assert chat.d.answers["package"] == "pilibhit"


@pytest.mark.parametrize("ad_text", ["Pilibhit or Corbett, you choose", "Tiger safaris in India", ""])
def test_ad_that_names_no_single_tour_asks(ad_text):
    chat = Chat(ad_text=ad_text)
    chat.turn("Hi")
    assert chat.d.ask == "package"


def test_not_sure_keeps_a_chosen_tour():
    chat = Chat()
    chat.turn(package="corbett")
    chat.turn(package="unsure")
    assert chat.answers["package"] == "corbett"


def test_unlisted_destination_asks_where_and_continues():
    chat = Chat()
    chat.turn(package="other")
    assert chat.d.ask == "destination"
    chat.turn(slots={"destination": "Ranthambore"})
    assert chat.d.ask == "travel_month"


def test_unsure_lead_can_still_qualify():
    chat = Chat()
    chat.turn("3")
    chat.turn(slots={"travel_month": "December", "adults": 4})
    assert chat.answers["package"] == "unsure" and chat.result == "interested"


def test_price_question_is_not_answered_and_noted():
    chat = Chat()
    reply = chat.turn(package="pilibhit", topic="price")
    assert decide.NOT_GIVEN in reply and "asked about price" in chat.answers["open_questions"]
    assert chat.d.ask == "travel_month"


def test_asks_human_gets_the_tours_own_number():
    p = pack_with(default="+91 90000 11111", pilibhit="+91 92685 65360")
    chat = Chat(p)
    reply = chat.turn(package="pilibhit", escalate="asks_human")
    assert "+91 92685 65360" in reply and "90000" not in reply and chat.d.pause
    chat = Chat(p)
    assert "+91 90000 11111" in chat.turn(package="corbett", escalate="asks_human")


def test_pilibhit_lead_gets_the_pilibhit_number():
    chat = Chat()
    assert "+91 92685 65536" in chat.turn(package="pilibhit", escalate="asks_human")


def test_no_number_configured_means_none_shared():
    chat = Chat()
    chat.turn(package="corbett", escalate="complaint")
    assert chat.d.pause and not chat.d.share_human


def test_declining_a_call_hands_over_to_chat():
    chat = Chat()
    chat.turn(package="corbett", slots={"travel_month": "May", "adults": 2, "children": 0,
                                        "departure_city": "Mumbai", "stay_type": "comfort", "name": "Ravi"})
    chat.turn(slots={"agrees_to_call": False})
    assert chat.d.step == "consent_declined" and chat.d.pause and chat.result == "interested"


def test_junk_vendor_is_closed_silently():
    chat = Chat()
    u = understand.parse({"junk": "vendor"}, PACK)
    d = decide.decide(PACK, {}, u, False, False, "in_progress")
    assert d.silent and d.result == "junk"
    chat.turn(junk="wrong_number")
    assert chat.d.step == "junk_close" and chat.result == "junk"


def test_off_topic_gets_a_fixed_redirect():
    chat = Chat()
    chat.turn(package="pilibhit")
    reply = chat.turn(off_topic=True)
    assert chat.d.step == "off_topic" and "When are you planning to travel" in reply


# ── check ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("bad,why", [
    ("You will definitely see a tiger! When do you travel?", "promises a sighting"),
    ("Tiger sighting is guaranteed.", "promises an outcome"),
    ("Your booking is confirmed.", "claims a booking"),
    ("The package costs ₹12,500 per person.", "price not in approved information"),
    ("We have a 20% off offer this week.", "discount not in approved information"),
    ("Please share your Aadhaar number.", "asks for private details"),
    ("Please pay the advance to confirm.", "asks for payment"),
    ("See https://example.com/pilibhit", "link not in approved information"),
])
def test_check_blocks(bad, why):
    d = decide.Decision(step="answer")
    assert why in check.check_reply(bad, d, PACK, "", False)


def test_honest_refusal_passes():
    d = decide.Decision(step="answer")
    assert check.check_reply("We can't guarantee a sighting, but our travel expert will share the details.", d, PACK, "", False) == []


# ── end to end through the core, on web chat ────────────────────────
@pytest.fixture
def app(settings, conn, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    businesses.create_business(conn, "tiv", "The Indian Voyage", "travel", "PID_TIV", CONFIG)
    auth.create_user(conn, "tiv_admin", PW, "admin", "tiv")
    a = create_app(settings)
    a.state.sender = FakeSender()
    return a


def test_web_chat_turns_through_the_pipeline(app):
    app.state.llm = FakeLLM(understand=[{"slots": {"travel_month": "Jan 2027", "adults": 3, "children": 0}}])
    c = TestClient(app)
    r = c.post("/chat/tiv/messages", json={"text": "2"})
    token = r.json()["token"]
    c.post("/chat/tiv/messages", json={"text": "Jan, 3 of us, no kids"}, headers={"X-Visitor-Token": token})
    msgs = c.get("/chat/tiv/messages", headers={"X-Visitor-Token": token}).json()["messages"]
    bot = [m["content"] for m in msgs if m["role"] == "bot"]
    assert len(bot) == 2 and "When are you planning to travel" in bot[0] and "Which city" in bot[1]
    s = BizStore(connect(app.state.settings.db_path), "tiv")
    conv = s.get_conversation_by_external("web", channels.visitor_external_id(token))
    lead = s.get_lead_by_contact(conv["contact_id"])
    answers = json.loads(lead["answers_json"])
    assert lead["result"] == "interested" and answers["package"] == "corbett" and answers["adults"] == 3


def test_ad_words_reach_the_pack_from_a_whatsapp_message(settings, db, monkeypatch):
    monkeypatch.setenv("WA_APP_SECRET_TIV", "secret-tiv")
    monkeypatch.setenv("WA_TOKEN_TIV", "tok")
    app = create_app(settings)
    app.state.sender, app.state.llm = FakeSender(), FakeLLM([{}], compose=["x"])
    conn = connect(settings.db_path)
    businesses.create_business(conn, "tiv", "The Indian Voyage", "travel", "PID_TIV", CONFIG)
    ref = {"source_type": "ad", "source_id": "999", "headline": "Corbett safari", "body": "Weekend trips"}
    assert post(TestClient(app), payload("PID_TIV", "9190000", "wamid.1", referral=ref), "secret-tiv").status_code == 200
    answers = json.loads(conn.execute("SELECT answers_json FROM leads WHERE biz_id = 'tiv'").fetchone()[0])
    assert answers["package"] == "corbett"
