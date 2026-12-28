import copy
import json
from pathlib import Path

import pytest

from core import businesses
from core.db import connect, migrate

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "config" / "businesses" / "mindbiz.json"


@pytest.fixture
def cfg():
    return json.loads(CONFIG_FILE.read_text())


@pytest.fixture
def db(tmp_path):
    c = connect(str(tmp_path / "m.db"))
    migrate(c)
    yield c
    c.close()


def test_config_loads_into_a_fresh_database(db, cfg):
    businesses.create_business(db, "mindbiz", "Mindbiz", "edtech", "PID_M", cfg)
    version, loaded = businesses.get_config(db, "mindbiz")
    assert version == 1 and loaded.languages == ["English", "Hindi", "Hinglish"]
    assert loaded.pack["business"]["website"] == "https://mindbiz.net"


def test_no_secrets_and_no_todo_text(cfg):
    text = CONFIG_FILE.read_text()
    assert "TODO" not in text            # placeholders are null, listed under open_items
    assert cfg["whatsapp"]["app_secret_env"].startswith("WA_") and cfg["whatsapp"]["access_token_env"].startswith("WA_")
    assert "EAA" not in text             # Meta access tokens start with EAA


def test_gaps_are_null_not_invented(cfg):
    p = cfg["pack"]
    assert p["agent"]["name"] is None
    k = p["knowledge"]
    assert k["french_course"] is None and k["next_batch_dates"] is None and k["other_programme_fees"] is None
    items = p["materials"]["items"]
    assert items["nurse"] == {"brochure": None, "webinar_link": None, "webinar_date": None}
    # the one link the client gave is kept; every other material is still missing
    given = [(g, n, v) for g, d in items.items() for n, v in d.items() if v]
    assert given == [("language_course", "fee_sheet", "https://www.fhelios.com/services/german-a1")]


def test_unconfirmed_paths_point_at_real_values(cfg):
    p = cfg["pack"]
    assert p["business"]["trust_points"][1] == "500+ professionals trained and placed"
    assert p["knowledge"]["nurse_salary_gross_per_month"]
    assert len(p["unconfirmed"]) == 2 and p["open_items"]


def test_facts_match_the_client_document(cfg):
    g = cfg["pack"]["knowledge"]["german_course"]
    f = g["fees_inr"]
    assert f["full_A1_to_B2"] == f["A1"] + f["A2"] + f["B1"] + f["B2_part_1"] + f["B2_part_2"] == 90000
    assert g["extra_charges_inr"]["B1_exam_preparation"] == 10000 and g["extra_charges_inr"]["B2_exam_preparation"] == 15000
    p = cfg["pack"]
    assert [x["id"] for x in p["programmes"]] == ["nurse_b2", "nurse_training", "physiotherapist", "dentist", "civil_engineer",
                                                  "bachelors", "masters", "masters_italy", "vocational_dual", "job_search_visa", "language_course", "food_production"]
    assert [x["id"] for x in p["programmes"] if x.get("priority") == "high"] == ["nurse_b2", "nurse_training"]
    assert p["follow_up"]["when_no_reply"] == ["10 minutes"]  # free messaging window only
    assert set(p["results"]) == {"in_progress", "interested", "qualified", "confirmed", "junk"} and "categories" not in p
    assert p["agent"]["channels"] == ["WhatsApp", "Web chat"]
    assert p["business"]["phones"] == ["+91 99820 16222", "+91 91191 76344", "+49 170 9821198"]


def test_human_contact_number(cfg):
    h = cfg["pack"]["handover"]["human_contact"]
    assert h["phone"] == "+91 99820 16222" and h["phone"] in cfg["pack"]["business"]["phones"]
    assert len(h["share_when"]) == 2 and h["mention_office_hours"] is False


def test_human_contact_must_be_a_business_phone(db, cfg):
    cfg["pack"]["handover"]["human_contact"]["phone"] = "+91 90000 00000"
    with pytest.raises(Exception):
        businesses.create_business(db, "mindbiz", "Mindbiz", "edtech", "PID_M", cfg)


def test_guardrails_present(cfg):
    never = " ".join(cfg["pack"]["guardrails"]["never"]).lower()
    for word in ("guarantee", "invent", "aadhaar", "competitors"):
        assert word in never
    assert any("under 18" in x for x in cfg["pack"]["guardrails"]["always"])
    assert "AI assistant" in cfg["web"]["welcome_message"]  # the agent says it is an AI in the first message


@pytest.mark.parametrize("mutate", [
    lambda c: c["pack"].update(typo_key=1),
    lambda c: c["pack"]["programmes"].append(copy.deepcopy(c["pack"]["programmes"][0])),   # duplicate id
    lambda c: c["pack"]["results"].pop("junk"),
    lambda c: c["pack"]["results"].update(hot={"rule": "x", "action": "y"}),
    lambda c: c["pack"].pop("opt_out"),
    lambda c: c["pack"]["knowledge"]["german_course"]["fees_inr"].update(A1="free"),
    lambda c: c["pack"]["materials"]["items"].update(unknown_group={"x": None}),
    lambda c: c["pack"]["programmes"][0].update(must_have=[]),
])
def test_bad_pack_values_are_refused(db, cfg, mutate):
    mutate(cfg)
    with pytest.raises(Exception):
        businesses.create_business(db, "mindbiz", "Mindbiz", "edtech", "PID_M", cfg)


def test_set_config_checks_pack_values_too(db, cfg):
    businesses.create_business(db, "mindbiz", "Mindbiz", "edtech", "PID_M", cfg)
    bad = copy.deepcopy(cfg)
    bad["pack"]["agent"].pop("role")
    with pytest.raises(Exception):
        businesses.set_config(db, "mindbiz", bad)
    assert businesses.get_config(db, "mindbiz")[0] == 1
    cfg["pack"]["agent"]["name"] = "Mia"
    assert businesses.set_config(db, "mindbiz", cfg) == 2


def test_core_has_no_industry_knowledge():
    for path in (ROOT / "core").glob("*.py"):
        text = path.read_text().lower()
        assert "edtech" not in text and "programme" not in text and "nurse" not in text, path.name
