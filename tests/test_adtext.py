"""The ad's words pick the service, and the first reply thanks the lead for it. No model calls."""
import json
from pathlib import Path

import pytest

from packs.edtech import decide, understand, validate_config
from packs.travel import decide as travel_decide, understand as travel_understand, validate_config as travel_config

CONFIGS = Path(__file__).resolve().parent.parent / "config/businesses"
EDTECH = validate_config(json.loads((CONFIGS / "mindbiz.json").read_text())["pack"])
TRAVEL = travel_config(json.loads((CONFIGS / "tiv.json").read_text())["pack"])


def first(ad_text="", has_bot_reply=False, **model_output):
    u = understand.parse(model_output, EDTECH)
    return decide.decide(EDTECH, {}, u, False, has_bot_reply, "in_progress", ad_text)


@pytest.mark.parametrize("ad_text,service", [
    ("Nursing jobs in Germany\nGerman classes included", "nurse"),
    ("जर्मनी में नर्स की नौकरी", "nurse"),
    ("Work in Germany\nFor physiotherapists", "physiotherapist"),
    ("Learn German\nBatches every month", "language_course"),
])
def test_ad_words_pick_the_service_and_are_thanked(ad_text, service):
    d = first(ad_text)
    assert d.answers["programme"] == service and d.step == "ask" and d.ask != "service"
    assert d.lines[0].startswith("Thank you for your interest in ")


def test_what_the_lead_says_beats_the_ad():
    assert first("Nursing jobs", programme="physiotherapist").answers["programme"] == "physiotherapist"


@pytest.mark.parametrize("ad_text", ["", "Your future in Europe", "Nurses and physiotherapists wanted"])
def test_ad_that_names_no_single_service_asks_the_list(ad_text):
    d = first(ad_text)
    assert d.step == "ask_programme" and not d.lines


def test_thanked_in_the_first_reply_only():
    assert not any("your interest" in x for x in first(has_bot_reply=True, programme="physiotherapist").lines)


def test_travel_first_reply_thanks_for_the_tour_named_in_hindi():
    u = travel_understand.parse({}, TRAVEL)
    d = travel_decide.decide(TRAVEL, {}, u, False, False, "in_progress", "", "पीलीभीत टाइगर सफारी")
    assert d.lines[0] == "Thank you for your interest in the Pilibhit Tiger Reserve tour."


def test_a_service_from_the_ad_alone_is_in_progress_until_the_lead_replies():
    d = first("Nursing jobs in Germany")
    assert d.answers["programme"] == "nurse" and d.result == "in_progress"
    again = decide.decide(EDTECH, d.answers, understand.parse({"slots": {"qualification": "GNM"}}, EDTECH), True, True, d.result, "")
    assert again.result == "interested" and "_programme_from_ad" not in again.answers
    silent = decide.decide(EDTECH, d.answers, understand.parse({"unclear": True}, EDTECH), True, True, d.result, "")
    assert silent.result == "in_progress"


def test_a_tour_from_the_ad_alone_is_in_progress_until_the_lead_replies():
    from tests.test_travel import Chat
    chat = Chat(TRAVEL, ad_text="Pilibhit Tiger Reserve safari")
    chat.turn("Hello! Can I get more info on this?")
    assert chat.answers["package"] == "pilibhit" and chat.result == "in_progress"
    chat.turn("March", travel_month="March 2027")
    assert chat.result == "interested"


FOOD_AD = "120253528876040306"


def decide_food(answers, said=None, ad_id="", ad_text="", has_bot_reply=False):
    u = understand.parse(said or {}, EDTECH)
    return decide.decide(EDTECH, answers, u, True, has_bot_reply, "in_progress", ad_text, ad_id)


def test_the_food_production_ad_id_picks_the_service_whatever_the_ad_words():
    d = decide_food({}, ad_id=FOOD_AD, ad_text="Build Your Career in Germany")
    assert d.answers["programme"] == "food_production" and d.result == "in_progress"
    assert d.ask == "german_level" and d.lines[0].startswith("Thank you for your interest in Food production")


def test_food_production_words_pick_it_without_an_ad_id():
    assert decide_food({}, ad_text="Germany food production jobs").answers["programme"] == "food_production"


def test_food_production_needs_b2_and_a_call_to_be_qualified():
    known = {"programme": "food_production", "_programme_from_ad": True}
    d = decide_food(known, {"slots": {"german_level": "B2"}}, has_bot_reply=True)
    assert d.result == "interested" and d.ask == "experience_years"
    full = {**d.answers, "experience_years": 3, "food_work": "line", "name": "A", "city": "Jaipur",
            "start_timeline": "now", "agrees_to_call": True}
    assert decide_food(full, has_bot_reply=True).result == "qualified"
    low = decide_food({**full, "german_level": "A1"}, has_bot_reply=True)
    assert low.result == "interested" and low.step != "handover"


def test_no_german_gets_reassurance_the_goal_question_and_the_team_number_once():
    known = {"programme": "food_production", "_programme_from_ad": True}
    d = decide_food(known, {"slots": {"german_level": "none"}}, has_bot_reply=True)
    assert d.step == "ask" and d.ask == "goal" and d.share_human and "Don't worry" in d.lines[-1]
    assert d.question == "Do you want to study or work in Germany?" and d.result == "interested"
    again = decide_food(d.answers, {"slots": {"goal": "work"}}, has_bot_reply=True)
    assert again.answers["goal"] == "work" and again.step == "not_met" and "work" in again.answers["team_follow_up"]
    ignored = decide_food(d.answers, {}, has_bot_reply=True)             # they ignored the question: asked only once
    assert ignored.ask != "goal"
