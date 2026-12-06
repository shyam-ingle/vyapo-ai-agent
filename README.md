# AI Lead Agent Platform

WhatsApp lead agents for many businesses in different industries. A lead arrives from a Click-to-WhatsApp ad, the agent qualifies it, shares the right link and hands over to sales. Lead results go back to Meta through the Conversions API.

**Status:** Phase 1 and the admin back end built (tenancy, storage, WhatsApp webhook, admin panel API). See STATUS.

| Document | Contents |
|---|---|
| [docs/STATUS.md](docs/STATUS.md) | Decisions, open items, next step |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Design and build plan |
| [docs/EDTECH_CLIENT.md](docs/EDTECH_CLIENT.md) | First client and what we need from them |
| [docs/ADMIN_PANEL_REUSE.md](docs/ADMIN_PANEL_REUSE.md) | Reusing the BKAI Vanika admin panel |

## Run locally

```bash
python3 app.py
```

Chat: http://127.0.0.1:8000/chat/mindbiz. Admin: http://127.0.0.1:8000/admin/. It uses the project's `.venv`, so nothing needs activating.
