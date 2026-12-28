"""The service flow: choose a service, check education, suggest another or pass to the team. No real model."""
import json
from pathlib import Path
from packs.edtech import validate_config
import pytest

from core.llm import LLMError
from core.pipeline import TurnContext
from packs.edtech import check, compose, decide, slots, understand, validate_config
from packs.edtech.agent import run_turn
from tests.fakes import FakeLLM
from tests.test_pipeline import CONFIG

PACK = validate_config(CONFIG["pack"])           # the shape the pipeline is given
PHONE = PACK["handover"]["human_contact"]["phone"]


class Chat:
    """Drives Decide turn by turn and requires every fixed reply to pass the check."""

    def __init__(self):
        self.answers, self.result, self.first, self.d = {}, "in_progress", True, None

    def turn(self, **model_output):
        u = understand.parse(model_output, PACK)
        assert not u.rejected, u.rejected
        self.d = d = decide.decide(PACK, self.answers, u, False, not self.first, self.result)
        reply = compose.fallback(PACK, d, self.first, "")
        assert check.check_reply(reply, d, PACK, "", self.first) == [], reply
        self.answers, self.result, self.first = {**d.answers, "_last_asked": d.ask}, d.result, False
        return reply


def example(key):
    slot = PACK["slots"][key]
    return {"bool": True, "number": 2, "text": "something"}.get(slot["kind"]) if slot["kind"] != "enum" else slot["values"][0]


def test_first_message_offers_the_services():
    reply = Chat().turn()
    assert PACK["service_question"] in reply and "1) Nursing jobs" in reply


@pytest.mark.parametrize("programme", [p["id"] for p in PACK["programmes"] if p["id"] != "nurse_training"])
def test_every_service_reaches_handover(programme):
    p, chat = slots.definition(PACK, programme), Chat()
    chat.turn(programme=programme)
    asked = []
    for _ in range(15):
        key = chat.d.ask
        if key is None:
            break
        asked.append(key)
        if key == p["education"]:
            value = {"nursing_qualification": "BSc", "physio_degree": "BPT"}.get(key) or p["accepts"][0]
        else:
            value = {"german_level": "B2", "degree_status": "passed", "start_timeline": "within_6_months"}.get(key) or example(key)
        chat.turn(slots={key: value})
    assert chat.result == "qualified" and chat.d.step == "handover" and chat.answers["material_sent"]
    if p["accepts"]:
        assert asked[0] == p["education"]                      # education comes first
    assert asked[-1] in ("agrees_to_call", "preferred_call_time") and "consent" not in asked
    assert len(asked) <= 1 + 3 + 5


def test_nurse_variant_follows_the_german_level():
    chat = Chat()
    chat.turn(programme="nurse", slots={"nursing_qualification": "GNM", "german_level": "A2"})
    assert chat.answers["programme"] == "nurse_training" and chat.result == "interested"


def test_wrong_education_suggests_another_and_yes_starts_it():
    chat = Chat()
    chat.turn(programme="physiotherapist")
    chat.turn(slots={"physio_degree": "other"})
    assert chat.d.ask == "education"
    reply = chat.turn(slots={"education": "dental"})
    assert chat.d.step == "suggest" and "Dentist jobs in Germany" in reply
    chat.turn(slots={"accept_suggestion": True})
    assert chat.answers["programme"] == "dentist" and chat.d.ask == "german_level" and chat.result == "interested"


def test_two_suggestions_and_the_lead_picks_one():
    chat = Chat()
    reply = chat.turn(programme="physiotherapist", slots={"physio_degree": "none", "education": "class_12"})
    assert "Which would you like to know about" in reply
    chat.turn(programme="bachelors")
    assert chat.answers["programme"] == "bachelors" and chat.d.ask == "subject"


def test_below_class_12_is_told_to_plan_and_offered_german():
    chat = Chat()
    reply = chat.turn(programme="vocational_dual", slots={"education": "below_12"})
    assert "after Class 12" in reply and "German or French language courses" in reply


def test_nothing_fits_goes_to_the_team_and_the_bot_keeps_answering():
    chat = Chat()
    reply = chat.turn(programme="dentist", slots={"education": "other"})
    assert chat.d.step == "not_met" and "team will contact you" in reply and PHONE in reply and not chat.d.pause
    reply = chat.turn(topic="journey_time")
    assert chat.d.step == "answer" and PACK["knowledge"]["journey_time"] in reply and PHONE not in reply


def test_declined_suggestion_goes_to_the_team():
    chat = Chat()
    chat.turn(programme="dentist", slots={"education": "nursing"})
    chat.turn(slots={"accept_suggestion": False})
    assert chat.d.step == "not_met" and chat.result == "interested"


def test_naming_a_different_service_instead_of_the_suggestion():
    chat = Chat()
    chat.turn(programme="dentist", slots={"education": "nursing"})
    chat.turn(programme="language_course")
    assert chat.answers["programme"] == "language_course" and chat.d.ask == "course_language"


def test_study_asks_which_kind_and_ausbildung_is_explained():
    chat = Chat()
    chat.turn(programme="study")
    assert chat.d.ask == "study"
    reply = chat.turn(programme="vocational_dual", topic="ausbildung")
    assert "monthly stipend" in reply and chat.d.ask == "education" and "Class 12 or a diploma" in reply


def test_declining_the_call_ends_the_questions():
    chat = Chat()
    chat.turn(programme="language_course", slots={"course_language": "German"})
    chat.turn(slots={"agrees_to_call": False})
    assert chat.d.step == "consent_declined" and chat.d.ask is None


def test_a_rule_naming_an_undefined_question_is_refused():
    bad = {**CONFIG["pack"], "closing_questions": ["no_such_question"]}
    with pytest.raises(Exception):
        validate_config(bad)


def test_first_message_lists_each_service_on_its_own_line():
    lines = Chat().turn().splitlines()
    assert lines[0].endswith("AI assistant.") and lines[1] == "" and "1) Nursing jobs in Germany" in lines
    assert [line[:2] for line in lines if line[:1].isdigit()] == ["1)", "2)", "3)", "4)", "5)"]


@pytest.mark.parametrize("text, programme", [("1", "nurse"), ("2", "physiotherapist"), (" 3) ", "study"),
                                              ("4.", "language_course"), ("5", "unsure")])
def test_a_number_from_the_list_is_understood_without_the_model(text, programme):
    llm = FakeLLM(fail=True)                                   # any call would fail
    u = understand.understand(llm, PACK, {}, [], text)
    assert u.programme == programme and not u.failed and llm.calls == []


@pytest.mark.parametrize("answers, text", [({"programme": "physiotherapist", "_last_asked": "experience_years"}, "2"),
                                           ({}, "9"), ({}, "2 years")])
def test_other_numbers_still_go_to_the_model(answers, text):
    llm = FakeLLM([{}])
    understand.understand(llm, PACK, answers, [], text)
    assert llm.calls == ["json"]


def test_not_sure_asks_education_then_suggests():
    chat = Chat()
    chat.turn(programme="unsure")
    assert chat.d.ask == "education" and not chat.d.pause
    reply = chat.turn(slots={"education": "class_12"})
    assert chat.d.step == "suggest" and "Ausbildung" in reply
    chat.turn(programme="bachelors")
    assert chat.answers["programme"] == "bachelors" and chat.d.ask == "subject"


def test_not_sure_and_a_yes_takes_the_only_suggestion():
    chat = Chat()
    chat.turn(programme="unsure", slots={"education": "physio"})
    chat.turn(slots={"accept_suggestion": True})
    assert chat.answers["programme"] == "physiotherapist" and chat.d.ask == "german_level"


def test_not_sure_with_nothing_fitting_goes_to_the_team():
    chat = Chat()
    reply = chat.turn(programme="unsure", slots={"education": "other"})
    assert chat.d.step == "not_met" and PHONE in reply and not chat.d.pause


def test_not_sure_then_naming_an_unlisted_service_goes_to_a_person():
    chat = Chat()
    chat.turn(programme="unsure", slots={"education": "class_12"})
    chat.turn(programme="other")
    assert chat.d.step == "out_of_slice" and chat.d.pause


def test_the_writer_is_told_what_a_number_from_the_list_means():
    prompts = []

    class Writer:
        def text(self, system, user):
            prompts.append(user)
            return "I am Mindbiz's AI assistant. Is your degree BPT or MPT?"

    ctx = TurnContext(biz_id="mindbiz", business_name="Mindbiz", channel="web", pack_config=PACK, answers={},
                      result="in_progress", contact_name="", history=[], new_text="2", first_reply=True, llm=Writer())
    out = run_turn(ctx)
    assert "their choice from our service list: Physiotherapy jobs in Germany" in prompts[0]
    assert out.answers["programme"] == "physiotherapist"


@pytest.mark.parametrize("greeting, introduces", [(CONFIG["web"]["welcome_message"], False), ("", True)])
def test_the_ai_introduction_is_not_repeated_after_the_web_welcome(greeting, introduces):
    class Broken:                                    # the fixed reply is then used
        def text(self, system, user):
            raise LLMError("down")

    ctx = TurnContext(biz_id="mindbiz", business_name="Mindbiz", channel="web", pack_config=PACK, answers={},
                      result="in_progress", contact_name="", history=[], new_text="2", first_reply=True,
                      llm=Broken(), greeting=greeting)
    reply = run_turn(ctx).reply
    assert ("AI assistant" in reply) is introduces and "BPT or MPT" in reply


def test_requirements_met_and_a_call_agreed_makes_a_lead_qualified():
    from packs.edtech import decide as D, understand as U
    cfg = json.loads((Path(__file__).resolve().parent.parent / "config/businesses/mindbiz.json").read_text())["pack"]
    cfg = validate_config(cfg)
    known = {"programme": "physiotherapist", "education": "physio", "physio_degree": "BPT", "degree_status": "passed"}
    status = lambda extra, **said: D.decide(cfg, {**known, **extra}, U.parse(said, cfg), True, True, "interested").result
    assert status({}) == "interested"
    assert status({"agrees_to_call": True}) == "qualified"
    assert status({}, escalate="asks_human") == "qualified"
    assert status({"agrees_to_call": False}) == "interested"


ITALY_HEADLINE = "Master's in Italy at public universities"


def italy(*turns, ad_text=ITALY_HEADLINE):
    """Drives an ad lead through the Italy campaign. Every fixed reply must pass the check."""
    answers, result, first, d = {}, "in_progress", True, None
    for output in turns:
        u = understand.parse(output, PACK)
        assert not u.rejected, u.rejected
        d = decide.decide(PACK, answers, u, False, not first, result, ad_text)
        reply = compose.fallback(PACK, d, first, "")
        assert check.check_reply(reply, d, PACK, "", first) == [], reply
        answers, result, first = {**d.answers, "_last_asked": d.ask}, d.result, False
    return d


@pytest.mark.parametrize("opening", [{}, {"programme": "masters"}])
def test_italy_ad_picks_the_italy_masters_and_asks_the_degree(opening):
    d = italy(opening)
    assert d.answers["programme"] == "masters_italy" and d.ask == "education"
    assert d.lines[0] == "Thank you for your interest in Master's in Italy."


def test_italy_lead_who_meets_the_minimum_is_handed_over_whatever_the_start_time():
    d = italy({}, {"slots": {"education": "bachelor"}, "programme": "masters"}, {"slots": {"italy_marks": "7_or_above"}},
              {"slots": {"ielts": "not_taken"}}, {"slots": {"subject": "data science"}},
              {"slots": {"name": "Asha"}}, {"slots": {"city": "Jaipur"}}, {"slots": {"start_timeline": "later"}},
              {"slots": {"agrees_to_call": True}})
    assert d.answers["programme"] == "masters_italy"
    assert d.step == "handover" and d.pause and d.result == "qualified"
    assert d.answers["handover_reason"] == "qualified and agreed to a call"


@pytest.mark.parametrize("slots", [{"education": "class_12"}, {"education": "bachelor", "italy_marks": "below_7"},
                                   {"education": "bachelor", "italy_marks": "7_or_above", "ielts": "below_6.5"}])
def test_italy_lead_below_the_minimum_goes_to_the_team_and_is_not_junk(slots):
    d = italy({}, {"slots": slots})
    assert d.step == "not_met" and d.share_human and d.result == "interested"
    assert "team_follow_up" in d.answers and "_suggested" not in d.answers
    later = italy({}, {"slots": slots}, {})
    assert not later.lines or not any("minimum" in line for line in later.lines)      # said once only


def test_italy_scholarship_question_uses_the_ad_wording_and_fees_are_not_german_course_fees():
    assert any("up to 100% of tuition" in line for line in italy({}, {"topic": "benefits"}).lines)
    assert not any("German course" in line for line in italy({}, {"topic": "fees"}).lines)
