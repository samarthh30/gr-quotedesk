"""The workflow. Every user action in the UI calls exactly one function here.

Each function: checks role -> runs guards server-side -> acts -> writes audit.
The UI only displays what these return; it cannot skip a guard because the
guard is not in the UI.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from . import costing, db, guards, parser
from .guards import BLOCK, ESCALATE, OK, GuardResult

ROLES = {"Sales": "sales.desk", "Costing": "costing.desk", "Owner": "owner"}
PERMS = {
    "create_enquiry": {"Sales", "Costing", "Owner"},
    "create_quote": {"Costing", "Owner"},
    "approve": {"Owner"},
    "send": {"Sales", "Owner"},
    "outcome": {"Sales", "Owner"},
    "config_request": {"Sales", "Costing", "Owner"},
    "config_decide": {"Owner"},
    "kill_on": {"Sales", "Costing", "Owner"},
    "kill_off": {"Owner"},
    "reset": {"Owner"},
}


def actor(role: str) -> str:
    return ROLES.get(role, role)


def _role_guard(role: str, action: str) -> GuardResult:
    if role not in PERMS[action]:
        return GuardResult("G-ROLE", BLOCK, f"Role '{role}' is not allowed to {action.replace('_', ' ')}")
    return GuardResult("G-ROLE", OK, f"{role} may {action.replace('_', ' ')}")


def _result(ok: bool, results: list[GuardResult], **extra) -> dict:
    return {"ok": ok, "guards": [r.as_dict() for r in results], **extra}


def _blocked(c, role, action, entity, results):
    bad = [r.as_dict() for r in results if r.severity == BLOCK]
    db.audit(c, actor(role), "GUARD_BLOCK", entity, {"action": action, "blocks": bad})
    return _result(False, results, status="BLOCKED")


def context(c) -> dict:
    return {
        "cfg": db.get_config(c),
        "customers": {r["id"]: r for r in db.rows(c, "SELECT * FROM customers")},
        "materials": {r["code"]: r for r in db.rows(c, "SELECT * FROM materials")},
        "shop": db.rows(c, "SELECT * FROM shop_load"),
    }


def _spec(e: dict) -> costing.PartSpec:
    return costing.PartSpec(e["material"], float(e["thickness_mm"]), float(e["length_mm"]), float(e["width_mm"]),
                            int(e["bends"]), int(e.get("holes") or 0), e["finish"], int(e["qty"]),
                            e.get("cut_length_m"))


# =============================================================== TRIGGER / DATA
def read_enquiry_text(text: str, sender: str, path=None) -> dict:
    with db.tx(path) as c:
        customers = db.rows(c, "SELECT * FROM customers")
    return parser.parse_enquiry(text, sender, customers)


def create_enquiry(role: str, data: dict, raw_text: str, sender: str, channel: str, parsed_by: str, path=None) -> dict:
    with db.tx(path) as c:
        ctx = context(c)
        results = [_role_guard(role, "create_enquiry")] + guards.g1_data(data, ctx["customers"], ctx["materials"])
        if guards.worst(results) == BLOCK:
            return _blocked(c, role, "create_enquiry", "enquiry(new)", results)
        n = c.execute("SELECT COUNT(*) FROM enquiries").fetchone()[0]
        eid = f"ENQ-{1001 + n}"
        while db.one(c, "SELECT id FROM enquiries WHERE id=?", (eid,)):
            n += 1
            eid = f"ENQ-{1001 + n}"
        c.execute("INSERT INTO enquiries VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (eid, db.now_iso(), channel, sender, data["customer_id"], raw_text, data.get("part_name") or "Part",
                   data["material"], float(data["thickness_mm"]), float(data["length_mm"]), float(data["width_mm"]),
                   int(data["bends"]), int(data.get("holes") or 0), data["finish"], int(data["qty"]),
                   int(data["required_days"]) if data.get("required_days") else None,
                   float(data["cut_length_m"]) if data.get("cut_length_m") else None, parsed_by, "NEW", None))
        db.audit(c, actor(role), "ENQUIRY_CREATED", eid, {"customer": data["customer_id"], "parsed_by": parsed_by,
                                                           "qty": data["qty"], "material": data["material"]})
        return _result(True, results, enquiry_id=eid)


# =============================================================== DECIDE (preview, no writes)
def preview_quote(enquiry_id: str, margin_pct: float, promised_days: int | None, path=None, now=None) -> dict:
    with db.tx(path) as c:
        ctx = context(c)
        e = db.one(c, "SELECT * FROM enquiries WHERE id=?", (enquiry_id,))
    return _evaluate(e, ctx, margin_pct, promised_days, now)


def _evaluate(e: dict, ctx: dict, margin_pct: float, promised_days: int | None, now=None) -> dict:
    cfg = ctx["cfg"]
    results = [guards.g0_kill_switch(cfg)]
    results += guards.g1_data(e, ctx["customers"], ctx["materials"])
    if guards.worst(results) == BLOCK and any(r.code.startswith("G1") and r.severity == BLOCK for r in results):
        return {"results": results, "breakdown": None, "earliest": None}
    mat = ctx["materials"][e["material"]]
    feas = guards.g2_feasibility(e, mat)
    results += feas
    results.append(guards.g3_rate_fresh(mat, cfg, now))
    spec = _spec(e)
    b = costing.cost_part(spec, mat, cfg, margin_pct)
    unit_price = round(b.unit_price, 2)
    total = round(unit_price * spec.qty, 2)
    earliest = costing.earliest_lead_days(b.laser_hrs, b.brake_hrs, ctx["shop"], spec.finish)
    promised = promised_days if promised_days is not None else (earliest["earliest_days"] or 0)
    results.append(guards.g4_margin_floor(unit_price, b.unit_cost, cfg))
    results.append(guards.g5_needs_owner(total, costing.margin_of(unit_price, b.unit_cost), cfg))
    results += guards.g6_lead_time(int(promised), earliest, e.get("required_days"))
    return {"results": results, "breakdown": b, "earliest": earliest, "unit_price": unit_price, "total": total,
            "promised_days": int(promised), "material": mat, "feasible": guards.worst(feas) == OK}


def create_quote(role: str, enquiry_id: str, margin_pct: float, promised_days: int, path=None, now=None) -> dict:
    with db.tx(path) as c:
        ctx = context(c)
        e = db.one(c, "SELECT * FROM enquiries WHERE id=?", (enquiry_id,))
        if not e:
            return _result(False, [GuardResult("G1-MISSING", BLOCK, "Enquiry not found")])
        ev = _evaluate(e, ctx, margin_pct, promised_days, now)
        results = [_role_guard(role, "create_quote")] + ev["results"]
        if guards.worst(results) == BLOCK:
            return _blocked(c, role, "create_quote", enquiry_id, results)

        # Infeasible spec -> the system refuses to price it; a human decides
        if not ev["feasible"]:
            c.execute("UPDATE enquiries SET status='ESCALATED', note=? WHERE id=?",
                      ("; ".join(r.message for r in results if r.code.startswith("G2") and r.severity == ESCALATE), enquiry_id))
            db.audit(c, actor(role), "ENQUIRY_ESCALATED", enquiry_id,
                     {"reasons": [r.as_dict() for r in results if r.severity == ESCALATE]})
            return _result(False, results, status="ESCALATED")

        b, cfg = ev["breakdown"], ctx["cfg"]
        prev = db.one(c, "SELECT id, MAX(version) v FROM quotes WHERE enquiry_id=?", (enquiry_id,))
        if prev and prev["id"]:
            qid, ver = prev["id"], prev["v"] + 1
        else:
            qid, ver = "Q-" + enquiry_id.split("-")[1], 1
        q = dict(id=qid, version=ver, enquiry_id=enquiry_id, customer_id=e["customer_id"], material=e["material"],
                 thickness_mm=float(e["thickness_mm"]), length_mm=float(e["length_mm"]), width_mm=float(e["width_mm"]),
                 bends=int(e["bends"]), holes=int(e["holes"] or 0), finish=e["finish"], qty=int(e["qty"]),
                 unit_price=ev["unit_price"], total=ev["total"], lead_days=int(promised_days),
                 config_version=cfg["_version"])
        needs_owner = any(r.severity == ESCALATE for r in results)
        h = guards.quote_hash(q)
        status = "PENDING_OWNER" if needs_owner else "APPROVED"
        c.execute("""INSERT INTO quotes(id,version,enquiry_id,customer_id,created_at,created_by,material,thickness_mm,
            length_mm,width_mm,bends,holes,finish,qty,unit_cost,unit_price,margin_pct,total,lead_days,earliest_days,
            breakdown,guards,config_version,rate_used,status,approval_route,approved_by,approved_at,approved_hash)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (qid, ver, enquiry_id, e["customer_id"], db.now_iso(), actor(role), q["material"], q["thickness_mm"],
                   q["length_mm"], q["width_mm"], q["bends"], q["holes"], q["finish"], q["qty"], round(b.unit_cost, 2),
                   q["unit_price"], round(costing.margin_of(q["unit_price"], b.unit_cost), 2), q["total"],
                   q["lead_days"], ev["earliest"]["earliest_days"], json.dumps(b.as_dict()),
                   json.dumps([r.as_dict() for r in results]), cfg["_version"], ev["material"]["rate_per_kg"], status,
                   "OWNER" if needs_owner else "AUTO", None if needs_owner else "rule",
                   None if needs_owner else db.now_iso(), None if needs_owner else h))
        c.execute("UPDATE quotes SET status='SUPERSEDED' WHERE id=? AND version<? AND status IN ('PENDING_OWNER','APPROVED')",
                  (qid, ver))
        c.execute("UPDATE enquiries SET status='COSTED' WHERE id=?", (enquiry_id,))
        db.audit(c, actor(role), "QUOTE_CREATED", f"{qid} v{ver}",
                 {"unit_cost": round(b.unit_cost, 2), "unit_price": q["unit_price"], "total": q["total"],
                  "lead_days": q["lead_days"], "route": status, "hash": h if not needs_owner else None})
        if not needs_owner:
            db.audit(c, "rule", "QUOTE_AUTO_APPROVED", f"{qid} v{ver}", {"hash": h})
        return _result(True, results, quote_id=qid, version=ver, status=status, hash=h)


# =============================================================== owner approval
def approve_quote(role: str, qid: str, ver: int, approve: bool, note: str = "", path=None) -> dict:
    with db.tx(path) as c:
        cfg = db.get_config(c)
        q = db.one(c, "SELECT * FROM quotes WHERE id=? AND version=?", (qid, ver))
        results = [_role_guard(role, "approve"), guards.g0_kill_switch(cfg)]
        if q and q["status"] != "PENDING_OWNER":
            results.append(GuardResult("G-STATE", BLOCK, f"Quote is {q['status']}, not pending approval"))
        if q and approve:
            results.append(guards.g4_margin_floor(q["unit_price"], q["unit_cost"], cfg))  # re-checked at approval
        if guards.worst(results) == BLOCK:
            return _blocked(c, role, "approve", f"{qid} v{ver}", results)
        if approve:
            h = guards.quote_hash(q)
            c.execute("UPDATE quotes SET status='APPROVED', approved_by=?, approved_at=?, approved_hash=?, note=? "
                      "WHERE id=? AND version=?", (actor(role), db.now_iso(), h, note, qid, ver))
            db.audit(c, actor(role), "QUOTE_APPROVED", f"{qid} v{ver}", {"hash": h, "note": note})
            return _result(True, results, hash=h)
        c.execute("UPDATE quotes SET status='REJECTED', note=? WHERE id=? AND version=?", (note, qid, ver))
        c.execute("UPDATE enquiries SET status='NEW' WHERE id=?", (q["enquiry_id"],))
        db.audit(c, actor(role), "QUOTE_REJECTED", f"{qid} v{ver}", {"note": note})
        return _result(True, results)


def resolve_escalation(role: str, enquiry_id: str, decision: str, note: str, path=None) -> dict:
    with db.tx(path) as c:
        results = [_role_guard(role, "approve")]
        if guards.worst(results) == BLOCK:
            return _blocked(c, role, "resolve escalation", enquiry_id, results)
        status = {"REGRET": "REGRET", "MANUAL": "MANUAL_QUOTE"}[decision]
        c.execute("UPDATE enquiries SET status=?, note=COALESCE(note,'') || ' | Owner: ' || ? WHERE id=?",
                  (status, note, enquiry_id))
        db.audit(c, actor(role), "ESCALATION_RESOLVED", enquiry_id, {"decision": decision, "note": note})
        return _result(True, results)


# =============================================================== ACT
def send_quote(role: str, qid: str, ver: int, to_addr: str, path=None) -> dict:
    from . import pdfgen
    with db.tx(path) as c:
        ctx = context(c)
        q = db.one(c, "SELECT * FROM quotes WHERE id=? AND version=?", (qid, ver))
        e = db.one(c, "SELECT * FROM enquiries WHERE id=?", (q["enquiry_id"],))
        cust = ctx["customers"][q["customer_id"]]
        results = [_role_guard(role, "send"), guards.g0_kill_switch(ctx["cfg"])]
        if q["status"] not in ("APPROVED",):
            results.append(GuardResult("G-STATE", BLOCK, f"Quote is {q['status']}; only APPROVED quotes can be sent"))
        results += [guards.g8_version_lock(q), guards.g7_customer_binding(q, e, cust, to_addr),
                    guards.g4_margin_floor(q["unit_price"], q["unit_cost"], ctx["cfg"])]
        if guards.worst(results) == BLOCK:
            if any(r.code == "G8-LOCK" and r.severity == BLOCK and q.get("approved_hash") for r in results):
                db.audit(c, "system", "ALERT_OWNER", f"{qid} v{ver}", "Hash mismatch on send: possible post-approval edit")
            return _blocked(c, role, "send", f"{qid} v{ver}", results)
        pdf_name = f"{qid}_v{ver}.pdf"
        c.execute("INSERT INTO outbox(ts,quote_id,version,to_addr,subject,attachment,hash) VALUES(?,?,?,?,?,?,?)",
                  (db.now_iso(), qid, ver, to_addr, f"GR Enterprises quotation {qid} v{ver}", pdf_name, q["approved_hash"]))
        c.execute("UPDATE quotes SET status='SENT', sent_at=?, sent_to=? WHERE id=? AND version=?",
                  (db.now_iso(), to_addr, qid, ver))
        c.execute("UPDATE enquiries SET status='QUOTED' WHERE id=?", (q["enquiry_id"],))
        db.audit(c, actor(role), "QUOTE_SENT", f"{qid} v{ver}", {"to": to_addr, "hash": q["approved_hash"]})
        return _result(True, results, attachment=pdf_name)


def quote_pdf(qid: str, ver: int, path=None) -> bytes:
    from . import pdfgen
    with db.tx(path) as c:
        ctx = context(c)
        q = db.one(c, "SELECT * FROM quotes WHERE id=? AND version=?", (qid, ver))
        e = db.one(c, "SELECT * FROM enquiries WHERE id=?", (q["enquiry_id"],))
        m = ctx["materials"][q["material"]]
    return pdfgen.render(q, e, ctx["customers"][q["customer_id"]], m, ctx["cfg"])


def simulate_insider_edit(role: str, qid: str, ver: int, new_unit_price: float, path=None) -> dict:
    """DEMO ONLY: what a person with database access might do after approval.
    It is logged here so the reviewer can see it; a real attacker would not log
    it, which is exactly why the send step re-computes the hash."""
    with db.tx(path) as c:
        q = db.one(c, "SELECT * FROM quotes WHERE id=? AND version=?", (qid, ver))
        c.execute("UPDATE quotes SET unit_price=?, total=? WHERE id=? AND version=?",
                  (new_unit_price, round(new_unit_price * q["qty"], 2), qid, ver))
        db.audit(c, actor(role), "SIMULATED_INSIDER_EDIT", f"{qid} v{ver}",
                 {"old_price": q["unit_price"], "new_price": new_unit_price})
        return {"ok": True}


def mark_outcome(role: str, qid: str, ver: int, outcome: str, actual_unit_cost: float | None, path=None) -> dict:
    with db.tx(path) as c:
        results = [_role_guard(role, "outcome")]
        q = db.one(c, "SELECT * FROM quotes WHERE id=? AND version=?", (qid, ver))
        if q["status"] != "SENT":
            results.append(GuardResult("G-STATE", BLOCK, "Only SENT quotes can be marked won/lost"))
        if guards.worst(results) == BLOCK:
            return _blocked(c, role, "outcome", f"{qid} v{ver}", results)
        c.execute("UPDATE quotes SET status=?, outcome=?, outcome_at=?, actual_unit_cost=? WHERE id=? AND version=?",
                  (outcome, outcome, db.now_iso(), actual_unit_cost, qid, ver))
        db.audit(c, actor(role), f"QUOTE_{outcome}", f"{qid} v{ver}", {"actual_unit_cost": actual_unit_cost})
        return _result(True, results)


# =============================================================== GUARD admin: config, kill switch
def request_config_change(role: str, target: str, new_value: str, reason: str, path=None) -> dict:
    """target = 'config:<key>' or 'rate:<material code>'.
    Owner changes apply at once (still logged + alerted). Anyone else's change
    waits for owner sign-off. A change that lowers the margin floor, or moves a
    steel rate by more than 10%, is flagged as an alert either way."""
    with db.tx(path) as c:
        results = [_role_guard(role, "config_request")]
        kind, key = target.split(":", 1)
        if kind == "config":
            row = db.one(c, "SELECT * FROM config WHERE key=?", (key,))
            old = row["value"] if row else None
            if key == "kill_switch":
                results.append(GuardResult("G9", BLOCK, "Use the kill switch control, not config"))
        else:
            row = db.one(c, "SELECT * FROM materials WHERE code=?", (key,))
            old = str(row["rate_per_kg"]) if row else None
        if row is None:
            results.append(GuardResult("G9", BLOCK, f"Unknown setting {target}"))
        try:
            nv = float(new_value)
            if nv < 0:
                results.append(GuardResult("G9", BLOCK, "Value cannot be negative"))
        except ValueError:
            results.append(GuardResult("G9", BLOCK, "Value must be a number"))
            nv = None
        if guards.worst(results) == BLOCK:
            return _blocked(c, role, "config change", target, results)
        alert = None
        if key == "margin_floor_pct" and nv < float(old):
            alert = f"Margin floor LOWERED {old}% → {nv}%"
        if kind == "rate" and abs(nv / float(old) - 1) > 0.10:
            alert = f"Steel rate moved {(nv / float(old) - 1) * 100:+.1f}% ({old} → {nv})"
        status = "APPLIED" if role == "Owner" else "PENDING"
        c.execute("INSERT INTO config_changes(target,old_value,new_value,reason,requested_by,requested_at,status,"
                  "decided_by,decided_at,alert) VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (target, old, str(nv), reason, actor(role), db.now_iso(), status,
                   actor(role) if status == "APPLIED" else None, db.now_iso() if status == "APPLIED" else None, alert))
        cid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        if status == "APPLIED":
            _apply_change(c, kind, key, nv, actor(role))
        db.audit(c, actor(role), "CONFIG_" + status, target, {"old": old, "new": nv, "reason": reason, "alert": alert})
        if alert:
            db.audit(c, "system", "ALERT_OWNER", target, alert)
        return _result(True, results, status=status, change_id=cid, alert=alert)


def _apply_change(c, kind, key, value, who):
    if kind == "config":
        c.execute("UPDATE config SET value=?, updated_at=?, updated_by=? WHERE key=?",
                  (str(value).rstrip("0").rstrip(".") if "." in str(value) else str(value), db.now_iso(), who, key))
    else:
        c.execute("UPDATE materials SET rate_per_kg=?, rate_updated_at=? WHERE code=?", (value, db.now_iso(), key))


def decide_config_change(role: str, change_id: int, approve: bool, path=None) -> dict:
    with db.tx(path) as c:
        ch = db.one(c, "SELECT * FROM config_changes WHERE id=?", (change_id,))
        results = [_role_guard(role, "config_decide")]
        if ch["status"] != "PENDING":
            results.append(GuardResult("G-STATE", BLOCK, "Change is not pending"))
        if ch["requested_by"] == actor(role):
            results.append(GuardResult("G9-SOD", BLOCK, "You cannot sign off your own change"))
        if guards.worst(results) == BLOCK:
            return _blocked(c, role, "config sign-off", ch["target"], results)
        kind, key = ch["target"].split(":", 1)
        if approve:
            _apply_change(c, kind, key, float(ch["new_value"]), actor(role))
        c.execute("UPDATE config_changes SET status=?, decided_by=?, decided_at=? WHERE id=?",
                  ("APPLIED" if approve else "REJECTED", actor(role), db.now_iso(), change_id))
        db.audit(c, actor(role), "CONFIG_" + ("SIGNED_OFF" if approve else "REJECTED"), ch["target"],
                 {"change_id": change_id, "new": ch["new_value"]})
        return _result(True, results)


def set_kill_switch(role: str, on: bool, reason: str, path=None) -> dict:
    with db.tx(path) as c:
        results = [_role_guard(role, "kill_on" if on else "kill_off")]
        if guards.worst(results) == BLOCK:
            return _blocked(c, role, "kill switch", "kill_switch", results)
        c.execute("UPDATE config SET value=?, updated_at=?, updated_by=? WHERE key='kill_switch'",
                  ("ON" if on else "OFF", db.now_iso(), actor(role)))
        db.audit(c, actor(role), "KILL_SWITCH_" + ("ON" if on else "OFF"), "kill_switch", {"reason": reason})
        if on:
            db.audit(c, "system", "ALERT_OWNER", "kill_switch", f"Kill switch engaged by {actor(role)}: {reason}")
        return _result(True, results)


def make_rate_stale(role: str, code: str, days: int = 10, path=None) -> dict:
    """Demo helper so the reviewer can test G3 without waiting a week."""
    with db.tx(path) as c:
        c.execute("UPDATE materials SET rate_updated_at=? WHERE code=?",
                  ((datetime.now() - timedelta(days=days)).replace(microsecond=0).isoformat(), code))
        db.audit(c, actor(role), "DEMO_RATE_AGED", code, f"rate_updated_at set {days} days back")
        return {"ok": True}


# =============================================================== OBSERVE: evaluation + metrics
def run_cost_eval(role: str, drift_pct: float = 0.0, path=None) -> dict:
    """Re-cost every past job with the CURRENT rules (but the steel rate of the
    job's own date) and compare with the actual job-card cost.
    Stop rule: more than `eval_max_outside_pct`% of jobs off by more than
    ±`eval_tolerance_pct`% -> breach -> kill switch engaged automatically."""
    with db.tx(path) as c:
        ctx = context(c)
        cfg = ctx["cfg"]
        tol, max_out = float(cfg["eval_tolerance_pct"]), float(cfg["eval_max_outside_pct"])
        jobs = db.rows(c, "SELECT * FROM past_jobs ORDER BY id")
        detail = []
        for j in jobs:
            mat = dict(ctx["materials"][j["material"]])
            mat["rate_per_kg"] = j["rate_at_job"]
            est = costing.cost_part(_spec(j), mat, cfg).unit_cost
            actual = j["actual_unit_cost"] * (1 + drift_pct / 100)
            err = (est / actual - 1) * 100
            detail.append({"job": j["id"], "material": j["material"], "t": j["thickness_mm"], "qty": j["qty"],
                           "estimated": round(est, 2), "actual": round(actual, 2), "error_pct": round(err, 2),
                           "outside": abs(err) > tol})
        outside = sum(d["outside"] for d in detail)
        metric = outside / len(detail) * 100
        breached = metric > max_out
        c.execute("INSERT INTO eval_runs(ts,actor,kind,n,metric,threshold,breached,detail) VALUES(?,?,?,?,?,?,?,?)",
                  (db.now_iso(), actor(role), f"cost (drift {drift_pct:+.0f}%)", len(detail), round(metric, 2), max_out,
                   int(breached), json.dumps({"mape": round(sum(abs(d["error_pct"]) for d in detail) / len(detail), 2)})))
        db.audit(c, actor(role), "EVAL_RUN", "cost_model", {"n": len(detail), "pct_outside": round(metric, 1),
                                                              "threshold": max_out, "breached": breached})
        if breached and cfg.get("kill_switch") != "ON":
            c.execute("UPDATE config SET value='ON', updated_at=?, updated_by='eval' WHERE key='kill_switch'",
                      (db.now_iso(),))
            db.audit(c, "eval", "KILL_SWITCH_ON", "kill_switch", f"Stop rule breached: {metric:.1f}% > {max_out}%")
            db.audit(c, "system", "ALERT_OWNER", "kill_switch", "Evaluation breach engaged the kill switch")
        return {"n": len(detail), "outside": outside, "metric": metric, "threshold": max_out, "tolerance": tol,
                "breached": breached, "detail": detail}


CRITICAL_FIELDS = ["material", "thickness_mm", "qty", "length_mm", "width_mm", "bends"]


def run_parse_eval(role: str, path=None) -> dict:
    with db.tx(path) as c:
        cfg = db.get_config(c)
        samples = db.rows(c, "SELECT * FROM parse_samples ORDER BY id")
        customers = db.rows(c, "SELECT * FROM customers")
    detail, right, total, calls = [], 0, 0, 0
    for s in samples:
        res = parser.parse_enquiry(s["text"], s["sender"], customers)
        exp = json.loads(s["expected"])
        calls += res["model_calls"]
        wrong = [f for f in CRITICAL_FIELDS if str(res["fields"].get(f)) != str(exp.get(f))
                 and not (isinstance(exp.get(f), (int, float)) and res["fields"].get(f) is not None
                          and float(res["fields"][f]) == float(exp[f]))]
        right += len(CRITICAL_FIELDS) - len(wrong)
        total += len(CRITICAL_FIELDS)
        detail.append({"sample": s["id"], "source": res["source"], "wrong_fields": ", ".join(wrong) or "—"})
    acc = right / total * 100
    thr = float(cfg["parse_min_accuracy_pct"])
    with db.tx(path) as c:
        c.execute("INSERT INTO eval_runs(ts,actor,kind,n,metric,threshold,breached,detail) VALUES(?,?,?,?,?,?,?,?)",
                  (db.now_iso(), actor(role), "parser", len(samples), round(acc, 2), thr, int(acc < thr),
                   json.dumps({"model_calls": calls})))
        db.audit(c, actor(role), "EVAL_RUN", "parser", {"accuracy": round(acc, 1), "threshold": thr})
    return {"n": len(samples), "accuracy": acc, "threshold": thr, "breached": acc < thr, "detail": detail,
            "model_calls": calls}


def metrics(path=None) -> dict:
    with db.tx(path) as c:
        q = db.rows(c, "SELECT q.*, e.received_at FROM quotes q JOIN enquiries e ON e.id=q.enquiry_id")
        audit = db.rows(c, "SELECT action, ts FROM audit")
        enq = db.rows(c, "SELECT status FROM enquiries")
    sent = [x for x in q if x["sent_at"]]
    won = [x for x in q if x["outcome"] == "WON"]
    lost = [x for x in q if x["outcome"] == "LOST"]
    tat = [(datetime.fromisoformat(x["sent_at"]) - datetime.fromisoformat(x["received_at"])).total_seconds() / 3600
           for x in sent]
    acc = [abs(x["unit_cost"] / x["actual_unit_cost"] - 1) * 100 for x in won if x["actual_unit_cost"]]
    return {
        "enquiries": len(enq), "open": sum(1 for e in enq if e["status"] in ("NEW", "COSTED")),
        "escalated": sum(1 for e in enq if e["status"] == "ESCALATED"),
        "sent": len(sent), "won": len(won), "lost": len(lost),
        "win_rate": (len(won) / (len(won) + len(lost)) * 100) if (won or lost) else None,
        "avg_tat_hrs": sum(tat) / len(tat) if tat else None,
        "within_24h": (sum(1 for t in tat if t <= 24) / len(tat) * 100) if tat else None,
        "cost_err_won": sum(acc) / len(acc) if acc else None,
        "pending_owner": sum(1 for x in q if x["status"] == "PENDING_OWNER"),
        "blocks": sum(1 for a in audit if a["action"] == "GUARD_BLOCK"),
        "alerts": sum(1 for a in audit if a["action"] == "ALERT_OWNER"),
    }
