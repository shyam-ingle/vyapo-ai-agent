# Reusing the BKAI Vanika admin panel

Source: the `bk-ai-vanika` repository, a sibling folder of this one. Based on a quick look on 2026-12-03, not a full audit.

> Update 2026-12-04: done for the front end. See [ADMIN_PANEL_DESIGN.md](ADMIN_PANEL_DESIGN.md).

## Finding

The wish was to copy the panel as it is. That will not work on its own:

- `admin-dashboard/` is a plain JavaScript and Vite app; `src/main.js` is about 4,800 lines.
- Its server endpoints are inside Vanika's `app.py` (admin routes start around line 4450).
- Hotel and booking terms appear throughout `main.js`.
- Login uses a password per hotel, a master password and a fallback password.

## Proposal

| Keep | Remove | Rebuild |
|---|---|---|
| Chat list and chat view, send message, media upload, pause bot, lead status and remarks, lead brief, turn traces, notifications | Booking controls, hold status check, booking amount, hotel wording | Server endpoints on the new data model; login |

Bulk campaigns and follow-up controls wait until after the pilot unless the client needs them.

## Endpoints the kept screens call

| Area | Paths |
|---|---|
| Login | `/admin/login`, `/admin/logout` |
| Chats | `/admin/{id}/chats`, `/admin/chat/{session_id}`, `/admin/send`, `/admin/{id}/upload` |
| Sales | `/admin/pause`, `/admin/lead-status`, `/admin/lead-remark`, `/admin/sales-outcome`, `/admin/lead-brief/{session_id}` |
| Traces | `/admin/turn-traces/{session_id}`, `/admin/turn-traces-export/{session_id}` |
| Notifications | `/admin/notifications/*` |

## When copying

- Copy source only: no `.env`, credential files, `dist` or `node_modules`.
- Use individual users with roles and hashed passwords. No shared or fallback password.
- Rename `hotel_id` to `tenant_id`, and check tenant access on the server for every request.
