import json

from core.llm import LLMError


class FakeLLM:
    """Scripted model. `understand` is a list of dicts (one per turn); compose writes a plain compliant reply
    from the context unless `compose` gives a scripted text."""

    def __init__(self, understand=None, compose=None, fail=False):
        self.understand = list(understand or [])
        self.compose = list(compose or [])
        self.fail, self.calls = fail, []

    def json(self, system, user):
        self.calls.append("json")
        if self.fail:
            raise LLMError("down")
        return self.understand.pop(0) if self.understand else {}

    def text(self, system, user):
        self.calls.append("text")
        if self.fail:
            raise LLMError("down")
        if self.compose:
            return self.compose.pop(0)
        ctx = json.loads(user.split("Context:\n", 1)[1].split("\nRecent chat:", 1)[0])
        parts = []
        if ctx["introduce_as_ai_assistant"]:
            parts.append("Hi! I'm Mindbiz's AI assistant.")
        parts += ctx["approved_statements"]
        if ctx["human_contact_number"]:
            parts.append(f"You can reach our team on {ctx['human_contact_number']}.")
        if "which programme" in ctx["step"].lower():
            parts.append("Which programme are you interested in?")
        if ctx["question_to_ask"]:
            parts.append(ctx["question_to_ask"])
        return " ".join(parts) or "Thank you."
