"""Decide: all rules are code. The model never chooses the result, the next question or a handover."""
from dataclasses import dataclass, field

from core import adtext
from packs.travel.schema import OTHER, UNSURE
from packs.travel.understand import Understood

SILENT_JUNK = ("spam", "abuse", "vendor", "test")   # closed without a reply
MAX_REDIRECTS = 2      # off-topic messages in a row that are redirected before the junk rules apply
NOT_GIVEN = "Our travel expert will share these details with you."


@dataclass
class Decision:
    step: str                        # what this reply is for (see compose.STEP_GUIDE)
    ask: str | None = None           # key of the one question to ask
    question: str | None = None      # its words
    lines: list = field(default_factory=list)     # statements the reply may make (approved wording)
    notes: list = field(default_factory=list)     # guidance for the writer only
    phone: str | None = None         # the number a person can be reached on for this lead
    share_human: bool = False
    pause: bool = False
    result: str = "in_progress"
    answers: dict = field(default_factory=dict)
    why: str = ""
    allowed_urls: list = field(default_factory=list)
    silent: bool = False


def package(cfg: dict, package_id: str | None) -> dict | None:
    return next((p for p in cfg["packages"] if p["id"] == package_id), None)


def package_for_ad(cfg: dict, ad_id: str, ad_text: str = "") -> str | None:
    """The tour an ad promotes: by its ID, else by the tour named in its words. Two tours named means neither."""
    by_id = next((p["id"] for p in cfg["packages"] if ad_id and ad_id in p["ad_ids"]), None)
    if by_id:
        return by_id
    return adtext.match(ad_text, {p["id"]: p.get("ad_keywords", []) for p in cfg["packages"]})


def human_phone(cfg: dict, package_id: str | None) -> str | None:
    """The tour's own sales number, else the business's."""
    p = package(cfg, package_id) or {}
    return p.get("sales_phone") or cfg["handover"]["human_contact"].get("phone")


def label(cfg: dict, package_id: str | None) -> str:
    p = package(cfg, package_id)
    return p["label"] if p else "your trip"


def question(cfg: dict, key: str | None, a: dict) -> str | None:
    if not key:
        return None
    if key == "package":
        return cfg["package_question"]
    slot = cfg["slots"].get(key)
    return slot["ask"].replace("{tour}", label(cfg, a.get("package"))) if slot else None


def _add_note(a: dict, note: str) -> None:
    """Something the travel expert has to follow up, recorded once."""
    have = a.get("open_questions", "")
    if note not in have:
        a["open_questions"] = f"{have}; {note}" if have else note


def _acknowledge(d: Decision, label: str) -> None:
    """The first reply thanks them for what they came about."""
    d.lines = [f"Thank you for your interest in {label}.", *d.lines]
    d.notes = [*d.notes, "Open with that thank-you (after saying you are the AI assistant), in the lead's language."]


def _topic_lines(cfg: dict, topic: str | None, package_id: str | None) -> tuple[list, list, bool]:
    """Approved statements for a question. The flag says it could not be answered."""
    if topic is None:
        return [], [], False
    unconfirmed = set(cfg.get("unconfirmed", []))
    b = cfg["business"]
    if topic == "about":
        points = [p for i, p in enumerate(b["trust_points"]) if f"business.trust_points[{i}]" not in unconfirmed]
        return [b["about"], *points], ["Add no detail beyond these statements."], False
    if topic == "contact":
        given = [f"{k.capitalize()}: {b[k]}" for k in ("website", "email", "office") if b.get(k)]
        if given:
            return given, ["Give the detail the lead asked for, exactly as written. Never tell the lead to send "
                           "payments or documents anywhere; say our travel expert will guide them."], False
        return [], [], True
    fact = (package(cfg, package_id) or {}).get("facts", {}).get(topic) or cfg.get("general_facts", {}).get(topic)
    if fact:
        return [fact], ["Add no detail beyond these statements."], False
    notes = []
    if topic == "price":
        notes.append("Do not state or estimate any price.")
    if topic == "sighting":
        notes.append("Never promise that they will see a tiger or any animal.")
    return [NOT_GIVEN], notes, True


def _materials(cfg: dict, package_id: str | None) -> tuple[list, list, str]:
    given = {k: v for k, v in (package(cfg, package_id) or {}).get("materials", {}).items() if v}
    if given:
        return [f"{k.replace('_', ' ').capitalize()}: {v}" for k, v in given.items()], list(given.values()), \
               "sent: " + ", ".join(given)
    return [cfg["materials_if_missing"]], [], "pending"


def decide(cfg: dict, answers: dict, u: Understood, contact_has_name: bool, has_bot_reply: bool,
           result: str, ad_id: str = "", ad_text: str = "") -> Decision:
    d = _decide(cfg, answers, u, contact_has_name, has_bot_reply, result, ad_id, ad_text)
    if d.result != "junk":
        d.result = _status(cfg, d.answers, u)
    d.question = question(cfg, d.ask, d.answers)
    if not has_bot_reply and d.step in ("ask", "handover") and package(cfg, d.answers.get("package")):
        _acknowledge(d, label(cfg, d.answers["package"]))
    if d.share_human and not d.phone:      # no number to give yet: the team still sees the chat
        d.share_human = False
    return d


def _decide(cfg: dict, answers: dict, u: Understood, contact_has_name: bool, has_bot_reply: bool,
            result: str, ad_id: str, ad_text: str) -> Decision:
    a = {**answers, **u.slots}
    d = Decision(step="ask", answers=a, result=result, phone=human_phone(cfg, a.get("package")))

    if u.failed:
        d.step, d.share_human, d.why, d.answers = "human_number", True, "model unavailable", answers
        return d
    if u.opt_out:
        a["opted_out"] = True
        d.step, d.why = "opt_out", "asked to stop"
        return d

    # Scope: a message that is only off topic gets a fixed redirect. Nothing it said is saved.
    has_content = u.slots or u.package or u.escalate or u.topic not in (None, "other")
    if u.off_topic and not has_content and u.junk in (None, "unrelated"):
        count = answers.get("_off_topic", 0) + 1
        if count <= MAX_REDIRECTS or u.junk is None:
            pending = answers.get("_last_asked")
            d.step, d.why = "off_topic", "off topic or an attempt to steer the agent"
            d.ask = pending if question(cfg, pending, answers) else None
            d.answers = {**answers, "_off_topic": count}
            return d
    else:
        a.pop("_off_topic", None)

    # junk is judged again on every message, so one odd message cannot close a real lead for good
    if u.junk:
        d.result, a["result_reason"] = "junk", u.junk
        d.step = "silent" if u.junk in SILENT_JUNK else "junk_close"
        d.silent, d.why = d.step == "silent", f"junk: {u.junk}"
        return d
    if result == "junk":
        d.result = "in_progress"
        a.pop("result_reason", None)

    # The tour: what they say now, else what they said before, else the ad they came from.
    # "Not sure" never undoes a tour already chosen, and says less than the ad they came from.
    from_ad = None if a.get("package") else package_for_ad(cfg, ad_id, ad_text)
    if u.package and u.package != UNSURE:
        a["package"] = u.package
    elif from_ad:
        a["package"], a["package_source"] = from_ad, "ad"
    elif u.package and not a.get("package"):
        a["package"] = u.package
    if a.get("package_source") == "ad" and not from_ad and (u.package or (has_bot_reply and not u.unclear)):
        a.pop("package_source")              # the lead named a tour or answered us: their own interest now
    d.phone = human_phone(cfg, a.get("package"))

    d.lines, d.notes, cannot = _topic_lines(cfg, u.topic, a.get("package"))
    if cannot:
        _add_note(a, f"asked about {u.topic}")
        d.share_human = True

    if u.escalate:
        a["handover_reason"] = u.escalate.replace("_", " ")
        d.step, d.pause, d.share_human, d.why = "handover", True, True, f"escalate: {u.escalate}"
        d.result = _result(cfg, a)
        return d

    if not a.get("package"):
        if u.unclear and has_bot_reply:
            d.step, d.share_human, d.why = "human_number", True, "unclear twice"
        elif u.topic and not cannot:
            d.step, d.ask, d.why = "ask", "package", "answered, tour unknown"
        else:
            d.step, d.ask, d.why = "ask_package", "package", "tour unknown"
        return d
    if u.unclear and has_bot_reply and not u.topic and not u.slots and not u.package:
        d.step, d.share_human, d.why = "human_number", True, "unclear"
        return d
    if a["package"] == OTHER and not a.get("destination"):
        d.step, d.ask, d.why = "ask", "destination", "a tour we do not list"
        return d

    d.result = _result(cfg, a)
    missing = [k for k in cfg["must_have"] if a.get(k) is None]
    a["result_reason"] = "has " + ", ".join(cfg["must_have"]) if not missing else "waiting for: " + ", ".join(missing)

    nxt = _next(cfg["questions"], a, False)
    if nxt:
        d.step, d.ask, d.why = "ask", nxt, f"next question: {nxt}"
        return d

    if d.result == "qualified" and not a.get("material_sent"):
        m_lines, m_urls, a["material_sent"] = _materials(cfg, a["package"])
        d.lines += [x for x in m_lines if x not in d.lines]
        d.allowed_urls += m_urls

    if a.get("agrees_to_call") is False:
        a["handover_reason"] = "qualified, prefers to chat instead of a call"
        d.step, d.pause, d.why = "consent_declined", True, a["handover_reason"]
        return d
    nxt = _next(cfg["closing_questions"], a, contact_has_name or bool(a.get("name")))
    if nxt:
        d.step, d.ask, d.why = "ask", nxt, f"next question: {nxt}"
        return d
    a["handover_reason"] = "qualified and agreed to a call"
    d.step, d.pause, d.why = "handover", True, a["handover_reason"]
    return d


def _status(cfg: dict, a: dict, u: Understood) -> str:
    """Interested: named a tour, or gave the trip details. Qualified: has the must-haves and wants a call."""
    if a.get("opted_out"):
        return "in_progress"
    if a.get("package_source") == "ad":
        return "in_progress"                 # a tour taken from the ad alone is not yet the lead's own interest
    has_trip = _result(cfg, a) == "qualified"          # the flow's own test: tour or open to ideas, plus must-haves
    if has_trip and (a.get("agrees_to_call") is True or u.escalate == "asks_human"):
        return "qualified"
    return "interested" if has_trip or a.get("package") not in (None, UNSURE) else "in_progress"


def _next(keys: list[str], a: dict, has_name: bool) -> str | None:
    for key in keys:
        if key == "name" and has_name:
            continue
        if key == "preferred_call_time" and a.get("agrees_to_call") is not True:
            continue
        if a.get(key) is None:
            return key
    return None


def _result(cfg: dict, a: dict) -> str:
    return "qualified" if a.get("package") and all(a.get(k) is not None for k in cfg["must_have"]) else "in_progress"
