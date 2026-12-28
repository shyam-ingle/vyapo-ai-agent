"""Reading the business's services, questions and rules from its config. Nothing here is specific to one business."""

OTHER = "other"        # a service we do not list
UNSURE = "unsure"      # no service chosen yet: advise from their education
SUGGESTION = "accept_suggestion"
NURSE_PROGRAMMES = ("nurse", "nurse_b2", "nurse_training")    # the only ones the salary figure in `knowledge` is for


def normalise(cfg: dict, key: str, raw):
    """A value the model gave, turned into what we store. None means it is not usable."""
    slot = cfg["slots"].get(key)
    if slot is None or raw is None or raw == "":
        return None
    if slot["kind"] == "bool":
        if isinstance(raw, bool):
            return raw
        return {"yes": True, "true": True, "no": False, "false": False}.get(str(raw).strip().lower())
    if slot["kind"] == "enum":
        squash = lambda v: str(v).strip().lower().replace(" ", "").replace(".", "").replace("-", "").replace("_", "")
        return {squash(v): v for v in slot["values"]}.get(squash(raw))
    if slot["kind"] == "number":
        try:
            n = float(str(raw).strip().split()[0])
        except (ValueError, IndexError):
            return None
        if not 0 <= n <= 80:
            return None
        return int(n) if n == int(n) else n
    text = " ".join(str(raw).split())[:80]
    return text or None


def implied(cfg: dict, given: dict) -> dict:
    """The answers plus what they settle, e.g. a BPT degree also settles the highest education."""
    out = dict(given)
    for key, value in given.items():
        marker = str(value).lower() if isinstance(value, bool) else value
        for k, v in cfg["slots"].get(key, {}).get("implies", {}).get(marker, {}).items():
            out.setdefault(k, v)
    return out


def menu_choice(cfg: dict, answers: dict, text: str) -> str | None:
    """A bare number picked from the service list. Only while no service is chosen, so numbers
    that answer a later question are left alone. The web welcome shows the list before any turn."""
    if answers.get("programme") or answers.get("_last_asked") not in (None, "service"):
        return None
    number = text.strip().rstrip(").")
    options = cfg.get("service_options") or []
    if number.isascii() and number.isdigit() and 1 <= int(number) <= len(options):
        return options[int(number) - 1]
    return None


def members(cfg: dict, group: str) -> list[dict]:
    return [p for p in cfg["programmes"] if p.get("group") == group]


def definition(cfg: dict, programme: str | None) -> dict | None:
    """The service's rules. A group of variants (the two nursing routes) shares its questions."""
    for p in cfg["programmes"]:
        if p["id"] == programme:
            return p
    found = members(cfg, programme) if programme else []
    return found[0] if found else None


def label(cfg: dict, programme: str) -> str:
    group = cfg.get("groups", {}).get(programme)
    if group:
        return group["label"]
    p = definition(cfg, programme) or {}
    return p.get("label") or p.get("name") or programme


def is_variant(cfg: dict, programme: str | None, of: str | None) -> bool:
    """Whether `programme` is a narrower form of the service or family `of`."""
    parent = (definition(cfg, programme) or {}).get("variant_of")
    return bool(parent) and of in (parent, (definition(cfg, parent) or {}).get("group"))


def resolve_programme(cfg: dict, claimed: str | None, answers: dict) -> str | None:
    """The service after the lead's latest words. Within a group, the answers pick the variant."""
    current = answers.get("programme")
    if claimed in (None, "unknown"):
        claimed = current
    if claimed != current and is_variant(cfg, current, claimed):
        claimed = current                    # "Master's" from a lead already on a narrower Master's service
    p = definition(cfg, claimed)
    group = p.get("group") if p else None
    if not group:
        return claimed
    if current and (definition(cfg, current) or {}).get("group") == group and claimed == group:
        claimed = current
    for variant in members(cfg, group):
        if any(answers.get(k) in values for k, values in variant.get("when", {}).items() if k in answers):
            return variant["id"]
    return group


def qualifies(cfg: dict, programme: str, a: dict) -> tuple[str, list[str]]:
    """met, not_met or unknown, and the reasons a must-have is missing or failed."""
    p = definition(cfg, programme)
    checks = [(r["label"], None if a.get(r["slot"]) is None else a[r["slot"]] in r["any_of"]) for r in p["must_have"]]
    own = p.get("education")
    # "other" or "none" to the service's own education question is a no, even before we know their highest education
    if p.get("accepts") and a.get("education") is None and own and own != "education" and a.get(own) is not None:
        checks.append(("education", False))
    failed = [n for n, ok in checks if ok is False]
    if failed:
        return "not_met", failed
    unknown = [n for n, ok in checks if ok is None]
    return ("unknown", unknown) if unknown else ("met", [])


def education_slot(cfg: dict, programme: str, a: dict) -> str | None:
    """The education question still to be asked for this service, or None."""
    p = definition(cfg, programme)
    if p.get("accepts") and a.get("education") is None:
        return p.get("education") or "education"
    return None


def next_slot(cfg: dict, keys: list[str], a: dict, contact_has_name: bool) -> str | None:
    """The first of these questions still to be asked, or None."""
    for key in keys:
        if key == "name" and contact_has_name:
            continue
        if key == "preferred_call_time" and a.get("agrees_to_call") is not True:
            continue
        if a.get(key) is None:
            return key
    return None


def suggestions(cfg: dict, programme: str, a: dict) -> tuple[list[str], str]:
    """Other services that fit the lead's education, and any approved wording to go with them."""
    entry = cfg["suggestions"].get(a.get("education"), {})
    group = (definition(cfg, programme) or {}).get("group") or programme
    done = set(a.get("_rejected", [])) | {programme, group}
    return [s for s in entry.get("services", []) if s not in done], (entry.get("say") or "")


def question(cfg: dict, key: str | None, a: dict) -> str | None:
    """The words of a question, by what was asked."""
    if not key:
        return None
    if key == "service":
        return cfg["service_question"]
    if key in cfg.get("groups", {}):
        return cfg["groups"][key].get("ask")
    if key == SUGGESTION:
        names = [label(cfg, s) for s in a.get("_suggested", [])]
        if len(names) == 1:
            return f"Would you like to know more about {names[0]}?"
        return f"Which would you like to know about: {' or '.join(names)}?" if names else None
    if key == "education":
        p = definition(cfg, a.get("programme"))
        if p and p.get("education") == "education" and a.get("education") is None:
            return p.get("education_question") or cfg["slots"][key]["ask"]
    slot = cfg["slots"].get(key)
    return slot["ask"] if slot else None
