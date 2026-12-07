"""The daily cap on paid model calls. Over the cap the model counts as unavailable, so the pack's
normal fallback answers the lead and nothing more is spent."""
from core.llm import LLMError


class CappedLLM:
    def __init__(self, llm, store, cap: int):
        self.llm, self.store, self.cap = llm, store, cap

    def _take(self) -> None:
        if not self.store.take_model_call(self.cap):
            raise LLMError("daily model call limit reached")
        self.store.conn.release()      # the count is committed; do not hold a pooled connection while the model works

    def json(self, system: str, user: str) -> dict:
        self._take()
        return self.llm.json(system, user)

    def text(self, system: str, user: str) -> str:
        self._take()
        return self.llm.text(system, user)
