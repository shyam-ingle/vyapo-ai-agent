"""Business registry and versioned business config.

These functions work across businesses (they look a business up by phone number),
so they are the only place besides the super admin that is not scoped by biz_id.
"""
import json
import re
import sqlite3
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.db import now
from core.packs import load_pack
from core.statuses import STATUSES

BIZ_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
# The only event names Meta takes for business messaging. It has none for junk.
META_EVENTS = {"Purchase", "LeadSubmitted", "QualifiedLead", "InitiateCheckout", "AddToCart", "ViewContent",
               "OrderCreated", "OrderShipped", "OrderDelivered", "OrderCanceled", "OrderReturned", "CartAbandoned",
               "RatingProvided", "ReviewProvided"}


class _Model(BaseModel):
    """Reading a saved config ignores keys it does not know, so a version saved by newer code never stops older
    code from running. Saving is strict (context strict=True): an unknown key is a typo and is refused."""
    model_config = ConfigDict(extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def _no_unknown_keys(cls, data, info):
        if info.context and info.context.get("strict") and isinstance(data, dict):
            unknown = sorted(set(data) - set(cls.model_fields))
            if unknown:
                raise ValueError(f"unknown setting(s) {unknown}")
        return data


class WhatsAppConfig(_Model):
    # Names of environment variables. The secrets themselves never go in the database.
    app_secret_env: str
    access_token_env: str | None = None


class MetaConfig(_Model):
    waba_id: str | None = None
    capi_dataset_id: str | None = None      # none = nothing is sent to Meta
    # lead status -> Meta event name
    capi_events: dict[str, str] = {"interested": "LeadSubmitted", "qualified": "QualifiedLead", "confirmed": "Purchase"}
    currency: str = Field(default="INR", pattern="^[A-Z]{3}$")      # of the amount sent with a Purchase
    capi_test_code: str | None = None       # Events Manager test code, only while checking the setup

    @field_validator("capi_events")
    @classmethod
    def _known_events(cls, v: dict) -> dict:
        wrong = set(v) - set(STATUSES)
        if wrong or set(v.values()) - META_EVENTS:
            raise ValueError("capi_events maps a lead result to one of Meta's business messaging event names")
        return v


class WebConfig(_Model):
    """What the public chat page shows. Display values only, nothing secret."""
    agent_name: str = "Assistant"
    welcome_message: str = "Hi there! How can we help you?"
    status_text: str = "online"
    avatar_image_url: str = ""
    contact_phone: str = ""
    suggestion_chips: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("avatar_image_url")
    @classmethod
    def _safe_url(cls, v: str) -> str:
        if v and not (v.startswith("https://") or v.startswith("http://") or v.startswith("/")):
            raise ValueError("avatar_image_url must be an http(s) URL or a path starting with /")
        return v


class SheetColumn(_Model):
    """One column of the business's lead sheet: a lead field, or the lead's answers to these questions."""
    title: str
    field: Literal["time", "name", "phone", "status", "service", "other", "chat_link"] | None = None
    answers: list[str] = []         # answer keys; those the lead gave are joined with " · "
    width: int = Field(default=140, ge=40, le=600)

    @model_validator(mode="after")
    def _one_source(self):
        if (self.field is None) == (not self.answers):
            raise ValueError("a sheet column takes either `field` or `answers`")
        return self


class SheetsConfig(_Model):
    """Leads at these statuses go to one row each in a Google Sheet. The service account key is in the environment."""
    spreadsheet_id: str = Field(min_length=10)
    tab: str = "Leads"
    panel_url: str | None = None    # public address of the admin panel; a `chat_link` column opens the lead's chat there
    timezone: str = "Asia/Kolkata"
    statuses: list[str] = ["interested", "qualified", "confirmed"]
    columns: list[SheetColumn] = Field(min_length=1)

    @field_validator("statuses")
    @classmethod
    def _known(cls, v: list) -> list:
        if not v or set(v) - set(STATUSES):
            raise ValueError(f"statuses must be some of {STATUSES}")
        return v

    @field_validator("timezone")
    @classmethod
    def _zone(cls, v: str) -> str:
        ZoneInfo(v)
        return v

    @field_validator("panel_url")
    @classmethod
    def _https(cls, v: str | None) -> str | None:
        if v is not None and not v.startswith("https://"):
            raise ValueError("panel_url must start with https://")
        return v.rstrip("/") if v else v

    @model_validator(mode="after")
    def _status_column(self):
        if any(c.field == "chat_link" for c in self.columns) and not self.panel_url:
            raise ValueError("a chat_link column needs panel_url")
        if sum(c.field == "status" for c in self.columns) != 1:
            raise ValueError("the sheet needs exactly one status column")
        return self


class FollowUpConfig(_Model):
    """One fixed message to a lead who went quiet after our first reply. `by_ad` picks the text by ad ID."""
    after_minutes: int = Field(default=10, ge=5, le=1200)
    text: str = Field(default="", max_length=1000)     # used when the ad has no text of its own; empty = send nothing
    by_ad: dict[str, str] = {}


class BusinessConfig(_Model):
    languages: list[str] = Field(min_length=1)
    whatsapp: WhatsAppConfig
    meta: MetaConfig = MetaConfig()
    sheets: SheetsConfig | None = None      # none = no Google Sheet
    followup: FollowUpConfig | None = None
    web: WebConfig = WebConfig()
    # Ceiling on paid model calls per UTC day, to limit what abuse of the open chat can cost. 2 calls per message.
    daily_model_calls: int = Field(default=500, ge=0)
    # Values the pack reads (facts, links, tone, rules). The core does not interpret them.
    pack: dict[str, Any] = {}


def _validated(pack_id: str, config: dict) -> BusinessConfig:
    """Validate the core config, then let the business's pack check its own `pack` values.
    The core never knows what a pack's values mean; it only calls the pack's hook if there is one."""
    cfg = BusinessConfig.model_validate(config, context={"strict": True})
    check = getattr(load_pack(pack_id), "validate_config", None)
    if check is not None and cfg.pack:
        cfg.pack = check(cfg.pack)
    return cfg


def create_business(conn: sqlite3.Connection, biz_id: str, name: str, pack_id: str,
                    phone_number_id: str, config: dict) -> None:
    if not BIZ_ID_RE.match(biz_id):
        raise ValueError("biz_id must be 2-32 chars of a-z, 0-9, '_' or '-'")
    cfg = _validated(pack_id, config)
    with conn:
        conn.execute(
            "INSERT INTO businesses (biz_id, name, pack_id, phone_number_id, created_at) VALUES (?,?,?,?,?)",
            (biz_id, name, pack_id, phone_number_id, now()),
        )
        conn.execute(
            "INSERT INTO business_configs (biz_id, version, config_json, created_at) VALUES (?,?,?,?)",
            (biz_id, 1, cfg.model_dump_json(), now()),
        )


def set_config(conn: sqlite3.Connection, biz_id: str, config: dict) -> int:
    """Save a new config version and return its number. Old versions are kept."""
    biz = conn.execute("SELECT pack_id FROM businesses WHERE biz_id = ?", (biz_id,)).fetchone()
    if biz is None:
        raise ValueError(f"Unknown business: {biz_id}")
    cfg = _validated(biz["pack_id"], config)
    with conn:
        row = conn.execute("SELECT MAX(version) AS v FROM business_configs WHERE biz_id = ?", (biz_id,)).fetchone()
        if row["v"] is None:
            raise ValueError(f"Unknown business: {biz_id}")
        version = row["v"] + 1
        conn.execute(
            "INSERT INTO business_configs (biz_id, version, config_json, created_at) VALUES (?,?,?,?)",
            (biz_id, version, cfg.model_dump_json(), now()),
        )
    return version


# (database, biz_id) -> ((version, created_at), config). A saved version is never changed, so there is nothing to
# clear: every read asks only for the newest version's number and reloads when it differs. A config row edited by
# hand keeps its number and is not noticed until a restart; save a new version instead.
_config_cache: dict = {}


def get_config(conn: sqlite3.Connection, biz_id: str) -> tuple[int, BusinessConfig]:
    head = conn.execute(
        "SELECT version, created_at FROM business_configs WHERE biz_id = ? ORDER BY version DESC LIMIT 1", (biz_id,),
    ).fetchone()
    if head is None:
        raise ValueError(f"Unknown business: {biz_id}")
    stamp = (head["version"], head["created_at"])
    database = getattr(conn, "target", None)      # a connection of unknown origin is not cached
    cached = _config_cache.get((database, biz_id)) if database else None
    if cached is None or cached[0] != stamp:
        row = conn.execute("SELECT config_json FROM business_configs WHERE biz_id = ? AND version = ?",
                           (biz_id, stamp[0])).fetchone()
        cached = (stamp, BusinessConfig.model_validate(json.loads(row["config_json"])))
        if database:
            _config_cache[(database, biz_id)] = cached
    return stamp[0], cached[1].model_copy(deep=True)     # a copy, so no caller can change the cached one


def find_by_phone_number_id(conn: sqlite3.Connection, phone_number_id: str) -> sqlite3.Row | None:
    """Tenant lookup from the WhatsApp number that received the message. Active businesses only."""
    if not phone_number_id:
        return None
    return conn.execute(
        "SELECT * FROM businesses WHERE phone_number_id = ? AND status = 'active'", (phone_number_id,)
    ).fetchone()


def set_phone_number_id(conn: sqlite3.Connection, biz_id: str, phone_number_id: str) -> None:
    with conn:
        cur = conn.execute("UPDATE businesses SET phone_number_id = ? WHERE biz_id = ?", (phone_number_id, biz_id))
        if cur.rowcount == 0:
            raise ValueError(f"Unknown business: {biz_id}")
