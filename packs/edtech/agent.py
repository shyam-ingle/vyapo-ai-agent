"""The edtech turn: Understand -> Remember -> Decide -> Compose -> Check. The core calls `run_turn`."""
from dataclasses import asdict

from core.llm import LLMError
from core.pipeline import TurnContext, TurnOutcome
from packs.edtech import check, compose, decide, understand


def run_turn(ctx: TurnContext) -> TurnOutcome:
    cfg = ctx.pack_config
    history = [("bot", ctx.greeting), *ctx.history] if ctx.greeting else ctx.history
    introduce = ctx.first_reply and "ai assistant" not in ctx.greeting.lower()     # say it once, not twice
    u = understand.understand(ctx.llm, cfg, ctx.answers, history, ctx.new_text)
    d = decide.decide(cfg, ctx.answers, u, bool(ctx.contact_name), not ctx.first_reply, ctx.result,
                      ctx.ad_text, ctx.ad_id)
    if ctx.first_reply and not introduce:
        d.notes = [*d.notes, "They have already been greeted and told you are an AI assistant. Do not greet or introduce yourself again."]
    said = ctx.new_text
    if u.picked:           # the writer never saw the list (the web welcome lives in the browser), so spell the number out
        said = f"{ctx.new_text} (their choice from our service list: {u.picked})"
        d.notes = [*d.notes, f"The lead chose '{u.picked}' from our list by its number. Never ask what the number means."]
    detail = {"understood": {k: v for k, v in asdict(u).items() if v not in (None, "", {}, False)},
              "decision": {"next_action": d.step, "resolved_intent": u.topic or u.escalate or d.step,
                           "missing_slot": d.ask, "proposed_slot_updates": u.slots,
                           "slot_update_validation": {"rejected": u.rejected},
                           "response_directive": {"lines": d.lines, "notes": d.notes, "share_human": d.share_human},
                           "why": d.why}}
    answers = dict(d.answers)
    if d.pause:
        answers.pop("handover_ack", None)         # a new handover may be acknowledged again
    if d.ask:
        answers["_last_asked"] = d.ask
    elif "_last_asked" in answers:
        answers["_last_asked"] = None

    if d.silent:
        return TurnOutcome(None, answers, d.result, d.pause, detail)

    # Compose, then Check. One try; a reply that fails is replaced by a fixed safe one.
    reply, problems, used = None, [], "model"
    if d.step in compose.FIXED_STEPS:
        reply = compose.fallback(cfg, d, introduce, ctx.contact_name)
        problems = check.check_reply(reply, d, cfg, ctx.new_text, introduce)
        detail["check"] = {"passed": not problems, "problems": problems, "reply_from": "fixed_reply"}
        return TurnOutcome(None if problems else reply, answers, d.result, d.pause or bool(problems), detail)
    try:
        reply = compose.compose(ctx.llm, cfg, d, history, said, ctx.contact_name, introduce, u.language)
        reply = compose.with_number(cfg, d, reply)
        problems = check.check_reply(reply, d, cfg, ctx.new_text, introduce)
    except LLMError as exc:
        problems = [f"model error: {exc}"]
    if problems:
        rejected, reply, used = reply, compose.fallback(cfg, d, introduce, ctx.contact_name), "fixed_reply"
        detail["rejected_reply"] = rejected
        left = check.check_reply(reply, d, cfg, ctx.new_text, introduce)
        if left:   # a fixed reply must never fail; if it does, say nothing and let a person see the chat
            detail["check"] = {"passed": False, "problems": problems, "fixed_reply_problems": left}
            return TurnOutcome(None, answers, d.result, True, detail)
    detail["check"] = {"passed": not problems, "problems": problems, "reply_from": used}
    reply = compose.with_website(cfg, d, reply)          # added by code, so it is there even if the model left it out
    return TurnOutcome(reply, answers, d.result, d.pause, detail)
