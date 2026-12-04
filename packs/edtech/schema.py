"""Shape of the edtech values a business supplies under `pack` in its config.

Unknown keys are refused so a typo cannot silently disable a rule. A value the client has not
given yet is null; the pipeline must treat null as "not confirmed" and never fill it in.
"""
from pydantic import BaseModel, ConfigDict, Field, model_validator

RESULTS = ("in_progress", "qualified", "junk")  # the same three the core and the admin panel use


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


class Programme(_Strict):
    id: str
    name: str
    ask: list[str] = Field(min_length=1)
    must_have: list[str] = Field(min_length=1)
    priority: str | None = None
    note: str | None = None


class GermanCourse(_Strict):
    schedule: str
    fees_inr: dict[str, int]
    extra_charges_inr: dict[str, int | str] = {}


class Knowledge(_Strict):
    german_course: GermanCourse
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


class Handover(_Strict):
    human_contact: HumanContact | None = None
    immediately_when: list[str] = Field(min_length=1)
    summary_fields: list[str] = Field(min_length=1)
    tell_lead: str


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
        contact = self.handover.human_contact
        if contact and contact.phone not in self.business.phones:
            raise ValueError("handover.human_contact.phone must be one of the business phones")
        if set(self.results) != set(RESULTS):
            raise ValueError(f"results must be exactly {RESULTS}")
        unknown = set(self.materials.items) - {"nurse", "physiotherapist", "dentist", "civil_engineer", "study",
                                               "vocational_dual", "job_search_visa", "language_course"}
        if unknown:
            raise ValueError(f"materials for unknown programme group: {sorted(unknown)}")
        return self
