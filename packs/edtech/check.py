"""Check: every reply is tested by code before it is sent. A failed reply is replaced by a safe fixed one."""
import re

from packs.edtech.decide import Decision

MAX_CHARS, MAX_LINES = 700, 6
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
NEGATED_GUARANTEE = re.compile(r"(?:not|n't|cannot|no|never)\s+(?:\w+\s+)?guarantee[sd]?", re.I)
MONEY = re.compile(r"€|\beur\b|\beuros?\b", re.I)


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def check_reply(text: str, d: Decision, cfg: dict, lead_text: str, first_reply: bool) -> list[str]:
    """The reasons the reply may not be sent. Empty means it passed."""
    problems: list[str] = []
    if not text or not text.strip():
        return ["empty"]
    if len(text) > MAX_CHARS or len(text.splitlines()) > MAX_LINES:
        problems.append("too long")
    if text.count("?") > 1:
        problems.append("more than one question")
    if d.step in ("opt_out", "junk_close") and "?" in text:
        problems.append("asks a question when it should only close")
    for pattern, why in FORBIDDEN:
        if pattern.search(text):
            problems.append(why)
    if GUARANTEE.search(NEGATED_GUARANTEE.sub("", text)):
        problems.append("promises an outcome")

    human = cfg["handover"].get("human_contact")
    allowed_text = " ".join([*d.lines, " ".join(d.notes), lead_text, human["phone"] if human else "",
                             _question_text(d)])
    allowed_nums = {_digits(n) for n in NUMBER.findall(allowed_text)}
    for n in NUMBER.findall(text):
        digits = _digits(n)
        if len(digits) >= 3 and digits not in allowed_nums:   # 1-2 digit numbers are things like "B2" or "4 lines"
            problems.append(f"number not in approved information: {n}")
            break
    allowed_urls = {u.rstrip(".,)") for u in d.allowed_urls}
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


def _question_text(d: Decision) -> str:
    from packs.edtech.slots import QUESTIONS
    return QUESTIONS.get(d.ask or "", "")
