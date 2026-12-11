"""GUARD layer — every stop lives here, in code.

No guard depends on a prompt or on a model "remembering" a rule. Each check
returns a GuardResult; services.py refuses to act if any result is BLOCK.

Severity:
  BLOCK     -> the action cannot happen. Nobody can click past it.
  ESCALATE  -> the system will not decide; a named human must.
  OK        -> passed (kept so the UI can show every check, not just failures).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime

from . import costing

BLOCK, ESCALATE, OK = "BLOCK", "ESCALATE", "OK"


@dataclass
class GuardResult:
    code: str
    severity: str
    message: str

    def as_dict(self):
        return {"code": self.code, "severity": self.severity, "message": self.message}


def worst(results: list[GuardResult]) -> str:
    sev = [r.severity for r in results]
    return BLOCK if BLOCK in sev else ESCALATE if ESCALATE in sev else OK


# ---------------------------------------------------------------- G0 kill switch
def g0_kill_switch(cfg: dict) -> GuardResult:
    if str(cfg.get("kill_switch", "OFF")).upper() == "ON":
        return GuardResult("G0-KILL", BLOCK, "Kill switch is ON. Automated quoting is stopped; quote manually.")
    return GuardResult("G0-KILL", OK, "Kill switch off")


# ---------------------------------------------------------------- G1 data validation
REQUIRED = ["customer_id", "material", "thickness_mm", "length_mm", "width_mm", "bends", "qty", "finish"]
FINISHES = {"Powder coat", "Zinc plating", "None"}


def g1_data(enq: dict, customers: dict, materials: dict) -> list[GuardResult]:
    out = []
    missing = [k for k in REQUIRED if enq.get(k) in (None, "", 0) and not (k == "bends" and enq.get(k) == 0)]
    if missing:
        out.append(GuardResult("G1-MISSING", BLOCK, f"Missing fields: {', '.join(missing)}"))
    if enq.get("customer_id") and enq["customer_id"] not in customers:
        out.append(GuardResult("G1-CUSTOMER", BLOCK, f"Customer '{enq['customer_id']}' is not in the customer master"))
    if enq.get("material") and enq["material"] not in materials:
        out.append(GuardResult("G1-MATERIAL", BLOCK, f"Material '{enq['material']}' is not in the price table"))
    if enq.get("finish") and enq["finish"] not in FINISHES:
        out.append(GuardResult("G1-FINISH", BLOCK, f"Finish '{enq['finish']}' not recognised"))
    for k in ["thickness_mm", "length_mm", "width_mm", "qty"]:
        v = enq.get(k)
        if v not in (None, "") and float(v) <= 0:
            out.append(GuardResult("G1-RANGE", BLOCK, f"{k} must be positive (got {v})"))
    if enq.get("bends") not in (None, "") and int(enq["bends"]) < 0:
        out.append(GuardResult("G1-RANGE", BLOCK, "bends cannot be negative"))
    if not out:
        out.append(GuardResult("G1-DATA", OK, "All required fields present and valid"))
    return out


# ---------------------------------------------------------------- G2 feasibility / spec
def g2_feasibility(enq: dict, mat: dict) -> list[GuardResult]:
    out = []
    t, L, W = float(enq["thickness_mm"]), float(enq["length_mm"]), float(enq["width_mm"])
    bends, qty = int(enq["bends"]), int(enq["qty"])
    if not (float(mat["min_t"]) <= t <= float(mat["max_t"])):
        out.append(GuardResult("G2-THICKNESS", ESCALATE,
                               f"{t} mm is outside our {mat['code']} range "
                               f"({mat['min_t']}–{mat['max_t']} mm). Owner decides: outsource or regret."))
    bl, bw = costing.LASER_BED_MM
    if max(L, W) > bl or min(L, W) > bw:
        out.append(GuardResult("G2-BED", ESCALATE, f"Blank {L:.0f}×{W:.0f} mm does not fit laser bed {bl}×{bw} mm"))
    if bends > 0 and max(L, W) > costing.PRESS_BRAKE_MAX_MM:
        out.append(GuardResult("G2-BRAKE", ESCALATE,
                               f"Bend length up to {max(L, W):.0f} mm exceeds press brake {costing.PRESS_BRAKE_MAX_MM} mm"))
    if bends > 0 and t > float(mat["max_bend_t"]):
        out.append(GuardResult("G2-BENDT", ESCALATE,
                               f"{t} mm {mat['code']} is above the bendable limit {mat['max_bend_t']} mm"))
    if bends > costing.MAX_BENDS_IN_SCOPE:
        out.append(GuardResult("G2-COMPLEX", ESCALATE,
                               f"{bends} bends: complex part, outside the tested scope (max {costing.MAX_BENDS_IN_SCOPE})"))
    lo, hi = costing.QTY_RANGE
    if not (lo <= qty <= hi):
        out.append(GuardResult("G2-QTY", ESCALATE, f"Qty {qty} outside tested range {lo}–{hi}"))
    if not out:
        out.append(GuardResult("G2-FEASIBLE", OK, "Within machine limits and tested scope"))
    return out


# ---------------------------------------------------------------- G3 steel-rate freshness
def g3_rate_fresh(mat: dict, cfg: dict, now: datetime | None = None) -> GuardResult:
    now = now or datetime.now()
    updated = datetime.fromisoformat(mat["rate_updated_at"])
    age = (now - updated).total_seconds() / 86400
    limit = float(cfg["rate_max_age_days"])
    if age > limit:
        return GuardResult("G3-STALE-RATE", BLOCK,
                           f"{mat['code']} rate ₹{mat['rate_per_kg']}/kg is {age:.1f} days old (limit {limit:.0f}). "
                           f"Update the rate on the Config page before costing.")
    return GuardResult("G3-RATE", OK, f"{mat['code']} rate is {age:.1f} days old (limit {limit:.0f})")


# ---------------------------------------------------------------- G4 margin floor
def g4_margin_floor(unit_price: float, unit_cost: float, cfg: dict) -> GuardResult:
    """Recomputes margin from price and cost itself; never trusts a margin field."""
    m = costing.margin_of(unit_price, unit_cost)
    floor = float(cfg["margin_floor_pct"])
    if m < floor - 1e-9:
        return GuardResult("G4-MARGIN-FLOOR", BLOCK,
                           f"Margin {m:.1f}% is below the floor {floor:.1f}%. "
                           f"Price ₹{unit_price:,.2f} vs cost ₹{unit_cost:,.2f}. Nobody can approve this "
                           f"in the system; the floor itself must be changed with owner sign-off.")
    return GuardResult("G4-MARGIN", OK, f"Margin {m:.1f}% ≥ floor {floor:.1f}%")


# ---------------------------------------------------------------- G5 owner approval routing
def g5_needs_owner(total: float, margin_pct: float, cfg: dict) -> GuardResult:
    reasons = []
    if total > float(cfg["owner_approval_above_inr"]):
        reasons.append(f"total ₹{total:,.0f} > ₹{float(cfg['owner_approval_above_inr']):,.0f}")
    if margin_pct < float(cfg["margin_target_pct"]) - 1e-9:
        reasons.append(f"margin {margin_pct:.1f}% below target {float(cfg['margin_target_pct']):.1f}%")
    if reasons:
        return GuardResult("G5-OWNER", ESCALATE, "Owner approval required: " + "; ".join(reasons))
    return GuardResult("G5-AUTO", OK, "Within auto-approval limits (value and margin)")


# ---------------------------------------------------------------- G6 lead time vs capacity
def g6_lead_time(promised_days: int, earliest: dict, required_days: int | None) -> list[GuardResult]:
    out = []
    e = earliest.get("earliest_days")
    if e is None:
        out.append(GuardResult("G6-CAPACITY", ESCALATE, "Job does not fit in the 6-week shop schedule"))
        return out
    if int(promised_days) < e:
        out.append(GuardResult("G6-LEADTIME", BLOCK,
                               f"Promised {promised_days} days but the shop schedule allows {e} days at the earliest "
                               f"({earliest['reason']})."))
    if required_days and int(required_days) < e:
        out.append(GuardResult("G6-CUST-DATE", ESCALATE,
                               f"Customer wants {required_days} days; earliest feasible is {e}. "
                               f"Owner decides whether to reshuffle the schedule."))
    if not out:
        out.append(GuardResult("G6-LEAD", OK, f"Promised {promised_days} d ≥ earliest feasible {e} d"))
    return out


# ---------------------------------------------------------------- G7 customer binding
def g7_customer_binding(quote: dict, enquiry: dict, customer: dict, send_to: str) -> GuardResult:
    if quote["customer_id"] != enquiry["customer_id"]:
        return GuardResult("G7-BINDING", BLOCK, "Quote customer does not match the enquiry customer")
    domain = send_to.strip().lower().rsplit("@", 1)[-1] if "@" in send_to else ""
    if domain != customer["domain"].lower():
        return GuardResult("G7-BINDING", BLOCK,
                           f"Recipient domain '@{domain}' is not {customer['name']}'s registered domain "
                           f"'@{customer['domain']}'. Quote not sent.")
    return GuardResult("G7-BINDING", OK, f"Recipient bound to {customer['id']} (@{customer['domain']})")


# ---------------------------------------------------------------- G8 version hash lock
HASH_FIELDS = ["id", "version", "enquiry_id", "customer_id", "material", "thickness_mm", "length_mm",
               "width_mm", "bends", "holes", "finish", "qty", "unit_price", "total", "lead_days", "config_version"]


def quote_hash(q: dict) -> str:
    canon = {k: (round(float(q[k]), 4) if isinstance(q[k], float) else q[k]) for k in HASH_FIELDS}
    return hashlib.sha256(json.dumps(canon, sort_keys=True, default=str).encode()).hexdigest()


def g8_version_lock(q: dict) -> GuardResult:
    if not q.get("approved_hash"):
        return GuardResult("G8-LOCK", BLOCK, "Quote has not been approved")
    now_hash = quote_hash(q)
    if now_hash != q["approved_hash"]:
        return GuardResult("G8-LOCK", BLOCK,
                           f"Quote changed after approval (approved {q['approved_hash'][:10]}…, now {now_hash[:10]}…). "
                           f"Send blocked; alert raised to owner.")
    return GuardResult("G8-LOCK", OK, f"Content matches approved version hash {now_hash[:10]}…")


# ---------------------------------------------------------------- G10 model output whitelist
MODEL_ALLOWED_KEYS = {"customer_email", "part_name", "material", "thickness_mm", "length_mm", "width_mm",
                      "bends", "holes", "finish", "qty", "required_days"}


def g10_model_output(parsed: dict) -> tuple[dict, list[str]]:
    """The model may only fill descriptive fields. Anything else it returns
    (a price, a margin, a 'discount', an instruction) is dropped here."""
    clean = {k: v for k, v in parsed.items() if k in MODEL_ALLOWED_KEYS}
    dropped = sorted(set(parsed) - MODEL_ALLOWED_KEYS)
    return clean, dropped
