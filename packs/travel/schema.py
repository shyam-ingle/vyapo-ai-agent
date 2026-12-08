"""Shape of the travel values a business supplies under `pack` in its config.

Unknown keys are refused so a typo cannot silently disable a rule. A value the client has not
given yet is null; the pipeline treats null as "not confirmed" and never fills it in.
"""
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

RESULTS = ("in_progress", "qualified", "junk")      # the same three the core and the admin panel use
TOPICS = ("price", "itinerary", "dates", "best_time", "safari", "stay", "transport", "sighting", "inclusions",
          "about", "contact", "other")
UNSURE = "unsure"      # wants a tour but has not chosen one
OTHER = "other"        # a destination we do not list; recorded and passed to the team


def phone_ok(v: str | None) -> str | None:
    """A number given to leads must be complete: at least 10 digits."""
    if v is not None and len(re.sub(r"\D", "", v)) < 10:
        raise ValueError(f"phone number looks incomplete: {v!r}")
    return v


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BusinessInfo(_Strict):
    name: str
    short_name: str
    about: str
    trust_points: list[str] = []
    website: str | None = None
    phones: list[str] = []
    email: str | None = None
    office: str | None = None
    office_hours: str | None = None

    _phones = field_validator("phones")(lambda cls, v: [phone_ok(x) for x in v])


class Agent(_Strict):
    name: str | None = None
    role: str
    disclose_ai: str
    channels: list[str] = []
    language_rule: str
    tone: str
    style: list[str] = []


class Slot(_Strict):
    ask: str
    kind: str = Field(pattern="^(bool|enum|text|number)$")
    values: list[str] = []
    hint: str | None = None


class Package(_Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: str                              # for the model: what this tour is
    label: str                             # what the lead is told the tour is called
    ad_ids: list[str] = []                 # Meta ad IDs that promote this tour; a lead from one starts here
    ad_keywords: list[str] = []            # words in an ad's headline or body that mean this tour
    facts: dict[str, str | None] = {}      # approved answers by question topic; null = not given yet
    materials: dict[str, str | None] = {}  # links shared once the lead qualifies; null = not given yet
    sales_phone: str | None = None         # the number a lead for this tour is given; null = the business number

    _phone = field_validator("sales_phone")(lambda cls, v: phone_ok(v))


class HumanContact(_Strict):
    phone: str | None = None               # the default number for a lead who needs a person; null = none yet
    share_when: list[str] = Field(min_length=1)
    mention_office_hours: bool = False

    _phone = field_validator("phone")(lambda cls, v: phone_ok(v))


class Handover(_Strict):
    human_contact: HumanContact
    immediately_when: list[str] = Field(min_length=1)
    summary_fields: list[str] = Field(min_length=1)
    tell_lead: str
    paused_reply: str | None = None        # said once to a lead who writes after a handover; then silence


class Rule(_Strict):
    rule: str
    action: str


class FollowUp(_Strict):
    when_no_reply: list[str] = []
    whatsapp_rule: str
    quiet_hours: str


class Guardrails(_Strict):
    never: list[str] = Field(min_length=1)
    always: list[str] = Field(min_length=1)


class TravelConfig(_Strict):
    business: BusinessInfo
    agent: Agent
    objective: str
    packages: list[Package] = Field(min_length=1)
    package_question: str                  # numbered list; option N is package_options[N-1]
    package_options: list[str] = Field(min_length=1)
    slots: dict[str, Slot]
    questions: list[str] = Field(min_length=1)        # trip questions, in order, asked once a tour is chosen
    must_have: list[str] = Field(min_length=1)        # answers that make the lead qualified
    closing_questions: list[str] = Field(min_length=1)
    general_facts: dict[str, str | None] = {}         # approved answers for any tour, by topic
    materials_if_missing: str
    results: dict[str, Rule]
    opt_out: Rule
    handover: Handover
    follow_up: FollowUp
    guardrails: Guardrails
    unconfirmed: list[str] = []            # facts the agent must not state until the client confirms them
    open_items: list[str] = []             # what is still missing from the client

    @model_validator(mode="after")
    def _check(self):
        ids = [p.id for p in self.packages]
        if len(ids) != len(set(ids)) or {UNSURE, OTHER} & set(ids):
            raise ValueError(f"package ids must be unique and not {UNSURE!r} or {OTHER!r}")
        ads = [a for p in self.packages for a in p.ad_ids]
        if len(ads) != len(set(ads)):
            raise ValueError("an ad ID can promote only one package")
        bad = set(self.package_options) - set(ids) - {UNSURE, OTHER}
        if bad:
            raise ValueError(f"package_options for unknown packages: {sorted(bad)}")
        for n in range(1, len(self.package_options) + 1):
            if not re.search(rf"^{n}\)", self.package_question, re.M):
                raise ValueError(f"package_question has no line starting '{n})'")
        topics = {t for p in self.packages for t in p.facts} | set(self.general_facts)
        if topics - set(TOPICS):
            raise ValueError(f"facts for unknown topic: {sorted(topics - set(TOPICS))}")
        used = {*self.questions, *self.must_have, *self.closing_questions, "destination"}
        if used - set(self.slots):
            raise ValueError(f"questions without a slot definition: {sorted(used - set(self.slots))}")
        if set(self.must_have) - set(self.questions):
            raise ValueError("every must_have must be one of the questions")
        two = [k for k, v in self.slots.items() if v.ask.count("?") > 1]
        if two:     # the reply check refuses more than one question, so such a question could never be sent
            raise ValueError(f"questions with more than one '?': {sorted(two)}")
        if set(self.results) != set(RESULTS):
            raise ValueError(f"results must be exactly {RESULTS}")
        return self
