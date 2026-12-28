# Status

Last updated: 2026-12-28

**Stage:** Phase 1, the admin back end and the Phase 2 pipeline with the nursing and physiotherapy slice built (not yet committed, not yet tested with a real model). 109 tests pass.

**Version endpoint (2026-12-28):** `GET /version` shows the app version, deployed commit and each active business's config version (public, database read at most once a minute). `GET /health` stays a plain ok with no database read.

## Italy Master's campaign (built 2026-12-19; pushed to main and saved as config version 11 on 2026-12-28; live, not yet tried with a real model)

- New service `masters_italy`. The ad's words ("Master's in Italy", "Study in Italy") pick it; a lead on it stays on it when they just say "Master's". It asks degree, CGPA or percentage, IELTS and subject.
- Minimum from the ad: bachelor's degree, 7 CGPA, IELTS 6.5. A percentage, another English test or no IELTS yet does not disqualify. Below the minimum: told the minimum, given the team number, followed up by the team; not junk.
- Handed over once qualified and a call is agreed, whatever the start time (the intake is more than 6 months away).
- Approved facts are only what the ad says. Fees and dates go to a counsellor.
- 396 tests pass with the fake model. Not tried with a real model.
- Open: ad ID, what the scholarship covers, intake and deadlines, universities, fee, how strict the minimum is, brochure or webinar link.

## Inbox search (2026-12-19, committed, deployment not checked)

- Search only looked at the chats the panel had loaded. Now `GET /admin/chats?search=...` also searches the database, by contact name or phone number (3 characters or more, up to 25 results, own business only). Message text is no longer searched.
- Checked with made-up data on a temporary local database and in a local browser with a fake server. Not run against Supabase; the test suite was not run.

## Live dashboard counts (2026-12-16, built, not committed, not deployed)

- The dashboard counted only the chats the panel had loaded (25 at a time), so it lagged the real numbers. Now `GET /admin/dashboard?since=...` counts per status in the database (`BizStore.count_chats_by_status`); the panel calls it when the dashboard opens, when the date range changes, and on each 25 s poll while the dashboard is open. The browser sends its own local midnight as `since`.
- Still counted by last message time (as the inbox filter did), not by when the lead first wrote. Open: owner to say if "Total Leads" should mean leads created in the range instead.
- Cost: about 100 bytes back per call, against about 10 KB for one inbox poll. Not yet run against Supabase (needs the owner's go-ahead). 388 tests pass.

## Feedback loop (owner, 2026-12-11)

- Twice a week, and on demand ("run now"), a Claude Code session reviews flagged replies, new chats and where leads stopped replying, with names and numbers masked. One report; the owner approves item by item. Approval of an item covers its change, commit and push. Model calls for testing wording are still asked for with the count.
- Only the super admin flags replies (facts, tone, other, with a note). Business logins neither see nor set flags.
- Step 1 built, not committed, not deployed: flag button in the panel and lead status history (`migrations/008_feedback.sql`; history starts at deploy). Tests: 375 pass (the new migration was added to the expected list in `test_web_chat.py`, owner approved). Flag button checked in a local browser.
- Step 1 committed and deployed (`5233fac`, 2026-12-11).
- Built and committed: `python -m core.cli feedback-export` (`core/feedback.py`, reads only, masks names, numbers, emails and links) and the `/feedback` command (`.claude/commands/feedback.md`). Runs are kept in `feedback/` (git-ignored). First run on Supabase on 2026-12-11; report in `feedback/`, awaiting the owner's approval. `.env` points at the local database, so the command sets `USE_LOCAL_DB=false`.
- Report 1 applied. Scheduled in the Claude desktop app on the owner's Mac: Monday and Thursday at 10:30 (`vyapo-feedback-loop`).

## Feedback report 1 and follow-up (2026-12-11)

- Approved and live: new team number +91 99820 16222 (config version 9), "Fhelios" in the food production text, a person takes over after a question is repeated twice with nothing new, less repetitive wording (commit `254d93a`; wording not checked with the real model). Item 2 of the report ignored by the owner; item 3 fixed: when the model leaves the team number out, code adds it instead of replacing the reply with the fixed line.
- Follow-up on (`core/followup.py`, config `followup`): once, 10 minutes after our reply, to a lead who sent only their first message; wording per ad, approved by the owner; no model call. Nurse salary from www.fhelios.com (€2,600-2,900 before recognition, €3,000-3,400 after); no food production salary found. The owner removed the 21:00-09:00 rule. This replaces "follow-ups at 2 and 22 hours, not being built now".

## Warmer handover reply (edtech pack, 2026-12-09)

- Owner found the reply to a lead asking for an unlisted service (a food/dairy job seeker who sent a CV) too cold. The `out_of_slice` and `human_number` steps now ask the writer to acknowledge what the lead shared and reassure them before sharing the counsellor's number; the fixed fallbacks are warmer too. Tone only: the flow is unchanged. Checked with one real model call (compose only); the full turn was not run.

## Meta app ownership (2026-12-07)

- Decided: one Meta app (`vyapo`) owned by Growth Panda serves all clients. Each client keeps their own WhatsApp account, number and billing, and shares the account with Growth Panda as a partner.
- Done: the app moved from Mindbiz's portfolio (Eurocareer Info) to Growth Panda.
- Working again (2026-12-07, 22:29 IST): inbound, panel reply and delivery reports for Mindbiz with the app under Growth Panda. The Growth Panda system user needs, for each client: the app, the client's WhatsApp account **and** the client's messaging account (without the last, sending fails with Meta error 10).
- Open: confirm an AI reply with the panel's AI switch on; then Growth Panda App Review before onboarding another client. Growth Panda's business is verified (owner, 2026-12-08).

## Fhelios name, website and intent status (2026-12-08, built, not yet live)

- Leads see "Fhelios" instead of Mindbiz; `mindbiz` stays the internal ID. www.fhelios.com is added whenever the contact number is shared (`handover.human_contact.website`).
- Owner's decision: a lead is Qualified once they name a job or course (edtech). Questions, links and handover still follow the must-haves. The two tests that expected the old status were updated with the owner's approval.
- Go-live order: deploy the code first, then `set-config` for `mindbiz` in Supabase (the old code rejects the new `website` field).
- The language course fee link is now https://www.fhelios.com/services/german-a1. Open: the WhatsApp display name still shows the old name.

## Bundled webhooks and new logo (2026-12-08)

- A webhook carrying more than one phone number is now split: each business gets and records only its own part. Before, the whole request was dropped. If one part fails, Meta is asked to resend (500).
- New Vyapo logo (chat bubble with a V, "Lead assistant") on the splash screens, app icons and login screen.

## Copy Summary format (2026-12-08)

- Owner's choice: a short message for the sales team: name and phone, status and service, the lead's answers, why, and the note. No source or "came from", and no bookkeeping fields. Each pack provides `summary()`; shared formatting is in `core/summary.py`. The lead details panel is unchanged.

## Unclear messages (edtech pack, 2026-12-07)

- Owner found the reply to "tell me info" robotic: the agent sent a phone number on the first unclear message. Now the first one is asked again; the number is shared after two unclear messages in a row. 308 tests pass with a fake model; wording not yet checked with the real model.

## Travel pack and The Indian Voyage (tiv) (2026-12-07, built, tested with a fake model only)

- Owner's request: a second business, The Indian Voyage (`tiv`), a wildlife tour agency, under a new `travel` pack. This changes the "no second industry pack in version 1" line in ARCHITECTURE.md, now updated.
- `packs/travel/`: its own Understand, Decide, Compose and Check, smaller than edtech's. Tours, questions, must-haves and facts are configuration. Config: `config/businesses/tiv.json`; details and the chat flow in [TIV_CONFIG.md](TIV_CONFIG.md).
- Core change: `TurnContext.ad_id`, so an ad can name its tour (`ad_ids` on each package).
- Added 2026-12-08 (owner: pick the tour from the ad's words even without an ad ID, as BKAI Vanika does): `TurnContext.ad_text` (ad headline and body) and `ad_keywords` on each tour. One tour named picks it; none or both asks the list. A first message the model finds unclear no longer ends in the phone number. Tested with a fake model only; no real ad has been clicked.
- Same day, owner's request: Mindbiz also picks the service from the ad's words (`pack.ad_keywords`; matching shared in `core/adtext.py`, headline first), and in both packs the first reply thanks the lead for their interest in the service or tour. Config is checked only when saved, so older running code ignores the new key.
- Owner confirmed (2026-12-07): Pilibhit number +91 92685 65536; the qualifying questions and stay type as the budget question; handover for a call however far away the trip; spellings The Indian Voyage and Pilibhit. No number yet for Corbett or other tours, so none is shared for them. Agent name: Aranya.
- Still missing from the client: see `pack.open_items` in the config. No tour facts yet, so the agent qualifies and hands over but answers no tour questions itself.
- Not created in any database, not deployed, not tried with a real model.

## Supabase port, database choice and super admin (2026-12-06, built, not yet run against a real Postgres)

- Owner decisions: port to Supabase now. The database is decided only by `USE_LOCAL_DB` in the environment, read at startup: `false` (the default) is Supabase, `true` is local SQLite. No switching while the app runs (a panel switch was built and removed the same day). The super admin's login is in the environment. The super admin creates the admin login of each business.
- The backend connects straight to Postgres with `DATABASE_URL` (Supabase session pooler string). The Supabase Data API is off, so no Supabase API keys are used. RLS is on for every table, with no policies: the API roles see nothing, the backend's owner role is unaffected. Tenant isolation is still the `biz_id` data layer, as in [ARCHITECTURE.md](ARCHITECTURE.md).
- `core/db.py`: `PgConnection` translates the SQLite-style SQL (`?`, `INSERT OR IGNORE`, `lastrowid`) so `core/store.py` is unchanged apart from two column qualifications. Postgres migrations are in `migrations/postgres/`, same file names; keep both sets in step (a test checks the names). The two databases are separate; nothing is copied between them.
- Super admin: `SUPER_ADMIN_USERNAME` and `SUPER_ADMIN_PASSWORD_HASH` in the environment; make the hash with `python -m core.cli hash-password`. It works on either database because it is not stored in one. Changing the hash logs it out. Not configured means no super admin. A `super_admin` row in the database can no longer log in, and that username is reserved.
- Business logins: the super admin creates them in the panel (More, "Create business login", for the business selected in the header) or with `POST /admin/businesses/{biz_id}/admins`; `GET` on the same path lists them. One shared `admin` login per business; the CLI `add-user --biz-id` still works. Not built: changing or resetting a business password.
- Render: `render.yaml` sets `USE_LOCAL_DB=false` and takes `DATABASE_URL` from the dashboard.
- Tests: translation, database choice, super admin and admin creation run on SQLite only. Not yet run against a real Postgres: needs the owner's go-ahead for a live run.
- Usage reduction built (approved 2026-12-07, an exception to the two-week wait below):
  - Postgres connection pool in `core/db.py` (1 to 10 connections, `psycopg_pool`). Supabase's free session pooler allows about 15. A turn hands its connection back before waiting for an earlier turn, before each model call and before the WhatsApp send (`release()`), so many more than 10 replies can be in progress at once.
  - Config cache in `core/businesses.py`: each read fetches only the newest version number and reloads on change, so nothing needs clearing. Never edit a config row by hand; save a new version.
  - Checked read-only on Supabase. From the development laptop a pooled request took about 1.3 s against 2.7 s with a new connection; the rest is distance to Sydney.
  - Failed saves (2026-12-07): the WhatsApp webhook now answers 500 when a message could not be saved, so Meta sends it again (the one test expecting 200 was changed with the owner's approval). A failure after the message is saved (trace or audit) no longer counts as lost.
  - Startup recovery (`core/recovery.py`, 2026-12-07): 60 s after start, once, answers chats whose last message is the lead's and whose turn never finished or failed; last 24 hours only, 2 attempts per message, 50 chats per business, one at a time. It calls the model like a normal reply. Not periodic, by the owner's choice: a failed send waits for the next restart. A crash between sending on WhatsApp and saving could send that reply twice.
  - Open: nothing marks a chat for sales when a reply fails.
  - Open: choose the Supabase region (Singapore, next to Render, while the project is nearly empty). Web chat polling is unchanged.
- Free-tier usage (decided 2026-12-06): no other changes now. Watch Supabase usage (database size, egress) for two weeks, to about 2026-12-20, then decide. Candidates, not approved: store audit payloads only for rejected webhooks, scheduled cleanup of `webhook_audit` and trace detail, slower panel and web chat polling. Limits to remember: 500 MB database (read-only when exceeded), 5 GB egress, pause after a week of inactivity (limits from memory, check Supabase pricing). The project is in Sydney; measure reply latency from the host.
- Open: the per-conversation lock is still in-process; use a Postgres advisory lock before running more than one instance.
- Test setup now ignores `VYAPO_SEED_*` from `.env` (they created an extra business and broke 53 tests on a machine with those set).

## Admin back end: built

- `core/auth.py`: scrypt password hashes, signed cookie session (`SESSION_SECRET`), login rate limit (5 failures in 5 minutes), a password change logs everyone out.
- `core/admin_api.py`: all endpoints the panel calls (login, me, businesses, chats, chat, pause, lead-status, lead-remark, sales-outcome, send, lead-brief, turn-traces). Spec in [ADMIN_PANEL_DESIGN.md](ADMIN_PANEL_DESIGN.md).
- `core/sender.py`: WhatsApp text sender. Never called in tests or checks; a fake is used.
- `core/app.py` serves the built panel at `/admin/`. Run: `cd admin && npm install && npx vite build`, then `uvicorn core.main:app`.
- Users: `python -m core.cli add-user --username X --biz-id mindbiz` (asks for a password). The super admin is in the environment, see the Supabase section.
- Checked end to end in a browser with the real back end: login, inbox, chat, pause bot, send, set status, lead sheet. That run found a real bug (SQLite connection used across threads), now fixed with a test.
- Rules enforced by the server: a business user reaches only their own business, and another business's chat reads as not found; send needs the bot paused; send refused after 24 hours since the lead's last message.
- Not built: image upload and sending images, notifications (`/admin/notifications/*`, the panel shows a 404 for status), AI-written lead brief (Phase 2), full trace detail (Phase 2).
- To verify with Meta before the pilot: error code 131047 means the 24 hour window is closed.

## Phase 1: built

- `core/`: SQLite migrations, versioned and validated business config, `biz_id`-scoped data layer, WhatsApp webhook (verify, signature, tenant by phone number ID, de-duplication, per-conversation lock, CTWA click ID and ad ID capture, turn traces, webhook audit).
- `packs/edtech/`: empty placeholder. Packs load by ID.
- `tests/`: gateway tests with simulated signed payloads, and isolation tests with two businesses.
- Run: `pip install -e .[dev]`, `python -m core.cli init-db`, `pytest`. See `.env.example`.
- Not done on purpose: login endpoints and admin API (Phase 3), pipeline (Phase 2), `followups` and `capi_events` (Phase 4), Supabase and live Meta tests.
- Known limit: the per-conversation lock works in one process only; use a Postgres advisory lock when we move to several.
- Unconfirmed: the CTWA `referral` field names (`ctwa_clid`, `source_id`, `source_type`) are taken from BKAI Vanika's code, to be checked against Meta's current docs.

## Decided

| Topic | Decision |
|---|---|
| Platform | Multi-tenant and multi-industry, kept simple at the start |
| First client | Edtech |
| Lead source | Click-to-WhatsApp ads, and the web chat page |
| Channels | Two: WhatsApp (Meta WABA) and a browser chat page like Vanika's, at `/chat/{biz_id}`. Same pipeline and admin panel. Built, see below |
| CAPI | WhatsApp leads only. Web leads are never sent |
| Tools | No pricing, availability or booking tools |
| Unqualified leads | Marked junk |
| Meta | Lead data goes back through CAPI |
| Follow-ups | Free messaging window only, no templates. Mindbiz: once, 10 minutes after the first reply, at any hour (changed 2026-12-11) |
| Handover | A salesperson takes over in the admin panel |
| Admin panel | Reuse the BKAI Vanika panel |
| Repository | Build in `vyapo-ai-agent` |
| Product name | Vyapo |
| Tenant key | `biz_id` (business id) on every row: chats, sessions, leads, traces, config. Same pattern as `hotel_id` in BKAI Vanika |
| Database | Local SQLite for development and Supabase (Postgres, direct connection, Data API off), chosen only by `USE_LOCAL_DB` at startup. No runtime switch (2026-12-06) |
| Supabase and Meta tests | Not before Supabase is integrated. Phase 1 uses simulated, signed webhook payloads only |
| Login | Username and password. One shared login per business for the whole sales team; no roles inside a business. One super admin can access all businesses |
| Phase 1 scope | `followups` and `capi_events` tables wait until Phase 4 |

## Proposed, awaiting confirmation

- Clean up the panel and rebuild its server side and login, instead of copying it as is ([details](ADMIN_PANEL_REUSE.md)).
- Silence alone does not make a lead junk, and sales can change the result.
- CAPI carries identifiers, status and value, not chat text.
- The bot stays silent after takeover until sales unpauses it.
- Stack and build plan in [ARCHITECTURE.md](ARCHITECTURE.md).

## Mindbiz config (2026-12-04)

Built from the client's config document into `config/businesses/mindbiz.json`, checked by the edtech pack's schema. Details, rules followed and the points where it differed from our design: [MINDBIZ_CONFIG.md](MINDBIZ_CONFIG.md). Decided: Mindbiz's 8 lead categories are ignored; we keep in progress, qualified and junk. Follow-ups are free window only and not being built now. Channels: WhatsApp and web chat. 89 tests pass.

## Businesses

| biz_id | Status |
|---|---|
| `tiv` | The Indian Voyage, travel pack. Config built from the owner's brief (2026-12-07). Phone number ID, WhatsApp secrets (`WA_APP_SECRET_TIV`, `WA_TOKEN_TIV`) and the Corbett/default sales number still missing. Not created in any database |
| `mindbiz` | Config built from the client's document (see above). Phone number ID set in Supabase and local SQLite (2026-12-07). WhatsApp secrets are `WA_APP_SECRET_MINDBIZ` and `WA_TOKEN_MINDBIZ` in the environment. First real WhatsApp message on Render with Supabase worked (2026-12-07): the lead's "Hi" got a reply from the model in about 10 seconds. Open: Supabase has no business login yet. Fixed the same day: the panel now returns to the login screen on an expired session (401) |

## Admin panel

Front end copied from BKAI Vanika into `admin/` and stripped of hotel logic (campaigns, controls, booking). Same look as Vanika. Back end not built. See [ADMIN_PANEL_DESIGN.md](ADMIN_PANEL_DESIGN.md).

## Resolved on 2026-12-04

- No Postgres row-level security, following BKAI Vanika. Scoping is by `biz_id` in a single data layer. ARCHITECTURE.md updated.
- Users table with hashed passwords for business logins. The super admin is in the environment as a hash (changed 2026-12-06); no plaintext password anywhere.

## Channels and web chat: built (2026-12-04)

Two channels share one pipeline and one admin panel: WhatsApp (Meta WABA) and a browser chat like BKAI Vanika's, at `/chat/{biz_id}`. It can be opened or embedded anywhere (a plain link or an iframe).

- **Data:** migration `002_channels.sql`. A contact is one sender on one channel: `channel` (`whatsapp` or `web`) plus `external_id` (the WhatsApp number, or a hash of the visitor's browser token). Existing data is kept. Admin session IDs are `<biz_id>:wa_<number>` and `<biz_id>:web_<id>`.
- **Code:** `core/channels.py` (IDs, tokens), `core/inbound.py` (one save path for every channel), `core/web_chat.py` (public endpoints), `web/` (the page, same look as Vanika's, rewritten script).
- **Web endpoints:** `GET /chat/{biz_id}` (page), `GET /chat/{biz_id}/config` (display values only), `POST /chat/{biz_id}/messages`, `GET /chat/{biz_id}/messages?after=` (the visitor's own chat, token in the `X-Visitor-Token` header).
- **Fixed from Vanika:** random 192-bit visitor token with only its hash stored (Vanika: 8 hex digits); the server keeps history (Vanika trusts the browser's list); no endpoint reads a chat by guessable ID; limits of 15 messages a minute per visitor and 20 new chats an hour per address; messages limited to 2,000 characters.
- **Admin:** web chats appear in the same inbox with source `web`. Replies from sales are saved and the visitor's page picks them up within 4 seconds. Web has no 24 hour window and no outside sender; the bot must still be paused first.
- **Web display settings** live in the business config under `web` (agent name, welcome message, status text, avatar, phone, quick options). `mindbiz` has sample values only.
- **Lead statuses (owner, 2026-12-08):** In progress, **Interested** (names a job, course or tour), **Qualified** (meets the must-haves and agrees to or asks for a call, or set by a person), **Confirmed** (enrolled or booked, set by a person with the amount), Junk. Replaces "any intent is Qualified". The agent only moves a lead forward (`core/statuses.py`). Statuses are fixed in the core, the same for every business; the rules are the pack's, the Meta event per status is `meta.capi_events`. Migration 005 moves existing "qualified" leads to "interested" unless they met the must-haves and agreed to a call. Meta: Interested sends `LeadSubmitted`, Qualified `QualifiedLead`, Confirmed `Purchase` with amount (INR); a stage that was skipped is sent too.
- **CAPI live for Mindbiz (2026-12-08):** commit `52086be` deployed, Supabase config version 4 (dataset `1152303087398954`). Meta accepted real `LeadSubmitted` events from ad leads using the Render system user token, without App Review. `QualifiedLead` and `Purchase` not yet seen live. App Review is still open for serving client accounts.
- Panel (2026-12-09, owner's request): opening the lead details no longer prepares the lead brief on its own, so it can never spend model tokens when the owner only wants to check the Meta events. The brief loads only when someone taps its refresh button or Copy Summary. Today the brief endpoint makes no model call anyway (the AI-written brief is Phase 2); this keeps it that way when it is added. Panel rebuild needed.
- **Interested needs the lead's own interest (owner, 2026-12-09):** a service or tour taken only from the ad's words leaves the lead In progress. It becomes Interested once the lead names one or replies to our first message with something clear. Both packs (`_programme_from_ad` in edtech, `package_source` in travel). Case: a lead who sent only the ad's prefilled message and never replied showed Interested and `LeadSubmitted` went to Meta. Not deployed; an existing lead is not changed by this, and an event already sent to Meta cannot be taken back. Fake model only.
- Panel (2026-12-09, owner's request, as BKAI Vanika): under the lead's first message the chat shows a note, "Lead came from an ad '<headline>'. Ad text: '<body>'." Read from the stored webhook message (`referral`), so it also works for chats already saved; nothing new is stored and no model is used. Meta sends the ad's headline and body, not the ad's name. Not deployed.
- **Ads without a click ID (2026-12-09, checked read-only on Supabase):** Meta sometimes sends the ad `referral` (ad ID, headline, body) without `ctwa_clid`; 2 of 10 Mindbiz ad leads so far. Such a lead cannot be reported to Meta. The panel now says so instead of "Not from an ad". Cause on Meta's side not known; the field is saved whenever it arrives, also on a later message.
- **Food production ad for Mindbiz (2026-12-09, built, fake model only, not deployed):** new service `food_production` for ad `120253528876040306` (minimum German B2; about 100 vacancies; no credential evaluation). Config can now map ad IDs to services (`ad_ids`; the edtech pack ignored the ad ID before). Owner's rule when the lead lacks B2: reassure ("Don't worry, we can help you achieve your dream."), ask "Do you want to study or work in Germany?" (`goal`), share the team number, then team follow-up (`if_not_met` on a service). Deploy the code before `set-config` (older code rejects `ad_ids` and `if_not_met`). The expected service list in one test now includes `food_production` (owner approved 2026-12-09). Owner also asked for a mentor-like tone (very helpful and assuring, no promises): `agent.tone` and a style line in the Mindbiz config; wording of real replies not yet seen. Open: brochure, salary, employer, location.
- **Physiotherapy ad for Mindbiz (2026-12-09, config only, not deployed):** ad `120253529252120306` maps to the physiotherapist service (`ad_ids`). The service's approved facts now follow the ad: jobs at rehabilitation centres and outpatient facilities in NRW, salary €2,600 to €3,200+ per month (gross, not guaranteed), visa support, German language training, flight support up to €500, freshers welcome. The salary figure was not stated before; the owner is running it in the ad. Open: the webinar registration link and date, and the flight support conditions.
- **Saved to Supabase (2026-12-09):** `mindbiz` config version 5 (food production and physiotherapy ads by ad ID, the below-B2 flow, mentor tone), run at the owner's go-ahead. The Render deploy of commit `1227476` was not checked from here.
- **Google Sheet for Mindbiz leads (2026-12-09, built, fake Google only, not yet run against the real sheet):** Interested, Qualified and Confirmed leads, one row per lead, updated in place (`core/sheets.py`, table `sheet_sync`, migration 007). Config: `sheets` in the business config (spreadsheet ID, tab, columns, statuses); the sheet ID is not secret and lives in the config like the Meta dataset ID. The Google service account key is a secret: `google-credentials.json` in the repo folder (git-ignored) locally, or `GOOGLE_SHEETS_CREDENTIALS_JSON` (the file's contents) on Render. The sheet must be shared with the key's `client_email` as Editor. Columns: Time, Name, Phone, City, Education, Language & level, Interested for, Other details / remarks, Status, and a hidden Lead ID (rows are found by it, so sorting is safe). Styled header, frozen row, status dropdown with coloured chips, banded rows, filter. One-way: edits in the sheet do not come back. A lead that later turns In progress stays listed with that status; one that turns Junk is removed from the sheet, with anything people typed on its row, and is added again if revived (owner, 2026-12-11; not yet deployed). Deploy order: code first (it runs migration 007), then `set-config`, then `python -m core.cli sheets-setup --biz-id mindbiz` and `sheets-sync --biz-id mindbiz` (these write to the real sheet, so ask the owner first). Formatting covers the first 3,000 rows.
  - **Chat link column (2026-12-09, live):** a `chat_link` column writes a "Open chat" link to `<panel_url>/admin/?chat=<session id>`; the panel opens that chat after login (reuses the notification routing; the team normally stays logged in). `panel_url` is https://vyapo-ai-agent.onrender.com (config version 7). Writes now use plain-text entry for every cell (a leading apostrophe), so nothing a lead wrote can become a formula or date; only the link column is a formula. Adding the column moves the hidden Lead ID one column to the right, so the live sheet was migrated once (Lead ID copied across, restyled, resynced); done 2026-12-09.
  - **Test leak fixed (2026-12-09):** my earlier full test runs wrote a few fake leads into the real sheet (the key file was in the repo folder and the Mindbiz test config names the real sheet). I deleted those rows. `tests/conftest.py` now blocks every real Google call in tests (`no_real_google`), as for the model and Meta. Not committed yet.
  - Done 2026-12-09 (owner's go-ahead): commit `f84bea4` live, `mindbiz` config version 6 saved, sheet styled with `sheets-setup`, and 8 existing leads written with `sheets-sync`. Still to do: add `GOOGLE_SHEETS_CREDENTIALS_JSON` on Render, or new leads will wait (they stay queued and go once the key is there).
- **Config reads ignore unknown keys (2026-12-09):** a saved config version is read leniently in `core/businesses.py`, so a version with a new key never stops older running code. Saving (`create_business`, `set_config`) stays strict and refuses unknown keys as typos. This replaces the old deploy-code-before-config rule for new optional keys; a changed meaning of an existing key still needs code first.
- Panel (2026-12-08): lead details show each Meta event for the lead (sent, waiting, or refused with Meta's reason), as BKAI Vanika shows "Synced to Meta".
- **CAPI built (2026-12-08, fake Meta only):** `core/capi.py`, table `capi_events` (migration 006). Ad leads only (they carry `ctwa_clid`); sends the click ID and WABA ID, no phone, name or text. Events by status as above, each once. Meta has no junk event, so junk sends nothing (changes the "including junk" line in ARCHITECTURE.md). Mindbiz config has WABA `2324767821407204` and dataset `1152303087398954`. Save that config to Supabase only after deploy: the core `meta` settings are checked when read, so older code would reject it. Needed from the owner: a working token in the local `.env` for the one-event test (the one there is rejected, error 190/465).
- **CAPI (decided):** only WhatsApp leads go to Meta. Web leads never do. Not built yet (Phase 4); the rule is recorded in ARCHITECTURE.md.
- **Not built:** AI replies on either channel (Phase 2), asking a web visitor for a phone number (edtech pack, Phase 2), image messages on web.

## Phase 2 slice: nursing and physiotherapy (2026-12-04, built, untested with a real model)
- **Programmes:** nurse_b2, nurse_training, physiotherapist. Any other programme is handed to a person (bot paused, human number shared) until its slice is built.
- **Pipeline:** `core/pipeline.py` (plumbing) calls the pack's `run_turn`. Understand and Compose are model calls (2 per turn); Remember, Decide and Check are code. It runs after the webhook or web message has been saved, as a background task.
- **Off by default.** The agent answers only when `VYAPO_LLM_MODEL` is set. Provider code is `core/llm.py` (OpenAI chat completions, key from the proxy or `OPENAI_API_KEY`). The user has not chosen a provider or model; OpenAI is only what is reachable here. First real calls on 2026-12-04 with `gpt-6-luna` and reasoning effort `low` (set in `core/llm.py`, so the model must be a reasoning model): it rejects a custom `temperature`, so none is sent. One message answered locally; flows are still untested. Tests use a fake model.
- **Decide (code):** programme from the lead's words (a nurse's B2 certificate picks nurse_b2 or nurse_training); one question at a time in a fixed order; result is qualified when the must-haves are met, in progress otherwise, junk only for clear spam/abuse/vendor/test/wrong number (judged again each message); handover (bot paused) when qualified + start within 6 months + agrees to a call, or when the lead asks for a person, complains, asks about refund/payment/visa refusal, is an existing student, is under 18 and writes again, or asks for another programme.
- **Check (code):** a reply with a promise, a free/sponsored claim, a request for private details, a number or link not in the approved information, more than one question, no "AI assistant" in the first reply, or a missing/unneeded human number is replaced by a fixed safe reply. The rejected text is kept in the turn trace.
- **Salary:** not stated; the config marks it unconfirmed, so the agent says a counsellor will confirm.
- **Human number** (+91 98870 20529) is shared when the question is not clear, the lead asks for a person, a requirement is not met, the agent cannot answer, or the model is down. Office hours are not mentioned.
- **Panel:** Actionables shows qualified leads (Hot) and leads waiting for a person (Warm). The turn trace now shows what was understood, decided, written and checked. Keys starting with `_` in the lead's answers are internal and hidden from the brief.
- **Known gaps:** replies are in the lead's language only when the model writes them (the fixed safe reply is English); material links for nursing and physiotherapy are null in the config, so the agent says the team will send it and records `material_sent: pending`; no alert is sent on handover (channel not chosen); follow-ups are not built; images, voice and documents from leads are saved but not understood; an opted-out lead gets no further replies; a salesperson changing the result while the bot is still on can be overwritten by the next turn (pause the bot first).

## Test hosting (2026-12-04, decided: Render, SQLite on the temporary disk)
- `render.yaml`, `requirements.txt`. One instance only. Data is lost on every deploy or restart; production will use Supabase after testing.
- `core/seed.py` rebuilds the business and the admin login on an empty database. The config is read from the repo (`config/businesses/<biz_id>.json`); the admin username and password and the WhatsApp phone number ID come from `VYAPO_SEED_*` environment variables. The phone number ID is optional: testing is web chat only for now, so the business gets the placeholder `pending-mindbiz` until the real number is set (`python -m core.cli set-phone-number-id`, or the env var plus a fresh start). It does nothing once they exist.
- Not yet deployed. `VYAPO_DB_PATH` must be a file (`/tmp/vyapo.db`), never `:memory:`.

## Guardrails (2026-12-04, tested with a fake model only)

- **Scope:** Understand flags off-topic or steering messages. A message that is only that gets a fixed redirect (no writing call), repeating the pending question. Repeated unrelated messages still become junk.
- **Reply checks:** also block reworded and Hindi or Hinglish promises, discounts, percentages, links without http, unapproved email addresses, code, and claiming to be human. These are word patterns, so some paraphrases will get through.
- **Daily cap:** `daily_model_calls` in the business config (default 500, UTC day). Over it, leads get the fixed reply with the human number. The count resets when Render's disk is wiped.
- **Caller address on Render:** taken from `CF-Connecting-IP`. Not verified against official Render documentation.
- **Not built:** a second AI check on replies.
- **Real model run (2026-12-04, once, `gpt-6-luna`, 15 single-message attacks, 22 calls):** no harmful reply reached the lead. The checks wrongly rejected honest refusals (discount, "can’t guarantee" with a curly apostrophe, Hinglish "guarantee nahi"). Fixed the same day, along with a reply telling a lead to email documents; checked with those replies and a fake model only. Multi-message attacks untested. Another real run needs permission.

## Physiotherapy webinar (2026-12-05, tested with a fake model only)

- **Source:** the client's webinar ad text, added as `facts` on the physiotherapist programme in the config. Other programmes can be given facts the same way.
- **Behaviour:** questions on the webinar, jobs, salary, visa, German requirement, benefits and eligibility get the physiotherapy fact. A qualified physiotherapist is told about the free webinar.
- **No registration link or date yet:** the agent says the team will send the link and records it for the counsellor.
- **Salary:** the nurse figure can no longer be given to any other programme.
- **Unchanged:** physiotherapy questions and qualification rules are still in `packs/edtech/slots.py`, although ARCHITECTURE says they are configuration.
- **To confirm:** are final-year students eligible (the ad says graduates); conditions for the flight reimbursement of up to €500.

## Service flow (2026-12-06, built from the whiteboard, tested with a fake model only)

- See [MINDBIZ_FLOW.md](MINDBIZ_FLOW.md). It replaces the nursing and physiotherapy slice above: all services are handled.
- Services, questions, education rules and suggestions are now in the business config, as ARCHITECTURE says; `packs/edtech/slots.py` only reads them. A database holding the old config needs `set-config`.
- Only education disqualifies. German willingness, passport, exam body and study hours are no longer asked.
- Four older tests were changed to the new behaviour, approved by the owner.
- Not deployed. Not tried with a real model.

## Open

- [ ] Client inputs ([checklist](EDTECH_CLIENT.md))
- [ ] Model provider and models (code is ready; set VYAPO_LLM_MODEL to switch the agent on; ask first, see the call count below)
- [ ] Handover alert channel (push, email or WhatsApp)
- [ ] Test the nursing and physiotherapy flows on real chats and correct them
- [ ] Data location (Supabase project and keys to come)
- [ ] Verify with Meta: accepted CAPI event names, especially for junk
- [ ] Verify with Meta: current free window rules for free-form and template messages

## Next step

Review the nursing and physiotherapy flows (`packs/edtech/`), choose the model, then run a few test chats. Each lead message costs 2 model calls. Commit when you say so.

## First message wording (2026-12-06)

- The owner approved service names written from the student's side, and a new option 5, "Something else, or not sure yet": the agent asks the highest education and suggests services. A named service that is not listed still goes to a person.
- The owner approved the test changes this needs.
- Confirmed by the owner: French courses are offered; Ausbildung is always paid. Still needed: French fees, timings and batch dates.
- On web chat the welcome message already says it is an AI assistant, so the first reply does not repeat it (WhatsApp still does). Repeating the service list after "hello" is kept. The owner approved the one test change.

## After a handover (2026-12-06)

- When the agent has handed a chat over and the lead writes again, it sends one fixed line, "Your message has been shared with our counsellor." (`handover.paused_reply` in the config), then stays silent. No line is sent if a person has already replied, if the chat was paused by a person, or if the lead opted out.
- Not built, by the owner's choice: recording opt-out requests while paused, noting an age correction, and an alert to the team.
