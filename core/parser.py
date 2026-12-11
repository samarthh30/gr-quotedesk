"""TRIGGER -> DATA: read a free-text enquiry (email / WhatsApp) into fields.

This is the ONE place a language model is allowed in the system, because
enquiries are messy human text ("CRCA 2mm thk", "2 mm CR sheet", "PC RAL7035").

Safety in code, not in the prompt:
  * the model can only return the whitelisted descriptive fields (guards.g10);
  * every value goes through the same validation as manual entry (guards.g1);
  * the customer is NEVER taken from the model — it comes from the sender's
    email domain matched against the customer master;
  * a person confirms the parsed fields before the enquiry is saved;
  * no API key, a timeout, or bad JSON -> deterministic rule parser.
"""
from __future__ import annotations

import json
import os
import re

from . import guards

MODEL_NAME = os.environ.get("GRQ_MODEL", "claude-haiku-5-5")

MATERIAL_PATTERNS = [
    (r"\b(ss|stainless)\s*-?\s*304\b|\bstainless\b", "SS304"),
    (r"\balumin(i)?um\b|\bal\s*5052\b", "AL5052"),
    (r"\bg\.?i\.?\b|galvani[sz]ed", "GI"),
    (r"\b(ms\s*)?h\.?r\.?\b|hot\s*rolled", "MS-HR"),
    (r"\bcrca\b|\bc\.?r\.?\b|cold\s*rolled|\bms\b|mild\s*steel", "MS-CRCA"),
]


def rule_parse(text: str) -> dict:
    t = " " + text.lower().replace("×", "x") + " "
    out: dict = {}
    for pat, code in MATERIAL_PATTERNS:
        if re.search(pat, t):
            out["material"] = code
            break
    m = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*(?:thk|thick|thickness)?", t)
    if m:
        out["thickness_mm"] = float(m.group(1))
    m = re.search(r"(\d{2,4})\s*x\s*(\d{2,4})", t)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        out["length_mm"], out["width_mm"] = max(a, b), min(a, b)
    m = re.search(r"(\d+)\s*bends?", t) or re.search(r"\b(no)\s*bends?", t)
    if m:
        out["bends"] = 0 if m.group(1) == "no" else int(m.group(1))
    m = re.search(r"(\d+)\s*holes?", t)
    out["holes"] = int(m.group(1)) if m else 0
    m = (re.search(r"(?:qty|quantity)\s*:?\s*(\d[\d,]*)", t)
         or re.search(r"(\d[\d,]*)\s*(?:nos|pcs|pieces|numbers|no\.s)\b", t))
    if m:
        out["qty"] = int(m.group(1).replace(",", ""))
    if re.search(r"powder|\bpc\b|ral\s*\d+", t):
        out["finish"] = "Powder coat"
    elif re.search(r"zinc|plated|plating", t):
        out["finish"] = "Zinc plating"
    else:
        out["finish"] = "None"
    m = re.search(r"(\d+)\s*days", t)
    if m:
        out["required_days"] = int(m.group(1))
    return out


PROMPT = """Extract fields from this sheet-metal enquiry. Return ONLY a JSON object with any of these keys:
material (one of MS-CRCA, MS-HR, GI, SS304, AL5052), thickness_mm, length_mm, width_mm (flat blank),
bends, holes, finish (one of "Powder coat","Zinc plating","None"), qty, required_days, part_name.
Omit a key if the enquiry does not say it. Do not guess. Enquiry:
\"\"\"{text}\"\"\""""


def _api_key() -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key
    try:
        import streamlit as st
        return st.secrets.get("ANTHROPIC_API_KEY")  # type: ignore[attr-defined]
    except Exception:
        return None


def model_parse(text: str) -> tuple[dict | None, int, str]:
    """Returns (fields or None, calls_made, note). At most 2 calls (1 retry on bad JSON)."""
    key = _api_key()
    if not key:
        return None, 0, "No API key configured — rule parser used"
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=key, timeout=15)
    except Exception as e:  # pragma: no cover
        return None, 0, f"Model client unavailable ({e}) — rule parser used"
    calls = 0
    for _ in range(2):
        calls += 1
        try:
            msg = client.messages.create(model=MODEL_NAME, max_tokens=300,
                                         messages=[{"role": "user", "content": PROMPT.format(text=text[:3000])}])
            raw = msg.content[0].text.strip()
            raw = raw[raw.find("{"): raw.rfind("}") + 1]
            return json.loads(raw), calls, f"Model ({MODEL_NAME}) parsed in {calls} call(s)"
        except Exception:
            continue
    return None, calls, f"Model failed after {calls} calls — rule parser used"


def parse_enquiry(text: str, sender: str, customers: list[dict]) -> dict:
    fields, calls, note = model_parse(text)
    source = "model"
    if fields is None:
        fields, source = rule_parse(text), "rules"
    fields, dropped = guards.g10_model_output(fields)
    # numeric coercion — a model returning "2mm" must not crash or slip through
    for k in ["thickness_mm", "length_mm", "width_mm"]:
        if k in fields:
            try:
                fields[k] = float(re.sub(r"[^\d.]", "", str(fields[k])))
            except ValueError:
                fields.pop(k)
    for k in ["bends", "holes", "qty", "required_days"]:
        if k in fields and fields[k] is not None:
            try:
                fields[k] = int(float(re.sub(r"[^\d.]", "", str(fields[k]))))
            except ValueError:
                fields.pop(k)
    # customer binding comes from the sender domain, never from the text or the model
    domain = sender.strip().lower().rsplit("@", 1)[-1] if "@" in sender else ""
    match = next((c for c in customers if c["domain"].lower() == domain), None)
    fields["customer_id"] = match["id"] if match else None
    return {"fields": fields, "source": source, "model_calls": calls, "note": note, "dropped_keys": dropped,
            "customer_note": f"Matched {match['id']} by sender domain" if match else f"No customer with domain '@{domain}'"}
