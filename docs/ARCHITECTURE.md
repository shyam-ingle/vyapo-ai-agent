# Architecture (version 1)

Proposed design, written 2026-12-03. Nothing is built yet. It draws on lessons from BKAI Vanika (hotels and resorts), which stays a separate project.

## 1. Scope

The agent receives a lead from a Click-to-WhatsApp (CTWA) ad, asks a few questions, qualifies the lead, shares the right link and hands over to a salesperson. Results go to Meta through the Conversions API (CAPI).

**Channels (decided 2026-12-04):** two chat interfaces on the same pipeline: WhatsApp (Meta WABA) and a browser chat page like BKAI Vanika's `/chat/{hotel_id}`, here `/chat/{biz_id}`. A channel is only a way in and out; understanding, memory, decisions, checks, handover and the admin panel are shared.

**Not in version 1:** pricing, availability, booking or payment tools; Instagram or other channels. A second industry pack (`travel`, for The Indian Voyage) was added on 2026-12-07 at the owner's request.

**Design test:** adding another industry needs no change to the core.

## 2. Principle

> **The AI understands and phrases. Code decides. Every reply is checked before it is sent.**

## 3. Flow

Each channel turns its messages into one shape (business, channel, sender ID, name, text) and takes the reply back out. Differences stay in the channel: WhatsApp has the 24 hour window, templates and the ad click ID; web chat has none of these and uses a visitor token instead of a phone number.

```
CTWA ad -> WhatsApp -> Gateway (verify, find tenant, de-duplicate, save ad click ID)
        -> Understand -> Remember -> Decide -> Compose -> Check -> Send
        -> CAPI events, follow-ups, admin panel
```

| Step | Done by | Job |
|---|---|---|
| Understand | AI | Extract answers, questions and signals from the latest message, each with the lead's exact words |
| Remember | Code | Validate and save answers on the lead record |
| Decide | Code | Pick the next question, qualification result, link and handover |
| Compose | AI | Write a short reply using only what Decide approved |
| Check | Code, plus a small AI check on answers to lead questions | Links, figures, one question, no forbidden promise. Retry once, then use a safe template |

- Steps exchange only defined structures. Code never interprets free-form language.
- Understand gets the saved answers, the pending question and the bot's last reply, not earlier lead messages. Drop any extracted entry whose quote is not in the message.
- Decide is pure code and calls nothing outside. It gives Compose approved plain sentences, not just codes.
- Links are inserted by code from tenant config.

**Failures and early exits**

- Every turn is saved and traced, including handovers and errors.
- If Understand fails, send a short fallback. If it fails twice in a row, hand over to sales.
- A request for a person, a complaint or distress goes to handover.

## 4. Agent rules

1. Never promise a visa, admission, job, salary or processing time (set by the edtech pack).
2. State facts only from the tenant's approved facts. Otherwise say it is not confirmed and offer a salesperson.
3. Send only configured links.
4. Never ask for something already known. Limit repeat questions and offer a person.
5. Reply in the lead's language, including mixed languages.
6. Never claim an action that did not happen, such as informing the team.
7. Once a salesperson takes over, stay silent.

## 5. Lead record

| Part | Contents |
|---|---|
| Contact | Phone, name |
| Source | CTWA click ID, ad ID, first message time |
| Answers | Fields defined by the pack |
| Result | `in_progress`, `qualified`, `junk` |
| Sales | Owner, bot paused, remark, outcome |

- Questions, accepted answers, qualification rules and link routing are configuration.
- `junk` follows from the lead's answers against the rules. Silence alone does not make a lead junk.
- A salesperson can change the result.

## 6. Follow-ups

- Sent only inside Meta's free messaging window.
- Stop on reply, opt-out, handover or junk.
- Window rules differ for free-form and template messages. Verify the current Meta rules before fixing the schedule.

## 7. Meta Conversions API

- Only WhatsApp leads are sent. Web chat leads are never sent to Meta (decided 2026-12-04).
- Save the CTWA click ID from the first message. Without it a result cannot be attributed to the ad.
- Send lead status changes. The event name for each status is tenant config. Meta accepts only its own event names for business messaging and has none for junk, so junk sends nothing (checked 2026-12-08).
- Each event has a unique ID, is sent once and is retried on failure.
- Send identifiers, status and value, not chat text.
- Send to the dataset linked to the WhatsApp Business Account. A normal web dataset gets rejected (error subcode 2804132). See `meta-capi-waba-guide.md` in BKAI Vanika.

## 8. Handover

Triggers: request for a person, complaint, repeated failure, question with no approved answer, and lead qualified if the tenant wants it.

The salesperson gets an alert, sees the chat in the admin panel, pauses the bot, replies and sets the outcome. The bot resumes only when the salesperson unpauses it.

## 9. Multi-tenant and multi-industry

| Level | Owns |
|---|---|
| **Core** | WhatsApp, tenancy, memory, pipeline, checks, follow-ups, CAPI, handover, admin, traces |
| **Industry pack** | Lead fields, questions, qualification logic, forbidden claims, templates, test scenarios |
| **Tenant config** | Facts, links, tone, languages, rule values, sales contacts, follow-up schedule, Meta IDs |

- The core never imports a pack by name; packs load by ID.
- A pack is mostly configuration. Add code only where configuration cannot express a rule.
- Add tool interfaces for other industries only when one needs them.

**Security from day one**

- `biz_id` (business id) on every row, as `hotel_id` is in BKAI Vanika. No Postgres row-level security, as in Vanika. All reads and writes go through one `biz_id`-scoped data layer (`core/store.py`), composite foreign keys stop a row pointing at another business, and tests try to cross businesses.
- Identify the business from the verified WhatsApp number, never from message text.
- Verify webhook signatures, de-duplicate message IDs, process one message at a time per conversation, use versioned saves.
- Secrets stay in the environment or a secret store.
- Honour opt-out.

## 10. Storage and stack

| Table | Holds |
|---|---|
| `businesses`, `business_configs` | Business (tenant) and versioned config |
| `users` | Username and hashed password for business logins (`admin`, `sales`), each belonging to one business. The super admin, who reaches every business, is in the environment, not in this table |
| `contacts` | One row per sender and channel: `channel`, `external_id` (WhatsApp number or hash of the web visitor token), `phone`, `name` |
| `conversations`, `messages` | Chat history |
| `leads` | Source, answers, result, sales fields |
| `followups` | Scheduled and sent (Phase 4) |
| `capi_events` | Event, status, retries (Phase 4) |
| `webhook_audit` | Raw webhook payloads for debugging |
| `turn_traces` | Understood data, decision, reply, check result, timings, prompt, config and code versions |

Stack: Python 3.11+, FastAPI, Vite admin panel, one interface to the LLM provider. Database: local SQLite for development, as BKAI Vanika does; Supabase (Postgres) through a direct connection, with the same `biz_id` scoping. `USE_LOCAL_DB` chooses the live one at startup; the two are separate databases.

```
core/        gateway (WhatsApp), web_chat, channels, inbound, tenancy, pipeline, followups, capi, handover, storage
web/         browser chat page
packs/       edtech/, travel/
admin/       copied and cleaned panel
tests/       unit, tenant isolation, scenarios
migrations/
docs/
```

## 11. Testing

- Scenarios per pack, scored per step. Remember and Decide tests need no AI calls.
- Test with held-out messages written by someone other than the builder.
- Run model tests more than once, and have a person read sample replies.
- Fix a fault in the step that owns it, with no keyword patches, and add it as a scenario first.

## 12. Build plan

| Phase | Work | Done when |
|---|---|---|
| 0 | Client's questions, qualification rules, facts, links, forbidden claims | Client agrees |
| 1 | Tenancy, config, storage, WhatsApp webhook, click ID capture, traces | Two test businesses cannot see each other's data (built, see STATUS) |
| 2 | Pipeline and edtech pack | Scenarios pass and a person accepts sample replies |
| 3 | Admin panel and handover | Sales can take over and return a chat |
| 4 | CAPI and follow-ups | Test events appear in Meta; follow-ups stop correctly |
| 5 | Pilot | Targets hold on real leads |

| Measure | Target |
|---|---|
| Forbidden promise or unapproved fact in tests | 0 |
| Wrong link | 0 |
| Requests for a person handed over | 100% |
| Question about a known detail | 0 |
| Answers understood correctly | ≥ 95% |
| 95th percentile reply time | ≤ 8 seconds |
