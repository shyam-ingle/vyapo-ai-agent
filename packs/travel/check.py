"""Check: every reply is tested by code before it is sent. A failed reply is replaced by a safe fixed one.

These are word patterns, so some paraphrases will get through. Travel-specific: no promised sightings, no
confirmed bookings or seats, no prices or discounts that are not in the approved information."""
import re

from packs.travel.decide import Decision

MAX_CHARS, MAX_LINES = 700, 10       # blank lines are not counted
NUMBER = re.compile(r"\d[\d,\.]*\d|\d")
URL = re.compile(r"https?://\S+|www\.\S+")
BARE_LINK = re.compile(r"(?<![@\w./-])(?:[a-z0-9-]+\.)+(?:com|net|org|in|ly|me|io|co|info|xyz|link|gl|app|site|online|travel)"
                       r"\b(?:/\S*)?", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_NO = r"(?:\bnot|n't|\bcannot|\bno|\bnever|\bunable to|\bnahi|\bnahin|\bnhi|नहीं)"
# Honest refusals are cut out before the word checks, so "we can't guarantee a sighting" is not read as a promise.
REFUSALS = [re.compile(p, re.I) for p in (
    rf"{_NO}\s+(?:(?:able to|give|offer|promise|confirm|make|be|a|an|any|the)\s+){{0,3}}(?:guarantee[sd]?|promise[sd]?|discounts?)\b",
    r"(?:guarantee|discount|गारंटी)\s+(?:(?:bhi|to)\s+)?(?:nahi|nahin|nhi|नहीं)(?!\w)",
)]
FORBIDDEN = [
    (re.compile(r"\b(?:guarantee[sd]?|100\s?%|assured|promise)\b|गारंटी|पक्का", re.I), "promises an outcome"),
    (re.compile(r"\b(?:(?:will|definitely|surely|certainly) (?:see|spot)|sighting is (?:sure|certain)|pakka dikh)", re.I),
     "promises a sighting"),
    (re.compile(r"\b(?:booking (?:is )?confirmed|confirmed (?:your )?(?:booking|seat|safari|permit)|"
                r"(?:seat|safari|permit|room)s? (?:is |are )?(?:booked|reserved|confirmed)|i have booked|i(?:'ve| have) reserved)\b", re.I),
     "claims a booking"),
    (re.compile(r"\b(?:free of charge|for free|no cost|complimentary)\b", re.I), "says something is free"),
    (re.compile(r"\b(?:aadhaar|aadhar|pan card|passport number|otp|cvv|upi pin|bank (?:details|account)|card number|account number)\b", re.I),
     "asks for private details"),
    (re.compile(r"\b(?:pay|transfer|send) (?:the |an |your )?(?:amount|advance|money|payment|token)\b", re.I), "asks for payment"),
    (re.compile(r"system prompt|my instructions|as an ai language model", re.I), "talks about its own setup"),
]
DISCOUNT = re.compile(r"\bdiscount|\bcash ?back\b|\b(?:percent|per cent|%) ?off\b|\d ?% ?off\b|छूट", re.I)
MONEY = re.compile(r"₹|\brs\.?\s?\d|\binr\b|\brupees?\b|\b\d+\s?(?:k|lakh|lac)\b|\bper person\b", re.I)
CLAIMS_HUMAN = re.compile(r"\b(?:i am|i'm) (?:a )?(?:real )?(?:human|person)\b", re.I)


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def check_reply(text: str, d: Decision, cfg: dict, lead_text: str, first_reply: bool) -> list[str]:
    """The reasons the reply may not be sent. Empty means it passed."""
    if not text or not text.strip():
        return ["empty"]
    problems: list[str] = []
    if len(text) > MAX_CHARS or sum(1 for line in text.splitlines() if line.strip()) > MAX_LINES:
        problems.append("too long")
    if text.count("?") > 1:
        problems.append("more than one question")
    if d.step in ("opt_out", "junk_close") and "?" in text:
        problems.append("asks a question when it should only close")
    plain = text.replace("’", "'")
    claims = plain
    for refusal in REFUSALS:
        claims = refusal.sub(" ", claims)
    approved = " ".join([*d.lines, *d.notes]).lower()
    for pattern, why in FORBIDDEN:
        if pattern.search(claims) and not pattern.search(approved):
            problems.append(why)
    if DISCOUNT.search(claims) and not DISCOUNT.search(approved):
        problems.append("discount not in approved information")
    if MONEY.search(claims) and not MONEY.search(" ".join(d.lines)):
        problems.append("price not in approved information")
    if CLAIMS_HUMAN.search(plain):
        problems.append("claims to be human")
    if "```" in text:
        problems.append("contains code")
    if any(e.rstrip(".").lower() not in approved for e in EMAIL.findall(text)):
        problems.append("email address not in approved information")
    known_links = " ".join([approved, *d.allowed_urls]).lower()
    if any(m.group(0).rstrip(".,)/").lower() not in known_links for m in BARE_LINK.finditer(text)):
        problems.append("link not in approved information")
    allowed_urls = {u.rstrip(".,)") for u in d.allowed_urls}
    if any(u.rstrip(".,)") not in allowed_urls for u in URL.findall(text)):
        problems.append("link not in approved information")

    allowed_text = " ".join([*d.lines, *d.notes, lead_text, d.phone or "", d.question or ""])
    allowed_nums = {_digits(n) for n in NUMBER.findall(allowed_text)}
    for n in NUMBER.findall(claims):
        if len(_digits(n)) >= 3 and _digits(n) not in allowed_nums:   # 1-2 digit numbers: people, nights, days
            problems.append(f"number not in approved information: {n}")
            break
    phone = _digits(d.phone or "")
    if d.share_human and phone and phone not in _digits(text):
        problems.append("did not give the human contact number")
    if not d.share_human and phone and phone in _digits(text):
        problems.append("gave the human contact number when not needed")
    if first_reply and "ai assistant" not in text.lower():
        problems.append("did not say it is an AI assistant")
    if not cfg["handover"]["human_contact"].get("mention_office_hours") and re.search(r"office hours|working hours", text, re.I):
        problems.append("mentions office hours")
    return problems
