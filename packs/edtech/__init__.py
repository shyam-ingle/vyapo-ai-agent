"""Edtech industry pack. The turn lives in agent.py; services, questions and rules come from the business config."""
PACK_ID = "edtech"


def validate_config(values: dict) -> dict:
    """Check and normalise the `pack` values of a business config. Raises if they are wrong."""
    from packs.edtech.schema import EdtechConfig
    return EdtechConfig.model_validate(values).model_dump()


def paused_reply(cfg: dict, answers: dict) -> tuple[str, dict] | None:
    """What to say once to a lead who writes after the agent handed the chat over, and the answers to save."""
    text = cfg["handover"].get("paused_reply")
    if not text or answers.get("handover_ack") or answers.get("opted_out") or "handover_reason" not in answers:
        return None
    return text, {**answers, "handover_ack": True}


def run_turn(ctx):
    from packs.edtech.agent import run_turn as _run
    return _run(ctx)


def summary(cfg: dict, answers: dict) -> dict:
    """What a sales person copies about this lead."""
    from core.summary import build
    name = next((p["name"] for p in cfg.get("programmes", []) if p["id"] == answers.get("programme")), None)
    return build(answers, "programme", name)
