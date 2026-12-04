"""Edtech industry pack. The turn lives in agent.py; this slice covers nursing and physiotherapy."""
PACK_ID = "edtech"


def validate_config(values: dict) -> dict:
    """Check and normalise the `pack` values of a business config. Raises if they are wrong."""
    from packs.edtech.schema import EdtechConfig
    return EdtechConfig.model_validate(values).model_dump()


def run_turn(ctx):
    from packs.edtech.agent import run_turn as _run
    return _run(ctx)
