"""Lead statuses, the same for every industry. What earns one is the pack's rule; what Meta is told is config."""

STAGES = ("in_progress", "interested", "qualified", "confirmed")     # a lead moves forward through these
STATUSES = (*STAGES, "junk")


def after_agent_turn(current: str, proposed: str) -> str:
    """The agent only moves a lead forward. A person in the panel may set anything.

    It may still close a lead as junk, or revive a junk one, but never undoes a qualified or confirmed lead."""
    if current in ("qualified", "confirmed"):
        return current if proposed == "junk" or STAGES.index(proposed) < STAGES.index(current) else proposed
    if current == "interested" and proposed == "in_progress":
        return current
    return proposed
