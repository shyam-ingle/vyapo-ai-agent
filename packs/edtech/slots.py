"""What the agent asks about nursing and physiotherapy, and when a lead meets the must-haves.

This slice covers nurse_b2, nurse_training and physiotherapist. Other programmes go to a person until
their slice is built. Programme ids match the ones in the business's `pack.programmes`.
"""
from dataclasses import dataclass

NURSE_B2, NURSE_TRAINING, PHYSIO = "nurse_b2", "nurse_training", "physiotherapist"
NURSE_UNSURE = "nurse"          # a nurse who has not said whether they hold a B2 certificate
SLICE = (NURSE_B2, NURSE_TRAINING, PHYSIO)
NURSE_PROGRAMMES = (NURSE_B2, NURSE_TRAINING, NURSE_UNSURE)
MATERIAL_GROUP = {NURSE_B2: "nurse", NURSE_TRAINING: "nurse", PHYSIO: "physiotherapist"}


@dataclass(frozen=True)
class Slot:
    key: str
    kind: str                    # bool | enum | text | number
    values: tuple = ()


SLOTS = {s.key: s for s in (
    Slot("consent", "bool"), Slot("name", "text"), Slot("city", "text"),
    Slot("german_b2_certificate", "bool"),
    Slot("nursing_qualification", "enum", ("GNM", "BSc", "PostBSc", "other", "none")),
    Slot("nursing_status", "enum", ("passed", "final_year", "not_yet")),
    Slot("nursing_registration", "bool"), Slot("exam_body", "text"),
    Slot("experience_years", "number"), Slot("passport", "bool"),
    Slot("german_level", "enum", ("none", "A1", "A2", "B1", "B2", "C1")),
    Slot("willing_to_learn_to_b2", "bool"), Slot("hours_per_week", "number"),
    Slot("physio_degree", "enum", ("BPT", "MPT", "other", "none")),
    Slot("degree_status", "enum", ("passed", "final_year", "not_yet")),
    Slot("willing_to_learn_german", "bool"),
    Slot("start_timeline", "enum", ("within_6_months", "later", "unsure")),
    Slot("agrees_to_call", "bool"), Slot("preferred_call_time", "text"),
)}

# Asked in this order, one at a time, skipping what is already known.
PROGRAMME_SLOTS = {
    NURSE_B2: ("nursing_qualification", "nursing_registration", "exam_body", "experience_years", "passport"),
    NURSE_TRAINING: ("nursing_qualification", "nursing_status", "german_level", "hours_per_week", "willing_to_learn_to_b2"),
    PHYSIO: ("physio_degree", "degree_status", "german_level", "willing_to_learn_german", "experience_years", "passport"),
}
TAIL = ("city", "start_timeline", "agrees_to_call", "preferred_call_time")

QUESTIONS = {
    "german_b2_certificate": "Do you already have a German B2 certificate?",
    "consent": "Is it okay if our counsellor contacts you about this?",
    "name": "May I know your full name?",
    "city": "Which city are you in right now?",
    "nursing_qualification": "What is your nursing qualification: GNM, B.Sc Nursing or Post-B.Sc?",
    "nursing_status": "Have you passed it, or are you in the final year?",
    "nursing_registration": "Do you have your nursing registration?",
    "exam_body": "Which body issued your B2 certificate (for example Goethe or TELC)?",
    "experience_years": "How many years of work experience do you have?",
    "passport": "Do you have a valid passport?",
    "german_level": "What is your current German level, if any?",
    "willing_to_learn_to_b2": "Are you willing to learn German up to B2?",
    "hours_per_week": "How many hours a week can you give to study?",
    "physio_degree": "Is your degree BPT or MPT?",
    "degree_status": "Have you passed it, or are you in the final year?",
    "willing_to_learn_german": "Are you willing to learn German?",
    "start_timeline": "When would you like to start: within 6 months, or later?",
    "agrees_to_call": "Would you like a call from our counsellor to go through the next steps?",
    "preferred_call_time": "What is the best time for a call?",
}


def normalise(key: str, raw):
    """A value the model gave, turned into what we store. None means it is not usable."""
    slot = SLOTS.get(key)
    if slot is None or raw is None or raw == "":
        return None
    if slot.kind == "bool":
        if isinstance(raw, bool):
            return raw
        return {"yes": True, "true": True, "no": False, "false": False}.get(str(raw).strip().lower())
    if slot.kind == "enum":
        squash = lambda v: str(v).strip().lower().replace(" ", "").replace(".", "").replace("-", "").replace("_", "")
        return {squash(v): v for v in slot.values}.get(squash(raw))
    if slot.kind == "number":
        try:
            n = float(str(raw).strip().split()[0])
        except (ValueError, IndexError):
            return None
        if not 0 <= n <= 80:
            return None
        return int(n) if n == int(n) else n
    text = " ".join(str(raw).split())[:80]
    return text or None


def resolve_programme(claimed: str | None, answers: dict) -> str | None:
    """The programme id after the lead's latest words. A nurse's B2 certificate decides between the two nurse ones."""
    current = answers.get("programme")
    if claimed in (None, "unknown"):
        claimed = current
    if claimed in NURSE_PROGRAMMES:
        b2 = answers.get("german_b2_certificate")
        return NURSE_B2 if b2 is True else NURSE_TRAINING if b2 is False else NURSE_UNSURE
    return claimed


def _in(value, allowed) -> bool | None:
    return None if value is None else value in allowed


def musthaves(programme: str, a: dict) -> tuple[str, list[str]]:
    """met, not_met or unknown, and the reasons a must-have is missing or failed."""
    checks: list[tuple[str, bool | None]] = []
    if programme == NURSE_B2:
        checks = [("nursing qualification", _in(a.get("nursing_qualification"), ("GNM", "BSc", "PostBSc"))),
                  ("B2 certificate", a.get("german_b2_certificate"))]
    elif programme == NURSE_TRAINING:
        q, st = a.get("nursing_qualification"), a.get("nursing_status")
        checks = [("nursing qualification", _in(q, ("GNM", "BSc", "PostBSc"))),
                  ("passed or final year", _in(st, ("passed", "final_year"))),
                  ("willing to learn up to B2", a.get("willing_to_learn_to_b2"))]
    elif programme == PHYSIO:
        checks = [("physiotherapy degree", _in(a.get("physio_degree"), ("BPT", "MPT"))),
                  ("passed or final year", _in(a.get("degree_status"), ("passed", "final_year"))),
                  ("willing to learn German", a.get("willing_to_learn_german"))]
    failed = [n for n, ok in checks if ok is False]
    if failed:
        return "not_met", failed
    unknown = [n for n, ok in checks if ok is None]
    return ("unknown", unknown) if unknown else ("met", [])


def next_slot(programme: str, a: dict, contact_has_name: bool) -> str | None:
    """The next question to ask, or None when everything is known."""
    if programme == NURSE_UNSURE:
        return "german_b2_certificate" if a.get("german_b2_certificate") is None else None
    order = ["consent"]
    if not contact_has_name:
        order.append("name")
    order += list(PROGRAMME_SLOTS.get(programme, ())) + list(TAIL)
    for key in order:
        if key == "exam_body" and a.get("german_b2_certificate") is not True:
            continue
        if key == "preferred_call_time" and a.get("agrees_to_call") is not True:
            continue
        if a.get(key) is None:
            return key
    return None
