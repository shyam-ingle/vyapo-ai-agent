"""The summary a sales person copies: readable, with no bookkeeping fields."""
import json
from pathlib import Path

import packs.edtech
import packs.travel

CONFIGS = Path(__file__).resolve().parent.parent / "config/businesses"


def pack_config(biz_id):
    return json.loads((CONFIGS / f"{biz_id}.json").read_text())["pack"]


def test_edtech_summary_names_the_service_and_hides_bookkeeping():
    s = packs.edtech.summary(pack_config("mindbiz"), {
        "programme": "masters", "education": "class_12", "field": "computer science", "consent": True,
        "handover_ack": True, "material_sent": True, "_last_asked": "city",
        "result_reason": "meets the must-haves for masters", "handover_reason": "qualified, agreed to a call"})
    assert s == {"service": "Master's in Europe", "rows": [
        ["Education", "Class 12"], ["Field", "computer science"], ["Consent", "Yes"],
        ["Why", "qualified, agreed to a call"]]}


def test_travel_summary_names_the_tour():
    cfg = pack_config("tiv")
    tour = cfg["packages"][0]
    s = packs.travel.summary(cfg, {"package": tour["id"], "package_source": "ad"})
    assert s == {"service": tour["label"], "rows": []}


def test_summary_of_a_new_lead_is_empty():
    assert packs.edtech.summary({}, {}) == {"service": "", "rows": []}
