# Mindbiz tenant config

Source: the client's `mindbiz-agent-config` document (Markdown and YAML), 2026-12-04. Built into `config/businesses/mindbiz.json`. Load with `python -m core.cli set-config --biz-id mindbiz --config config/businesses/mindbiz.json`. No secrets in the file: WhatsApp secrets are named by environment variable (`WA_APP_SECRET_MINDBIZ`, `WA_TOKEN_MINDBIZ`).

## How it is organised

| Part | Holds |
|---|---|
| Core keys | `languages`, `whatsapp` (secret names), `meta` (empty until we have the IDs), `web` (chat page display values) |
| `pack` | Everything edtech: business facts, agent, objective, flow, questions, programmes, knowledge, materials, categories, handover, follow-up, guardrails, metrics |
| `pack.unconfirmed` | Facts the agent must not state until Mindbiz confirms (500+ proof, nurse salary, both call-time promises). Phase 2's Check step reads this |
| `pack.open_items` | What is still missing from the client |

The core does not read `pack`. The edtech pack checks it (`packs/edtech/schema.py`): unknown keys, duplicate programme ids, a missing category or a wrong type is refused when the config is saved.

## Rules followed while converting

- Every `TODO` became `null`. Nothing was filled in. Examples: agent name, French course, next batch dates, other fees, every brochure and webinar link except the German fee sheet.
- Two lists in the source were restructured only to give them a place: materials (`items` and `if_missing`) and category routing notes (`routing_notes`).
- The nurse salary keeps the website figures. The conflicting figure from a live ad is recorded under `open_items`.
- Display name in the panel header and chat page stays "Mindbiz" (short). The full name is in `pack.business.name`.
- `web.welcome_message` is a draft written here, because the source has no web text and the agent must say it is an AI assistant in the first message. Mindbiz should approve it. No quick-option chips and no call button until the client chooses them.

## Physiotherapy facts (2026-12-05)

`pack.programmes[physiotherapist].facts` holds approved answers by question topic, taken from the client's webinar ad. The registration link and date go in `pack.materials.items.physiotherapist` (`webinar_link`, `webinar_date`); both are empty, and the date is not yet sent to leads.

## Service flow keys (2026-12-06)

Under `pack`: `slots` (every question and the answers it accepts), `service_question`, `closing_questions`, `groups`, `suggestions` (by education), and on each programme `label`, `education`, `accepts`, `ask`, `must_have`, `materials`, `group`, `when`. See [MINDBIZ_FLOW.md](MINDBIZ_FLOW.md).

## Still missing from Mindbiz

See `pack.open_items` in the config file.

## Decisions on the points that differed (2026-12-04)

1. **Lead categories:** Mindbiz's eight are ignored. We keep our three results: `in_progress`, `qualified`, `junk`. In the config, `results` holds a rule and action for each, taken from Mindbiz's wording: qualified is "meets the programme's must-have items", junk is Mindbiz's junk rule, and everything else, including silence, stays `in_progress`. Dropped with the eight categories: nurture, needs review, not eligible, unresponsive, the two sales call-time promises (2 working hours, 1 working day), and "hot" as a label. The hot rule survives as a handover trigger (meets the must-haves, wants to start within 6 months, agrees to a call). Opt-out is kept as its own rule (`opt_out`), not a category. Summary fields `category` and `category_reason` became `result` and `result_reason`.
2. **Follow-ups:** free messaging window only, no templates. The 3 day and 7 day steps were removed; 2 hours and 22 hours remain, with quiet hours. Follow-up code is not being built now.
3. **Booking:** the agent records the preferred call time and shares the webinar link. Sales books the call.
4. **Channels:** WhatsApp and web chat.

The agent still states German course fees (approved facts). All other fees stay "a counsellor will explain" until Mindbiz sends them.

## Human contact number (2026-12-04)

When the lead's question is not clear, or the lead says they want to talk to a person, the agent gives them +91 98870 20529 (`pack.handover.human_contact`). It must be one of the business phones. The number is shared in the chat; handover in the admin panel still happens as set out in `handover.immediately_when`. The agent does not mention office hours when sharing it (`mention_office_hours: false`, Mindbiz decision).
