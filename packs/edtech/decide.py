"""Decide: all rules are code. The model never chooses the result, the next question or a handover."""
from dataclasses import dataclass, field, replace

from core import adtext
from packs.edtech import slots as S
from packs.edtech.understand import Understood

SILENT_JUNK = ("spam", "abuse", "vendor", "test")   # closed without a reply
MAX_REDIRECTS = 2      # off-topic messages in a row that are redirected before the junk rules apply
MAX_REPEATS = 2        # the same question again with nothing new from the lead


@dataclass
class Decision:
    step: str                        # what this reply is for (see texts.STEP_FALLBACK)
    ask: str | None = None           # key of the one question to ask
    question: str | None = None      # its words
    lines: list = field(default_factory=list)     # statements the reply may make (approved wording)
    notes: list = field(default_factory=list)     # guidance for the writer only
    share_human: bool = False
    pause: bool = False
    result: str = "in_progress"
    answers: dict = field(default_factory=dict)
    why: str = ""
    allowed_urls: list = field(default_factory=list)
    silent: bool = False


def _facts(programme: str | None, cfg: dict) -> dict:
    return next((p.get("facts", {}) for p in cfg["programmes"] if p["id"] == programme), {})


def _acknowledge(d: Decision, label: str) -> None:
    """The first reply thanks them for what they came about."""
    d.lines = [f"Thank you for your interest in {label}.", *d.lines]
    d.notes = [*d.notes, "Open with that thank-you (after saying you are the AI assistant), in the lead's language."]


def _topic_lines(topic: str | None, cfg: dict, programme: str | None = None) -> tuple[list, list, bool]:
    """Approved statements for a question. The flag says the question could not be answered."""
    fact = _facts(programme, cfg).get(topic)
    if fact:
        notes = ["Add no detail beyond these statements."]
        if topic == "salary":
            notes.append("Do not state any salary figure.")
        if topic == "eligibility":
            return [fact, "Our counsellor will confirm eligibility and recognition for your case."], \
                   [*notes, "Do not say whether they are eligible."], False
        return [fact], notes, False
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
        # The only figure we have is for nurses; nobody else is given it.
        if programme not in S.NURSE_PROGRAMMES or "knowledge.nurse_salary_gross_per_month" in unconfirmed \
                or not k.get("nurse_salary_gross_per_month"):
            return ["Salary details will be confirmed by our counsellor. Any figure is gross and not guaranteed."], \
                   ["Do not state any salary figure."], False
        return [f"Salary: {k['nurse_salary_gross_per_month']}. Figures are gross and not guaranteed."], [], False
    if topic == "ausbildung" and k.get("ausbildung"):
        return [k["ausbildung"]], ["Add no detail beyond these statements."], False
    if topic == "about":
        b = cfg["business"]
        points = [p for i, p in enumerate(b["trust_points"]) if f"business.trust_points[{i}]" not in unconfirmed]
        return [b["about"], *points], [], False
    if topic == "contact":
        b = cfg["business"]
        return [f"Office address: {b['office']}.", f"Email: {b['email']}"], \
               ["Give the address or email the lead asked for, exactly as written.",
                "If the lead asks where to send their portfolio, confirm this email is the right place. "
                "Never tell the lead to send payments here; for any other documents, say a counsellor will tell them."], False
    if topic == "eligibility":
        return ["Our counsellor will confirm eligibility and recognition for your case."], \
               ["Do not say whether they are eligible."], False
    if topic in ("other", "webinar", "jobs", "visa", "german_requirement", "benefits", "ausbildung"):
        return [], [], True                       # no approved answer for this programme
    return [], [], False


def _add_note(a: dict, note: str) -> None:
    """Something the counsellor has to follow up, recorded once."""
    have = a.get("open_questions", "")
    if note not in have:
        a["open_questions"] = f"{have}; {note}" if have else note


def _material(programme: str, cfg: dict) -> tuple[list, list, str]:
    group = (S.definition(cfg, programme) or {}).get("materials", "")
    items = cfg["materials"]["items"].get(group, {})
    given = {k: v for k, v in items.items() if v and not k.endswith("_date")}
    if given:
        return [f"{k.replace('_', ' ').capitalize()}: {v}" for k, v in given.items()], list(given.values()), \
               "sent: " + ", ".join(given)
    return [], [], "pending: " + cfg["materials"]["if_missing"]


def decide(cfg: dict, answers: dict, u: Understood, contact_has_name: bool,
           has_bot_reply: bool, result: str, ad_text: str = "", ad_id: str = "") -> Decision:
    d = _decide(cfg, answers, u, contact_has_name, has_bot_reply, result, ad_text, ad_id)
    _limit_repeats(cfg, d, u)
    # The status is set after the flow, which has its own use for the must-haves (what to ask, send and hand over).
    if d.result != "junk":
        d.result = _status(cfg, d.answers, u)
    d.question = S.question(cfg, d.ask, d.answers)
    service = d.answers.get("programme")
    if not has_bot_reply and d.step in ("ask", "suggest", "handover", "wrap_up") \
            and (S.definition(cfg, service) or service in cfg.get("groups", {})):
        _acknowledge(d, S.label(cfg, service))
    return d


def _limit_repeats(cfg: dict, d: Decision, u: Understood) -> None:
    """A lead who cannot answer is not asked for ever: after MAX_REPEATS repeats of one question that brought nothing
    new, a person takes over."""
    if not d.ask or d.step == "off_topic":        # off topic has its own limit; a step with no question changes nothing
        return
    slot, times = d.answers.get("_asked") or (None, 0)
    new = u.slots or u.programme or u.escalate or u.under_18 or u.topic not in (None, "other")
    times = times + 1 if slot == d.ask and not new else 0
    if times <= MAX_REPEATS:
        d.answers["_asked"] = [d.ask, times]
        return
    d.answers.pop("_asked", None)
    d.answers["handover_reason"] = "could not answer our question"
    d.step, d.ask, d.pause, d.why = "handover", None, True, "same question repeated"
    d.share_human = bool(cfg["handover"].get("human_contact"))
    d.lines = []


def _status(cfg: dict, a: dict, u: Understood) -> str:
    """Interested: named a job or course, listed or not, or replied after an ad picked it. Qualified: meets its must-haves and wants a call."""
    programme = a.get("programme")
    if programme in (None, S.UNSURE) or a.get("opted_out") or a.get("minor") or a.get("_programme_from_ad"):
        return "in_progress"          # a service taken from the ad alone is not yet the lead's own interest
    met = S.definition(cfg, programme) is not None and S.qualifies(cfg, programme, a)[0] == "met"
    wants_call = a.get("agrees_to_call") is True or u.escalate == "asks_human"
    return "qualified" if met and wants_call and a.get("consent") is not False else "interested"


def _decide(cfg: dict, answers: dict, u: Understood, contact_has_name: bool,
            has_bot_reply: bool, result: str, ad_text: str, ad_id: str = "") -> Decision:
    human = cfg["handover"].get("human_contact")
    a = dict(answers)
    a.update(S.implied(cfg, u.slots))
    accepted = a.pop(S.SUGGESTION, None)        # only ever about the latest suggestion
    d = Decision(step="ask", answers=a, result=result)

    if u.failed:
        d.step, d.share_human, d.why = "human_number", bool(human), "model unavailable"
        d.answers = answers
        return d
    if u.opt_out:
        a["opted_out"] = True
        d.step, d.why = "opt_out", "asked to stop"
        return d

    # A person's number is offered only after two unclear messages in a row; the first one is simply asked again.
    before_run = a.pop("_unclear", 0)           # a clear message ends the run
    unclear_run = before_run + 1 if u.unclear else 0
    if unclear_run:
        a["_unclear"] = unclear_run

    # Scope: a message that is only off topic gets a fixed redirect. Nothing it said is saved and nothing changes.
    has_content = u.slots or u.programme or u.escalate or u.under_18 or u.topic not in (None, "other")
    if u.off_topic and not has_content and u.junk in (None, "unrelated"):
        count = answers.get("_off_topic", 0) + 1
        if count <= MAX_REDIRECTS or u.junk is None:
            pending = answers.get("_last_asked")
            blocked = answers.get("minor") or answers.get("consent") is False
            d.step, d.why = "off_topic", "off topic or an attempt to steer the agent"
            d.ask = pending if S.question(cfg, pending, answers) and not blocked else None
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

    # No service yet and none named: take the one their ad is about. "Not sure" says less than the ad.
    from_ad = next((s for s, ids in cfg.get("ad_ids", {}).items() if ad_id and ad_id in ids), None) \
        or adtext.match(ad_text, cfg.get("ad_keywords", {}))
    narrows = S.is_variant(cfg, from_ad, u.programme)     # the ad says which kind of the service they named
    if from_ad and not a.get("programme") and (u.programme in (None, S.UNSURE) or narrows):
        u = replace(u, programme=from_ad)
        if not narrows:
            a["_programme_from_ad"] = True
    elif a.get("_programme_from_ad") and (u.programme not in (None, S.UNSURE) or (has_bot_reply and not u.unclear)):
        a.pop("_programme_from_ad")          # the lead named it or answered us: their own interest now

    asked_about = S.resolve_programme(cfg, u.programme, a)
    topic_lines, topic_notes, cannot_answer = _topic_lines(u.topic, cfg, asked_about)
    d.lines, d.notes = topic_lines, topic_notes
    if u.topic == "webinar" and not cannot_answer:
        m_lines, m_urls, _ = _material(asked_about, cfg)
        d.lines += m_lines or ["Our team will send you the registration link."]
        d.allowed_urls += m_urls
        if not m_lines:
            _add_note(a, "wants the webinar registration link")
    if cannot_answer:
        a["open_questions"] = (a.get("open_questions", "") + "; " if a.get("open_questions") else "") + "question the agent could not answer"
        d.share_human = bool(human)

    if u.escalate:
        a["handover_reason"] = u.escalate.replace("_", " ")
        d.step, d.pause, d.share_human, d.why = "handover", True, bool(human), f"escalate: {u.escalate}"
        d.result = _result_for(cfg, a, result)
        return d

    if u.under_18 or a.get("minor"):
        if a.get("minor") and not u.under_18 and has_bot_reply:
            a["handover_reason"] = "under 18, needs a parent or guardian"
            d.step, d.pause, d.share_human, d.why = "handover", True, bool(human), "minor, second message"
        else:
            a["minor"], d.step, d.why = True, "minor_guardian", "under 18"
        return d

    claimed = u.programme
    offered = a.get("_suggested") or []
    if offered:
        if claimed in (None, a.get("programme")):     # no service named: a yes takes the only one offered
            claimed = offered[0] if accepted is True and len(offered) == 1 else None
        if claimed:                                   # moved to another service
            a.pop("_suggested")
            a["programme"] = claimed
        elif accepted is False:
            a.pop("_suggested")
            return _team_follow_up(d, a, human, "did not want the suggested service")

    programme = S.resolve_programme(cfg, claimed, a)
    groups = cfg.get("groups", {})
    if programme and programme != S.UNSURE and programme not in groups and S.definition(cfg, programme) is None:
        a["programme"] = programme
        a["handover_reason"] = "asked for a service that is not listed"
        d.step, d.pause, d.share_human, d.why = "out_of_slice", True, bool(human), "other service"
        return d
    if programme:
        a["programme"] = programme
    before = answers.get("programme")
    if before and programme and _family(cfg, before) != _family(cfg, programme):
        for key in ("_suggested", "material_sent", "result_reason", "team_follow_up"):
            a.pop(key, None)                          # these belonged to the previous service

    if programme is None:
        if unclear_run >= 2:
            d.step, d.share_human, d.why = "human_number", bool(human), "unclear twice"
        else:
            d.step, d.ask, d.why = "ask_programme", "service", "service unknown"
        return d
    if programme != S.UNSURE and S.definition(cfg, programme) is None:   # a family of services, e.g. study: ask which one
        d.step, d.ask, d.why = "ask", programme, "which kind of " + programme
        return d
    if unclear_run >= 2 and not u.topic and u.programme != S.UNSURE:
        d.step, d.share_human, d.why = "human_number", bool(human), "unclear"
        return d

    if a.get("consent") is False or a.get("agrees_to_call") is False:
        d.step, d.why = "consent_declined", "no consent to be contacted"
        d.result = _result_for(cfg, a, result)
        return d

    if programme == S.UNSURE:
        d.result = "in_progress"
        return _advise(cfg, d, a, human, programme, "not sure which service")

    verdict, reasons = S.qualifies(cfg, programme, a)
    if verdict == "not_met":
        d.result = "in_progress"
        a["result_reason"] = "must-have not met: " + ", ".join(reasons)
        rule = (S.definition(cfg, programme) or {}).get("if_not_met")
        if rule:
            return _reassure(d, a, human, rule)
        return _advise(cfg, d, a, human, programme, a["result_reason"])

    d.result = "qualified" if verdict == "met" else "in_progress"
    a["result_reason"] = ("meets the must-haves for " + programme) if verdict == "met" else "waiting for: " + ", ".join(reasons)

    p = S.definition(cfg, programme)
    nxt = S.education_slot(cfg, programme, a) or S.next_slot(cfg, p["ask"], a, contact_has_name)
    if nxt:
        d.step, d.ask, d.why = "ask", nxt, f"next question: {nxt}"
        return d

    # The service's questions are done: share the material, then the contact details.
    if d.result == "qualified" and not a.get("material_sent"):
        m_lines, m_urls, a["material_sent"] = _material(programme, cfg)
        webinar = _facts(programme, cfg).get("webinar")
        if not m_lines:
            m_lines = ["Our team will send you the registration link." if webinar else "Our team will send the brochure."]
        if webinar:
            m_lines = [webinar, *m_lines]
        d.lines += [line for line in m_lines if line not in d.lines]
        d.allowed_urls += m_urls

    soon = a.get("start_timeline") == "within_6_months"
    if d.result == "qualified" and a.get("agrees_to_call") is True and (soon or p.get("handover_any_start")):
        a["handover_reason"] = "qualified, wants to start within 6 months and agreed to a call" if soon \
            else "qualified and agreed to a call"
        d.step, d.pause, d.why = "handover", True, a["handover_reason"]
        return d

    nxt = S.next_slot(cfg, cfg["closing_questions"], a, contact_has_name or bool(a.get("name")))
    if nxt:
        d.step, d.ask, d.why = "ask", nxt, f"next question: {nxt}"
    else:
        d.step, d.why = "wrap_up", "everything asked"
    return d


def _advise(cfg: dict, d: Decision, a: dict, human, programme: str, why: str) -> Decision:
    """Suggest services from their education; if none fits, pass them to the team."""
    if a.get("team_follow_up"):                       # already passed to the team: just answer
        return _team_follow_up(d, a, human, a["team_follow_up"])
    if a.get("education") is None:
        d.step, d.ask, d.why = "ask", "education", "need their education to suggest a service"
        return d
    options, say = S.suggestions(cfg, programme, a)
    if not options:
        return _team_follow_up(d, a, human, "no service fits their education")
    a["_suggested"], a["_rejected"] = options, [*a.get("_rejected", []), programme]
    names = " or ".join(S.label(cfg, s) for s in options)
    d.lines.append(say or f"Based on your education, {names} could suit you.")
    d.step, d.ask, d.why = "suggest", S.SUGGESTION, why
    return d


def _reassure(d: Decision, a: dict, human, rule: dict) -> Decision:
    """A requirement is not met and the service says what to do: reassure, ask the one question, share the number.
    Asked once; after the answer (or none) the team follows up and the bot keeps answering."""
    if not rule.get("ask"):                           # nothing to ask: say it once and pass them to the team
        if not a.get("team_follow_up"):
            d.lines.append(rule["say"])
        return _team_follow_up(d, a, human, a["result_reason"])
    if a.get(rule["ask"]) is not None or a.get("_reassured") or a.get("team_follow_up"):
        why = a["result_reason"] + (f"; their goal: {a[rule['ask']]}" if a.get(rule["ask"]) is not None else "")
        return _team_follow_up(d, a, human, why)
    a["_reassured"] = True
    d.lines.append(rule["say"])
    d.step, d.ask, d.share_human, d.why = "ask", rule["ask"], bool(human), a["result_reason"]
    return d


def _family(cfg: dict, programme: str) -> str:
    return (S.definition(cfg, programme) or {}).get("group") or programme


def _team_follow_up(d: Decision, a: dict, human, why: str) -> Decision:
    """Nothing fits. The bot keeps answering; the lead is noted for the team."""
    first = not a.get("team_follow_up")
    a["team_follow_up"] = why
    _add_note(a, "contact with the best options")
    d.result, d.why = "in_progress", why
    d.step, d.share_human = ("not_met", bool(human)) if first or not d.lines else ("answer", d.share_human)
    return d


def _result_for(cfg: dict, a: dict, current: str) -> str:
    programme = a.get("programme")
    if S.definition(cfg, programme) and S.qualifies(cfg, programme, a)[0] == "met":
        return "qualified"
    return "in_progress" if current == "junk" else current
