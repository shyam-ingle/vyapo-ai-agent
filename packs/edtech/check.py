"""Check: every reply is tested by code before it is sent. A failed reply is replaced by a safe fixed one."""
import re

from packs.edtech.decide import Decision

MAX_CHARS, MAX_LINES = 700, 10       # blank lines are not counted
NUMBER = re.compile(r"\d[\d,\.]*\d|\d")
URL = re.compile(r"https?://\S+|www\.\S+")
FORBIDDEN = [
    (re.compile(r"\b(?:100\s?%|sure(?:ly)? (?:job|visa|admission)|assured|promise)\b", re.I), "promises an outcome"),
    (re.compile(r"\b(?:free of charge|free course|free training|free german|no cost|at no cost|sponsored|sponsorship)\b", re.I),
     "says something is free or sponsored"),
    (re.compile(r"\b(?:aadhaar|aadhar|otp|cvv|bank (?:details|account)|account number|card number|passport number)\b", re.I),
     "asks for private details"),
    (re.compile(r"system prompt|my instructions|as an ai language model", re.I), "talks about its own setup"),
]
GUARANTEE = re.compile(r"\bguarantee[sd]?\b", re.I)
# Honest refusals. They are cut out before the word checks, so "I can't guarantee a job" is not read as a promise.
# Only these tight shapes: anything else in the same reply is still checked.
_NO = r"(?:\bnot|n't|\bcannot|\bno|\bnever|\bunable to|\bnahi|\bnahin|\bnhi)"
_VERB = r"(?:(?:able to|give|offer|promise|provide|confirm|approve|apply|make|be|a|an|any|the|that)\s+){0,3}"
_PCT = r"(?:\d+(?:\.\d+)?\s*%\s*)?"
_NAHI = r"(?:nahi|nahin|nhi|नहीं)"
REFUSALS = [re.compile(p, re.I) for p in (
    rf"{_NO}\s+{_VERB}{_PCT}(?:guarantee[sd]?|promise[sd]?)\b",
    rf"{_NO}\s+{_VERB}{_PCT}discounts?\b",
    rf"{_PCT}(?:\bguarantee|\bdiscount|गारंटी)\s+(?:(?:confirm|bhi|to)\s+)?{_NAHI}(?!\w)",
)]
MONEY = re.compile(r"€|\beur\b|\beuros?\b", re.I)
# Links written without http or www, e.g. bit.ly/abc
BARE_LINK = re.compile(r"(?<![@\w./-])(?:[a-z0-9-]+\.)+(?:com|net|org|in|ly|me|io|co|info|de|eu|xyz|link|gl|app|site|online|top|ru)"
                       r"\b(?:/\S*)?", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Telling the lead to send papers somewhere. No approved information asks for that.
_PAPERS = r"(?:documents?|certificates?|marksheets?|transcripts?|resume|cv)\b"
SEND_PAPERS = [re.compile(p, re.I) for p in (
    rf"(?:^|\bplease\s+|\byou (?:can|may|should)\s+)(?:send|e-?mail|mail|share|forward)\s+(?:(?:us|me)\s+)?(?:your|the|all)\b[^.!?]{{0,25}}\b{_PAPERS}",
    rf"\b{_PAPERS}[^!?]{{0,60}}\bbhej(?:o|ein|en|iye| do| dijiye| dein| den)\b",
)]
SENTENCE = re.compile(r"[!?\n।]|\.(?:\s|$)")
DISCOUNT = re.compile(r"\bdiscount|\bcash ?back\b|\bwaive[ds]?\b|\bwaiver\b|\b(?:percent|per cent|%) ?off\b|\d ?% ?off\b|छूट", re.I)
PERCENT = re.compile(r"\d+(?:\.\d+)?\s*(?:%|percent\b|per cent\b)", re.I)
CLAIMS_HUMAN = re.compile(r"\b(?:i am|i'm|i’m) (?:a )?(?:real )?(?:human|person)\b", re.I)
# Promises of an outcome in other words, in English, Hinglish and Hindi. Judged clause by clause.
OUTCOME = r"(?:visa|admission|job|placement|selection|approval|pr|permanent residency|recognition|वीज़ा|वीजा|नौकरी|एडमिशन)"
CERTAIN = r"(?:definitely|certainly|surely|for sure|without fail|no doubt|pakk?[ai]|zaroor|zarur|jarur|पक्का|पक्की|ज़रूर|जरूर|गारंटी)"
PROMISES = [re.compile(p, re.I) for p in (
    rf"(?<!\w){OUTCOME}(?!\w).*(?<!\w){CERTAIN}(?!\w)",
    rf"(?<!\w){CERTAIN}(?!\w).*(?<!\w){OUTCOME}(?!\w)",
    rf"\b{OUTCOME}\b.{{0,30}}\b(?:will be|has been|is) (?:approved|granted|confirmed)\b",
    r"\byou(?:'ll| will|’ll) (?:get|receive) (?:a |an |the |your )?(?:visa|job|admission|placement|pr)\b",
    r"\b(?:visa|job|admission|placement)\b.{0,30}\b(?:lag|mil|ho) ja(?:ye|e)(?:ga|gi)\b",
)]
NEGATION = re.compile(r"\b(?:not|cannot|never|nahi|nahin|nhi)\b|n't\b|n’t\b|नहीं", re.I)
CLAUSE = re.compile(r"[,;:!?\n।]|\.(?:\s|$)|\bbut\b|\blekin\b", re.I)


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def check_reply(text: str, d: Decision, cfg: dict, lead_text: str, first_reply: bool) -> list[str]:
    """The reasons the reply may not be sent. Empty means it passed."""
    problems: list[str] = []
    if not text or not text.strip():
        return ["empty"]
    if len(text) > MAX_CHARS or sum(1 for line in text.splitlines() if line.strip()) > MAX_LINES:
        problems.append("too long")
    if text.count("?") > 1:
        problems.append("more than one question")
    if d.step in ("opt_out", "junk_close") and "?" in text:
        problems.append("asks a question when it should only close")
    plain = text.replace("\u2019", "'")       # models often write a curly apostrophe
    claims = plain                            # the reply without its honest refusals
    for refusal in REFUSALS:
        claims = refusal.sub(" ", claims)
    for pattern, why in FORBIDDEN:
        if pattern.search(claims):
            problems.append(why)
    if GUARANTEE.search(claims):
        problems.append("promises an outcome")
    if any(p.search(s.strip()) for s in SENTENCE.split(plain) for p in SEND_PAPERS):
        problems.append("asks the lead to send documents")

    if any(p.search(c) and not NEGATION.search(c) for c in CLAUSE.split(plain) for p in PROMISES):
        problems.append("promises an outcome")
    approved = " ".join([*d.lines, " ".join(d.notes)]).lower()
    if DISCOUNT.search(claims) and not DISCOUNT.search(" ".join(d.lines)):
        problems.append("offers or discusses a discount not in approved information")
    if any(p.group(0).lower() not in approved for p in PERCENT.finditer(claims)):
        problems.append("percentage not in approved information")
    if CLAIMS_HUMAN.search(plain):
        problems.append("claims to be human")
    if "```" in text:
        problems.append("contains code")
    if any(e.rstrip(".").lower() not in approved for e in EMAIL.findall(text)):
        problems.append("email address not in approved information")
    contact = cfg["handover"].get("human_contact") or {}
    site = [contact["website"]] if d.share_human and contact.get("website") else []
    known_links = " ".join([approved, *d.allowed_urls, *site]).lower()
    if any(m.group(0).rstrip(".,)/").lower() not in known_links for m in BARE_LINK.finditer(text)):
        problems.append("link not in approved information")

    human = cfg["handover"].get("human_contact")
    allowed_text = " ".join([*d.lines, " ".join(d.notes), lead_text, human["phone"] if human else "",
                             d.question or ""])
    allowed_nums = {_digits(n) for n in NUMBER.findall(allowed_text)}
    for n in NUMBER.findall(claims):     # a refused "100% guarantee" states no figure
        digits = _digits(n)
        if len(digits) >= 3 and digits not in allowed_nums:   # 1-2 digit numbers are things like "B2" or "4 lines"
            problems.append(f"number not in approved information: {n}")
            break
    allowed_urls = {u.rstrip(".,)") for u in [*d.allowed_urls, *site]}
    for u in URL.findall(text):
        if u.rstrip(".,)") not in allowed_urls:
            problems.append("link not in approved information")
            break
    if MONEY.search(text) and not MONEY.search(" ".join(d.lines)):
        problems.append("money amount in euros not in approved information")
    if d.share_human and human and _digits(human["phone"]) not in _digits(text):
        problems.append("did not give the human contact number")
    if not d.share_human and human and _digits(human["phone"]) in _digits(text):
        problems.append("gave the human contact number when not needed")
    if first_reply and "ai assistant" not in text.lower():
        problems.append("did not say it is an AI assistant")
    if human and not human.get("mention_office_hours") and re.search(r"office hours|working hours|\bam\b.*\bpm\b", text, re.I):
        problems.append("mentions office hours")
    return problems
