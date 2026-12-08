# The Indian Voyage (tiv) config

Source: the owner's brief, 2026-12-07. Built into `config/businesses/tiv.json`, checked by the travel pack's schema (`packs/travel/schema.py`). Pack: `travel`. Load with `python -m core.cli set-config --biz-id tiv --config config/businesses/tiv.json` once the business exists. No secrets in the file: WhatsApp secrets are named by environment variable (`WA_APP_SECRET_TIV`, `WA_TOKEN_TIV`).

## The business

A travel agency specialising in wildlife tours. Trust points the agent may state: 15+ years of experience, 1 lakh+ happy guests, specialists in wildlife tours, rated 5 stars on TripAdvisor. Nothing else about the company is in the config.

## How a chat runs

1. **Which tour.** Taken from, in order: what the lead says (including the ad's prefilled message), the ad they clicked (`ad_ids` on each package, else the tour named in the ad's headline or body, matched on `ad_keywords`), or a numbered list: 1) Pilibhit, 2) Corbett, 3) another wildlife tour or not sure. A named place we do not list ("other") is asked for and recorded in `destination`; the chat continues.
2. **Trip questions**, one at a time, skipping anything already said: travel month or dates, adults, children, starting city, stay type (budget, comfort or luxury).
3. **Qualified** once the tour is chosen (or the lead is open to suggestions), and travel time and number of adults are known.
4. **Closing:** name (if WhatsApp did not give it), may our travel expert call you, a good time for the call. Then handover: the bot pauses and a person takes the chat in the panel. A lead who declines a call is still handed over, to continue on chat.
5. **Handover at any time** on: request for a person or a call, complaint, refund, payment, cancellation, or an existing booking.
6. **Questions the agent cannot answer** (price, itinerary, dates, stay, sightings and so on, while their facts are null): it says our travel expert will share the details, notes the question in `open_questions` for the team, and shares the sales number if one is set.
7. **Junk:** spam, abuse, vendor and test are closed silently; wrong number and unrelated get one polite line. Job seekers are junk too.

## Rules the reply check enforces (`packs/travel/check.py`)

No promised sightings, no "booking confirmed" or reserved seats, permits or rooms, no prices, discounts, links, emails or numbers that are not in the approved information, no requests for ID, bank details, OTPs or payment, never claims to be human, says it is an AI assistant in the first reply. A failed reply is replaced by a fixed safe one.

## Sales numbers

Each package has its own `sales_phone`; when it is null the business default (`handover.human_contact.phone`) is used; when both are null no number is shared and the team still sees the chat.

**Pilibhit:** +91 92685 65536 (confirmed by the owner 2026-12-07; the first brief had a digit missing). Corbett and other tours: no number yet, so none is shared.

## What changed in the core

`TurnContext` carries `ad_id` (the Click-to-WhatsApp ad the lead came from) and `ad_text` (its headline and body, as Meta sends them). Industry-neutral; edtech ignores both.

## Still missing from the client

See `pack.open_items` in the config file. The main ones: a default sales number, the list of other tours, and each tour's facts (price, duration, itinerary, dates, stay, inclusions) and links. Until facts are given, the agent qualifies and hands over but answers no tour questions itself.

## Owner decisions (2026-12-07)

- The qualifying questions above are approved, including stay type (budget, comfort, luxury) as the budget question.
- A lead is handed over for a call however far away the trip is; there is no travel-date cut-off.
- Names: The Indian Voyage, Pilibhit (the brief's spellings were typos).
- Agent name: Aranya (Sanskrit for forest or wilderness). Tiger names avoided, so no sighting is implied.
