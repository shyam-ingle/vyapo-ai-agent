import json
import pytest
from fastapi.testclient import TestClient

from core import businesses, whatsapp
from core.app import create_app
from core.config import Settings
from core.db import connect

SECRETS = {"WA_SECRET_ALPHA": "secret-alpha", "WA_SECRET_BETA": "secret-beta"}


def config_for(env_name: str) -> dict:
    return {"languages": ["en"], "whatsapp": {"app_secret_env": env_name}}


@pytest.fixture(autouse=True)
def no_paid_model_calls(monkeypatch):
    """Tests must never reach a real model. Any attempt fails the test."""
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to call the real model")
    monkeypatch.setattr("core.llm.OpenAIChat._chat", refuse)


@pytest.fixture(autouse=True)
def no_real_meta_events(monkeypatch):
    """Tests must never report anything to Meta."""
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to send a real Meta event")
    monkeypatch.setattr("core.capi.CapiSender.send", refuse)


@pytest.fixture(autouse=True)
def no_real_google(monkeypatch):
    """Tests must never write to a real Google Sheet, even with a key file in the repo folder."""
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to reach real Google")
    monkeypatch.setattr("core.sheets.SheetsSender._call", refuse)
    monkeypatch.setattr("core.sheets.SheetsSender.available", lambda self: False)
    monkeypatch.delenv("GOOGLE_SHEETS_CREDENTIALS_JSON", raising=False)


@pytest.fixture(autouse=True)
def no_seed_from_env(monkeypatch):
    """A developer's .env may name a seed business; tests build their own."""
    for k in ("VYAPO_SEED_BIZ_ID", "VYAPO_SEED_ADMIN_USERNAME", "VYAPO_SEED_ADMIN_PASSWORD"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def settings(tmp_path, monkeypatch):
    for k, v in SECRETS.items():
        monkeypatch.setenv(k, v)
    return Settings(db_path=str(tmp_path / "t.db"), verify_token="vt", allow_unsigned_webhooks=False)


@pytest.fixture
def conn(settings):
    create_app(settings)
    c = connect(settings.db_path)
    businesses.create_business(c, "alpha", "Alpha Edu", "edtech", "PID_A", config_for("WA_SECRET_ALPHA"))
    businesses.create_business(c, "beta", "Beta Edu", "edtech", "PID_B", config_for("WA_SECRET_BETA"))
    yield c
    c.close()


@pytest.fixture
def client(settings, conn):
    return TestClient(create_app(settings))


def payload(pid: str, phone: str, wa_id: str, text="Hi", referral: dict | None = None, name="Lead") -> dict:
    msg = {"from": phone, "id": wa_id, "timestamp": "1700000000", "type": "text", "text": {"body": text}}
    if referral:
        msg["referral"] = referral
    return {"entry": [{"changes": [{"value": {
        "metadata": {"phone_number_id": pid},
        "contacts": [{"wa_id": phone, "profile": {"name": name}}],
        "messages": [msg]}}]}]}


def post(client, data: dict, secret: str | None):
    body = json.dumps(data).encode()
    headers = {"Content-Type": "application/json"}
    if secret is not None:
        headers["X-Hub-Signature-256"] = whatsapp.sign(secret, body)
    return client.post("/webhooks/whatsapp", content=body, headers=headers)
