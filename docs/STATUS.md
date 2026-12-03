# Status

Last updated: 2026-12-03

**Stage:** design documented. No code yet.

## Decided

| Topic | Decision |
|---|---|
| Platform | Multi-tenant and multi-industry, kept simple at the start |
| First client | Edtech |
| Lead source | Click-to-WhatsApp ads |
| Tools | No pricing, availability or booking tools |
| Unqualified leads | Marked junk |
| Meta | Lead data goes back through CAPI |
| Follow-ups | Yes, inside the free window; schedule to be decided |
| Handover | A salesperson takes over in the admin panel |
| Admin panel | Reuse the BKAI Vanika panel |
| Repository | Build in `vyapo-ai-agent` |

## Proposed, awaiting confirmation

- Clean up the panel and rebuild its server side and login, instead of copying it as is ([details](ADMIN_PANEL_REUSE.md)).
- Silence alone does not make a lead junk, and sales can change the result.
- CAPI carries identifiers, status and value, not chat text.
- The bot stays silent after takeover until sales unpauses it.
- Stack and build plan in [ARCHITECTURE.md](ARCHITECTURE.md).

## Open

- [ ] Client inputs ([checklist](EDTECH_CLIENT.md))
- [ ] Product name
- [ ] Model provider and models
- [ ] Data location
- [ ] Verify with Meta: accepted CAPI event names, especially for junk
- [ ] Verify with Meta: current free window rules for free-form and template messages

## Next step

Plan phase 1: tenancy, config, storage, WhatsApp webhook, click ID capture and traces. It does not depend on the client inputs. Agree the plan before writing code.
