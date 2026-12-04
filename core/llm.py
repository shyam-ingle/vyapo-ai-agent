"""The model behind Understand and Compose. Off unless VYAPO_LLM_MODEL is set. Tests use a fake."""
import json
import os
import re

import httpx


# Not a secret and the same everywhere, so it lives here. Only reasoning models accept it.
REASONING_EFFORT = "low"


class LLMError(Exception):
    pass


def _error_message(response) -> str:
    """The provider's reason, shortened, with anything that looks like a key removed."""
    try:
        message = str(response.json()["error"]["message"])
    except (KeyError, TypeError, ValueError):
        return "no details"
    return re.sub(r"sk-[A-Za-z0-9_*\-]+", "sk-***", message)[:300]


class OpenAIChat:
    """Chat completions on api.openai.com. In the cloud the proxy adds the key; locally set OPENAI_API_KEY."""

    def __init__(self, model: str, base_url: str = "https://api.openai.com/v1", timeout: float = 30):
        self.model, self.base_url, self.timeout = model, base_url, timeout

    def _chat(self, system: str, user: str, as_json: bool) -> str:
        # No temperature: reasoning models reject anything but their default.
        body = {"model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if as_json:
            body["response_format"] = {"type": "json_object"}
        body["reasoning_effort"] = REASONING_EFFORT
        key = os.getenv("OPENAI_API_KEY", "")
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            r = httpx.post(f"{self.base_url}/chat/completions", json=body, headers=headers, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise LLMError(f"network error: {type(exc).__name__}") from exc
        if r.status_code != 200:
            raise LLMError(f"model error {r.status_code}: {_error_message(r)}")
        try:
            return r.json()["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMError("unexpected model response") from exc

    def json(self, system: str, user: str) -> dict:
        try:
            out = json.loads(self._chat(system, user, True))
        except ValueError as exc:
            raise LLMError("model did not return JSON") from exc
        if not isinstance(out, dict):
            raise LLMError("model did not return a JSON object")
        return out

    def text(self, system: str, user: str) -> str:
        return self._chat(system, user, False).strip()


def from_settings(settings):
    """None means the agent is off: messages are saved and nothing is answered."""
    return OpenAIChat(settings.llm_model) if settings.llm_model else None
