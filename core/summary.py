"""The short lead summary a sales person copies. A pack names the service; the rest is the lead's own answers."""
import re

# Bookkeeping that means nothing to a sales person. The two reasons are shown once, as "Why".
HIDDEN = {"handover_ack", "handover_reason", "result_reason", "material_sent", "opted_out", "uid"}


def readable(value) -> str:
    """`class_12` -> `Class 12`. Text the lead typed is left as it is."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    text = str(value)
    if re.fullmatch(r"[a-z0-9_]+", text):
        text = text.replace("_", " ")
        text = text[:1].upper() + text[1:]
    return text


def build(answers: dict, service_key: str, service_name: str | None) -> dict:
    rows = [[readable(k), readable(v)] for k, v in answers.items()
            if k != service_key and k not in HIDDEN and not k.startswith("_") and v not in (None, "")]
    why = answers.get("handover_reason") or answers.get("result_reason")
    if why:
        rows.append(["Why", str(why)])
    return {"service": service_name or readable(answers.get(service_key) or ""), "rows": rows}
