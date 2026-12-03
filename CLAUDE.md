# Working in this repository

Multi-tenant, multi-industry WhatsApp lead agent platform. First client: edtech (study and work in Germany and Europe).

## Read first

1. [docs/STATUS.md](docs/STATUS.md): where we are and what is next
2. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the design
3. [docs/EDTECH_CLIENT.md](docs/EDTECH_CLIENT.md): the first client
4. [docs/ADMIN_PANEL_REUSE.md](docs/ADMIN_PANEL_REUSE.md): before touching the admin panel

## Rules

- Keep version 1 simple. Do not add what the first client does not need.
- Keep it multi-tenant and multi-industry: no industry knowledge in the core, no tenant knowledge in a pack.
- If code and the documents disagree, raise it.
- No git commit or push unless asked.
- Ask before any paid model run, stating the reason and call count.
- No live tests against a client's systems, including Meta, without permission. Never print secrets.
- Change expected test answers only with the product owner's approval.
- No code is copied from BKAI Vanika without removing hotel logic and credentials.
- Update `docs/STATUS.md` when a decision is made or a phase moves.
