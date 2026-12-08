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
