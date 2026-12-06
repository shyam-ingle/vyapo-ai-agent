# Admin panel (front end copied, back end built)

Decision (2026-12-04): the panel looks and behaves exactly like BKAI Vanika's. The first mockup was dropped. The real Vanika front end is copied into `admin/` and only hotel logic is removed or renamed.

## Login model

One login per business, shared by its whole sales team. One super admin can open every business. No roles inside a business. One `admin` row per business in the `users` table, created by the super admin; the super admin itself is in the environment (`SUPER_ADMIN_USERNAME`, `SUPER_ADMIN_PASSWORD_HASH`), not in the table. Hashed passwords, signed cookie session, no env fallback password.

## What was done to the copied source

Copied: `index.html`, `src/` (`main.js`, `style.css`, motion and pull-to-refresh files), `public/` (PWA icons, manifest, service worker), Vite and Tailwind config. Not copied: `.env`, `dist`, `node_modules`. No credentials were found in the source.

| Change | Detail |
|---|---|
| Branding | Vanika to Vyapo; Hotel to Business; Guest to Lead |
| Statuses | `in_progress`, `qualified`, `junk` (chips, filter, lead sheet, status sheet, dashboard cards, colours) |
| Removed | Campaigns (broadcast) view, Controls view (follow-up, booking, lead alerts), booking amount modal, booking logic, the other client's hard-coded switcher list. About 1,100 lines of `main.js` |
| Business switcher | Kept for the super admin only (`GET /admin/businesses`); a normal user sees their business name from `GET /admin/me` |
| Call outcome select | Kept. Values are placeholders (`no_response`, `callback_requested`, `not_interested`) until the client gives its list |
| Paths | `/admin/{user}/chats` is now `/admin/chats`, `/admin/{user}/upload` is now `/admin/upload`. The business comes from the login, never from the path. The super admin adds `?biz_id=` |
| Bug fixed | Vanika calls `clearReplyState()` after sending, but never defines it. Defined here |

Unchanged on purpose: layout, styles, gestures, PWA, notifications code, turn trace modal, lead brief.

## API (built in `core/admin_api.py`)

Response shapes follow Vanika's so `main.js` needs few changes. `session_id` is `<biz_id>:wa_<number>` or `<biz_id>:web_<id>`, as in Vanika. The server checks it against the logged-in user on every request.

| Path | Returns or does |
|---|---|
| `POST /admin/login`, `POST /admin/logout` | Sets or clears the session cookie |
| `GET /admin/me` | `{biz_id, biz_name}` |
| `GET /admin/businesses` | Super admin only, else 403. `[{id, name}]` |
| `GET /admin/chats?limit&offset[&biz_id]` | `[{session_id, guest_name, last_message, last_updated, lead_status, ai_paused, source, remark, sales_outcome}]` |
| `GET /admin/chat/{id}?limit&offset` | `{history:[{role, content, created_at}], has_more, ai_paused, lead_status, remark, ...}` |
| `POST /admin/send`, `POST /admin/upload` | Send a message or an image |
| `POST /admin/pause`, `/admin/lead-status`, `/admin/lead-remark`, `/admin/sales-outcome` | Sales actions, with versioned lead save |
| `GET /admin/lead-brief/{id}`, `GET /admin/turn-traces/{id}`, `GET /admin/turn-traces-export/{id}` | Brief and traces |
| `/admin/notifications/*` | Not built. After the pilot unless the client wants push |

Send rules: the bot must be paused first (409 `BOT_ACTIVE`), and more than 24 hours after the lead's last message gives 409 `WHATSAPP_24H_WINDOW_CLOSED`. Image upload and image sending return 501 for now.

`lead_status` in the JSON maps to `leads.result`. The server checks the business on every request.

## Run the front end

`cd admin && npm install && npx vite build`. For development `npx vite` proxies `/admin` to `localhost:8000`. Checked in a browser against the real back end: login, inbox, chat, pause, send (with a fake sender), status change and lead sheet. No script errors.

## Still open

- Call outcome values and the client's lead brief wording (client input).
- Notifications: push, email or WhatsApp.
- A few internals still carry hotel names (variable names, `hotel_id` in the notification code). Not visible; rename when the notification endpoints are built.
