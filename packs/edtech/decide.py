"""Decide: all rules are code. The model never chooses the result, the next question or a handover."""
from dataclasses import dataclass, field

from packs.edtech import slots as S
from packs.edtech.understand import Understood

SILENT_JUNK = ("spam", "abuse", "vendor", "test")   # closed without a reply
MAX_REDIRECTS = 2      # off-topic messages in a row that are redirected before the junk rules apply


@dataclass
class Decision:
    step: str                        # what this reply is for (see texts.STEP_FALLBACK)
    ask: str | None = None           # slot key of the one question to ask
    lines: list = field(default_factory=list)     # statements the reply may make (approved wording)
    notes: list = field(default_factory=list)     # guidance for the writer only
    share_human: bool = False
    pause: bool = False
    result: str = "in_progress"
    answers: dict = field(default_factory=dict)
    why: str = ""
    allowed_urls: list = field(default_factory=list)
    silent: bool = False


def _topic_lines(topic: str | None, cfg: dict) -> tuple[list, list, bool]:
    """Approved statements for a question. The flag says the question could not be answered."""
    k, unconfirmed = cfg["knowledge"], set(cfg.get("unconfirmed", []))
    gc = k["german_course"]
    if topic == "fees":
        f = gc["fees_inr"]
        lines = ["German course fees (INR): " + ", ".join(f"{n.replace('_', ' ')} {v}" for n, v in f.items())]
        ex = gc.get("extra_charges_inr", {})
        if ex:
            lines.append("Extra: " + ", ".join(f"{n.replace('_', ' ')} {v}" for n, v in ex.items()))
        return lines, ["These are German course fees. Fees for the programme itself are not in the approved information; say a counsellor will confirm them."], False
    if topic == "german_course":
        return [f"German course: {gc['schedule']}."], [], False
    if topic == "journey_time":
        return [k["journey_time"]], [], False
    if topic == "opportunity_card":
        return [k["opportunity_card"]], [], False
    if topic == "blocked_account":
        return [k["student_blocked_account"]], [], False
    if topic == "salary":
        if "knowledge.nurse_salary_gross_per_month" in unconfirmed or not k.get("nurse_salary_gross_per_month"):
            return ["Salary details will be confirmed by our counsellor. Any figure is gross and not guaranteed."], \
                   ["Do not state any salary figure."], False
        return [f"Salary: {k['nurse_salary_gross_per_month']}. Figures are gross and not guaranteed."], [], False
    if topic == "about":
        b = cfg["business"]
        points = [p for i, p in enumerate(b["trust_points"]) if f"business.trust_points[{i}]" not in unconfirmed]
        return [b["about"], *points], [], False
    if topic == "contact":
        b = cfg["business"]
        return [f"Office address: {b['office']}.", f"Email: {b['email']}"], \
               ["Give the address or email the lead asked for, exactly as written.",
                "These are general contact details. Never tell the lead to send documents or payments to them; "
                "if they ask where to send documents, say a counsellor will tell them."], False
    if topic == "eligibility":
        return ["Our counsellor will confirm eligibility and recognition for your case."], \
               ["Do not say whether they are eligible."], False
    if topic == "other":
        return [], [], True
    return [], [], False


def _material(programme: str, cfg: dict) -> tuple[list, list, str]:
    items = cfg["materials"]["items"].get(S.MATERIAL_GROUP.get(programme, ""), {})
    given = {k: v for k, v in items.items() if v and not k.endswith("_date")}
    if given:
        return [f"{k.replace('_', ' ').capitalize()}: {v}" for k, v in given.items()], list(given.values()), \
               "sent: " + ", ".join(given)
    return [], [], "pending: " + cfg["materials"]["if_missing"]


def decide(cfg: dict, answers: dict, u: Understood, contact_has_name: bool,
           has_bot_reply: bool, result: str) -> Decision:
    human = cfg["handover"].get("human_contact")
    a = dict(answers)
    a.update(u.slots)
    d = Decision(step="ask", answers=a, result=result)

    if u.failed:
        d.step, d.share_human, d.why = "human_number", bool(human), "model unavailable"
        d.answers = answers
        return d
    if u.opt_out:
        a["opted_out"] = True
        d.step, d.why = "opt_out", "asked to stop"
        return d

    # Scope: a message that is only off topic gets a fixed redirect. Nothing it said is saved and nothing changes.
    has_content = u.slots or u.programme or u.escalate or u.under_18 or u.topic not in (None, "other")
    if u.off_topic and not has_content and u.junk in (None, "unrelated"):
        count = answers.get("_off_topic", 0) + 1
        if count <= MAX_REDIRECTS or u.junk is None:
            pending = answers.get("_last_asked")
            blocked = answers.get("minor") or answers.get("consent") is False
            d.step, d.why = "off_topic", "off topic or an attempt to steer the agent"
            d.ask = pending if pending in S.QUESTIONS and not blocked else None
            d.answers = {**answers, "_off_topic": count}
            return d
    else:
        a.pop("_off_topic", None)

    # junk is judged again on every message, so one odd message cannot close a real lead for good
    if u.junk:
        d.result, a["result_reason"] = "junk", u.junk
        d.step = "junk_close" if u.junk in ("wrong_number", "unrelated") else "silent"
        d.silent = d.step == "silent"
        d.why = f"junk: {u.junk}"
        return d
    if result == "junk":
        d.result = "in_progress"
        a.pop("result_reason", None)

    topic_lines, topic_notes, cannot_answer = _topic_lines(u.topic, cfg)
    d.lines, d.notes = topic_lines, topic_notes
    if cannot_answer:
        a["open_questions"] = (a.get("open_questions", "") + "; " if a.get("open_questions") else "") + "question the agent could not answer"
        d.share_human = bool(human)

    if u.escalate:
        a["handover_reason"] = u.escalate.replace("_", " ")
        d.step, d.pause, d.share_human, d.why = "handover", True, bool(human), f"escalate: {u.escalate}"
        d.result = _result_for(a, result)
        return d

    if u.under_18 or a.get("minor"):
        if a.get("minor") and not u.under_18 and has_bot_reply:
            a["handover_reason"] = "under 18, needs a parent or guardian"
            d.step, d.pause, d.share_human, d.why = "handover", True, bool(human), "minor, second message"
        else:
            a["minor"], d.step, d.why = True, "minor_guardian", "under 18"
        return d

    programme = S.resolve_programme(u.programme, a)
    if u.programme == "other" or (programme and programme not in (*S.SLICE, S.NURSE_UNSURE)):
        a["programme"] = programme if programme and programme != "other" else "other"
        a["handover_reason"] = "programme the agent does not handle yet"
        d.step, d.pause, d.share_human, d.why = "out_of_slice", True, bool(human), "other programme"
        return d
    if programme:
        a["programme"] = programme

    if programme is None:
        if u.unclear and has_bot_reply:
            d.step, d.share_human, d.why = "human_number", bool(human), "unclear twice"
        else:
            d.step, d.ask, d.why = "ask_programme", None, "programme unknown"
        return d
    if u.unclear and not u.topic:
        d.step, d.share_human, d.why = "human_number", bool(human), "unclear"
        return d

    if a.get("consent") is False:
        d.step, d.why = "consent_declined", "no consent to be contacted"
        d.result = _result_for(a, result)
        return d

    verdict, reasons = S.musthaves(programme, a) if programme != S.NURSE_UNSURE else ("unknown", [])
    if verdict == "not_met":
        a["result_reason"] = "must-have not met: " + ", ".join(reasons)
        d.step, d.share_human, d.result, d.why = "not_met", bool(human), "in_progress", a["result_reason"]
        return d
    if verdict == "met":
        d.result = "qualified"
        a["result_reason"] = "meets the must-haves for " + programme
        if not a.get("material_sent"):
            m_lines, m_urls, a["material_sent"] = _material(programme, cfg)
            d.lines += m_lines
            d.allowed_urls += m_urls
            if not m_lines:
                d.lines.append("Our team will send the brochure.")
    else:
        d.result = "in_progress"
        a["result_reason"] = "waiting for: " + ", ".join(reasons) if reasons else a.get("result_reason", "")

    if d.result == "qualified" and a.get("start_timeline") == "within_6_months" and a.get("agrees_to_call") is True:
        a["handover_reason"] = "qualified, wants to start within 6 months and agreed to a call"
        d.step, d.pause, d.why = "handover", True, a["handover_reason"]
        return d

    nxt = S.next_slot(programme, a, contact_has_name or bool(a.get("name")))
    if nxt:
        d.step, d.ask, d.why = "ask", nxt, f"next question: {nxt}"
    else:
        d.step, d.why = "wrap_up", "everything asked"
    return d


def _result_for(a: dict, current: str) -> str:
    programme = a.get("programme")
    if programme in S.SLICE and S.musthaves(programme, a)[0] == "met":
        return "qualified"
    return "in_progress" if current == "junk" else current
