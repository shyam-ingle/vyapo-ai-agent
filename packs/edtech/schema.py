"""Shape of the edtech values a business supplies under `pack` in its config.

Unknown keys are refused so a typo cannot silently disable a rule. A value the client has not
given yet is null; the pipeline must treat null as "not confirmed" and never fill it in.
"""
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.statuses import STATUSES
from packs.edtech.understand import TOPICS

RESULTS = STATUSES


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BusinessInfo(_Strict):
    name: str
    also_known_as: list[str] = []
    website: str
    about: str
    since: int
    trust_points: list[str] = []
    office: str
    phones: list[str] = []
    email: str
    office_hours: str


class Agent(_Strict):
    name: str | None = None
    role: str
    disclose_ai: str
    availability: str
    channels: list[str] = []
    language_rule: str
    tone: str
    style: list[str] = []


class Objective(_Strict):
    primary: str
    secondary: list[str] = []
    not_the_job: list[str] = []


class Slot(_Strict):
    ask: str
    kind: str = Field(pattern="^(bool|enum|text|number)$")
    values: list[str] = []
    hint: str | None = None
    implies: dict[str, dict[str, str]] = {}


class Requirement(_Strict):
    slot: str
    any_of: list[str | bool] = Field(min_length=1)
    label: str


class Group(_Strict):
    label: str
    ask: str | None = None


class Suggestion(_Strict):
    services: list[str] = Field(min_length=1)
    say: str | None = None


class IfNotMet(_Strict):
    say: str                            # reassurance, said with the team number
    ask: str | None = None              # the question slot asked next; none means the team follows up at once


class Programme(_Strict):
    id: str
    name: str
    label: str                          # what a lead is told the service is called
    education: str | None = None        # the question slot that checks education; none means anyone
    education_question: str | None = None
    accepts: list[str] = []             # values of the `education` slot that fit this service
    ask: list[str] = Field(min_length=1)            # further question slots, in order
    must_have: list["Requirement"] = Field(min_length=1)
    materials: str                      # which group of materials to share
    group: str | None = None            # variants of one service, chosen by `when`
    when: dict[str, list[str | bool]] = {}
    priority: str | None = None
    variant_of: str | None = None       # a narrower form of another service; a lead on it stays on it
    handover_any_start: bool = False    # hand over once qualified and a call is agreed, whatever the start time
    note: str | None = None
    if_not_met: IfNotMet | None = None   # instead of suggesting from education: reassure, ask, share the number
    facts: dict[str, str] = {}     # approved answers for this programme, by question topic


class GermanCourse(_Strict):
    schedule: str
    fees_inr: dict[str, int]
    extra_charges_inr: dict[str, int | str] = {}


class Knowledge(_Strict):
    german_course: GermanCourse
    ausbildung: str | None = None
    french_course: str | None = None
    next_batch_dates: str | None = None
    other_programme_fees: str | None = None
    journey_time: str
    nurse_salary_gross_per_month: str | None = None
    opportunity_card: str
    student_blocked_account: str
    partner_institutions: list[str] = []


class Materials(_Strict):
    items: dict[str, dict[str, str | None]]
    if_missing: str


class Rule(_Strict):
    rule: str
    action: str


class HumanContact(_Strict):
    phone: str                 # the number the agent gives a lead who needs a person
    share_when: list[str] = Field(min_length=1)
    mention_office_hours: bool = False   # Mindbiz: do not mention office hours when sharing the number
    website: str | None = None  # given together with the number, for more details


class Handover(_Strict):
    human_contact: HumanContact | None = None
    immediately_when: list[str] = Field(min_length=1)
    summary_fields: list[str] = Field(min_length=1)
    tell_lead: str
    paused_reply: str | None = None     # said once to a lead who writes after a handover; then silence


class FollowUp(_Strict):
    when_no_reply: list[str]
    whatsapp_rule: str
    quiet_hours: str


class Guardrails(_Strict):
    never: list[str] = Field(min_length=1)
    always: list[str] = Field(min_length=1)


class EdtechConfig(_Strict):
    business: BusinessInfo
    agent: Agent
    objective: Objective
    conversation_flow: list[str]
    common_questions: list[str]
    programmes: list[Programme] = Field(min_length=1)
    slots: dict[str, Slot]
    service_question: str
    service_options: list[str] = []     # what 1, 2, 3... in service_question stand for
    ad_ids: dict[str, list[str]] = {}        # Click-to-WhatsApp ad IDs that mean this service
    ad_keywords: dict[str, list[str]] = {}   # words in an ad's headline or body that mean this service
    closing_questions: list[str] = Field(min_length=1)
    groups: dict[str, Group] = {}
    suggestions: dict[str, Suggestion] = {}
    knowledge: Knowledge
    materials: Materials
    results: dict[str, Rule]
    opt_out: Rule
    routing_notes: list[str] = []
    handover: Handover
    follow_up: FollowUp
    guardrails: Guardrails
    success_metrics: list[str] = []
    unconfirmed: list[str] = []   # facts the agent must not state until the client confirms them
    open_items: list[str] = []    # what is still missing from the client

    @model_validator(mode="after")
    def _check(self):
        ids = [p.id for p in self.programmes]
        if len(ids) != len(set(ids)):
            raise ValueError("programme ids must be unique")
        parents = {p.variant_of for p in self.programmes if p.variant_of} - set(ids)
        if parents:
            raise ValueError(f"variant_of an unknown programme: {sorted(parents)}")
        topics = {t for p in self.programmes for t in p.facts} - set(TOPICS)
        if topics:
            raise ValueError(f"programme facts for unknown topic: {sorted(topics)}")
        contact = self.handover.human_contact
        if contact and contact.phone not in self.business.phones:
            raise ValueError("handover.human_contact.phone must be one of the business phones")
        if set(self.results) != set(RESULTS):
            raise ValueError(f"results must be exactly {RESULTS}")
        unknown = set(self.materials.items) - {p.materials for p in self.programmes}
        if unknown:
            raise ValueError(f"materials for unknown programme group: {sorted(unknown)}")
        used = {*self.closing_questions, "education", "accept_suggestion"}
        for p in self.programmes:
            used |= {*p.ask, *(r.slot for r in p.must_have), *p.when, *([p.education] if p.education else []), *([p.if_not_met.ask] if p.if_not_met and p.if_not_met.ask else [])}
        if used - set(self.slots):
            raise ValueError(f"questions without a slot definition: {sorted(used - set(self.slots))}")
        services = set(ids) | {p.group for p in self.programmes if p.group}
        wrong = set(self.service_options) - services - set(self.groups) - {"other", "unsure"}
        if wrong:
            raise ValueError(f"service_options for unknown services: {sorted(wrong)}")
        if set(self.ad_keywords) - services - set(self.groups):
            raise ValueError(f"ad_keywords for unknown services: {sorted(set(self.ad_keywords) - services - set(self.groups))}")
        if set(self.ad_ids) - services - set(self.groups):
            raise ValueError(f"ad_ids for unknown services: {sorted(set(self.ad_ids) - services - set(self.groups))}")
        shared = [i for ids in self.ad_ids.values() for i in ids]
        if len(shared) != len(set(shared)):
            raise ValueError("an ad ID can name only one service")
        offered = {s for x in self.suggestions.values() for s in x.services}
        if offered - services:
            raise ValueError(f"suggestions for unknown services: {sorted(offered - services)}")
        return self
