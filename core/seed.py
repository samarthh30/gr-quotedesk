"""Seed data. EVERYTHING HERE IS ILLUSTRATIVE DEMO DATA.

Customer names use the reserved .example domain and are fictional. Rates are
planning assumptions for the prototype, not GR Enterprises' actual price list.
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta

from . import costing, db, guards

CUSTOMERS = [
    ("C-101", "Kaveri Switchgear (demo)", "Electrical", "Purchase desk", "purchase@kaveri-switchgear.example", "kaveri-switchgear.example"),
    ("C-102", "Nandi Telecom Infra (demo)", "Telecom", "Sourcing team", "sourcing@nanditelecom.example", "nanditelecom.example"),
    ("C-103", "Deccan Rail Systems (demo)", "Rail", "Vendor development", "vd@deccanrail.example", "deccanrail.example"),
    ("C-104", "Vega Electronics (demo)", "Electronics", "Buyer", "buyer@vega-elec.example", "vega-elec.example"),
    ("C-105", "Hebbal Power Panels (demo)", "Electrical", "Projects", "projects@hebbalpanels.example", "hebbalpanels.example"),
    ("C-106", "Tumkur Auto Components (demo)", "Automotive", "SCM", "scm@tumkurauto.example", "tumkurauto.example"),
]

# code, name, density kg/m3, rate ₹/kg, min_t, max_t, max_bend_t, laser cut multiplier
MATERIALS = [
    ("MS-CRCA", "Mild steel CRCA (cold rolled)", 7850, 68.0, 0.8, 3.0, 3.0, 1.0),
    ("MS-HR", "Mild steel HR (hot rolled)", 7850, 62.0, 2.0, 12.0, 6.0, 1.0),
    ("GI", "Galvanised iron (GI)", 7850, 78.0, 0.5, 3.0, 3.0, 1.1),
    ("SS304", "Stainless steel 304", 8000, 245.0, 0.5, 6.0, 4.0, 1.8),
    ("AL5052", "Aluminium 5052", 2680, 290.0, 0.8, 6.0, 5.0, 1.5),
]

# key, value, label, unit, owner_only
CONFIG = [
    ("margin_target_pct", "18", "Target margin (markup on cost)", "%", 1),
    ("margin_floor_pct", "10", "Margin FLOOR — hard stop", "%", 1),
    ("owner_approval_above_inr", "200000", "Owner approval above quote value", "₹", 1),
    ("rate_max_age_days", "7", "Max age of a steel rate before costing is blocked", "days", 1),
    ("scrap_pct", "12", "Scrap / nesting allowance", "%", 0),
    ("overhead_pct", "12", "Factory overhead on factory cost", "%", 0),
    ("packing_pct", "2", "Packing & handling", "%", 0),
    ("laser_rate_per_m_mm", "6", "Laser cutting rate per metre per mm thickness", "₹/m/mm", 0),
    ("pierce_rate", "0.8", "Laser pierce charge", "₹/pierce", 0),
    ("bend_rate", "3", "Press-brake rate per bend per piece", "₹/bend", 0),
    ("setup_per_batch", "1000", "Programming + set-up per batch", "₹/batch", 0),
    ("powder_rate_m2", "160", "Powder coating rate", "₹/m²", 0),
    ("zinc_rate_kg", "18", "Zinc plating rate", "₹/kg", 0),
    ("usd_inr", "88", "Exchange rate (for $ figures)", "₹ per $", 0),
    ("eval_tolerance_pct", "10", "Evaluation: cost error tolerance per job", "± %", 1),
    ("eval_max_outside_pct", "15", "STOP RULE: max share of test jobs outside tolerance", "%", 1),
    ("parse_min_accuracy_pct", "95", "STOP RULE: min enquiry-reading accuracy", "%", 1),
    ("kill_switch", "OFF", "Kill switch", "ON/OFF", 0),
]

# 6-week shop schedule: (capacity, booked) hours for laser and press brake
SHOP = {"LASER": [(96, 82), (96, 70), (96, 58), (96, 40), (96, 30), (96, 20)],
        "PRESS_BRAKE": [(96, 88), (96, 74), (96, 55), (96, 42), (96, 30), (96, 18)]}

FINISH = ["Powder coat", "Powder coat", "Zinc plating", "None"]

PARSE_SAMPLES = [
    ("P01", "Dear Sir, please quote 500 nos U-bracket, CRCA 2 mm, blank 300 x 150, 4 bends, 4 holes, powder coated RAL 7035. Need in 21 days.",
     "purchase@kaveri-switchgear.example",
     {"material": "MS-CRCA", "thickness_mm": 2.0, "length_mm": 300, "width_mm": 150, "bends": 4, "holes": 4, "finish": "Powder coat", "qty": 500}),
    ("P02", "Hi, need rate for 1200 pcs GI 1.2mm mounting plate 250x200, 2 bends, 6 holes, no finish.",
     "sourcing@nanditelecom.example",
     {"material": "GI", "thickness_mm": 1.2, "length_mm": 250, "width_mm": 200, "bends": 2, "holes": 6, "finish": "None", "qty": 1200}),
    ("P03", "Quote req: SS 304 1.5 mm cover, size 400×220 mm, 3 bends, 2 holes, qty 300 pcs, natural finish",
     "buyer@vega-elec.example",
     {"material": "SS304", "thickness_mm": 1.5, "length_mm": 400, "width_mm": 220, "bends": 3, "holes": 2, "finish": "None", "qty": 300}),
    ("P04", "pls send price - earthing bracket MS HR 5mm thk 180x120, 1 bend, 2 holes, zinc plated, 2000 nos",
     "projects@hebbalpanels.example",
     {"material": "MS-HR", "thickness_mm": 5.0, "length_mm": 180, "width_mm": 120, "bends": 1, "holes": 2, "finish": "Zinc plating", "qty": 2000}),
    ("P05", "Aluminium 2 mm bracket 160 x 90, 2 bends, 4 holes, 800 pcs, powder coat black",
     "scm@tumkurauto.example",
     {"material": "AL5052", "thickness_mm": 2.0, "length_mm": 160, "width_mm": 90, "bends": 2, "holes": 4, "finish": "Powder coat", "qty": 800}),
    ("P06", "Kindly quote CRCA 1.6mm side panel 600x400, 4 bends, 8 holes, PC, qty 250",
     "vd@deccanrail.example",
     {"material": "MS-CRCA", "thickness_mm": 1.6, "length_mm": 600, "width_mm": 400, "bends": 4, "holes": 8, "finish": "Powder coat", "qty": 250}),
    ("P07", "Need 1000 nos GI 2mm L-bracket 120x80 1 bend 2 holes no coating",
     "sourcing@nanditelecom.example",
     {"material": "GI", "thickness_mm": 2.0, "length_mm": 120, "width_mm": 80, "bends": 1, "holes": 2, "finish": "None", "qty": 1000}),
    ("P08", "Enquiry: stainless 304, 2 mm, 350 x 300 mm tray, 4 bends, 0 holes, 150 pcs",
     "buyer@vega-elec.example",
     {"material": "SS304", "thickness_mm": 2.0, "length_mm": 350, "width_mm": 300, "bends": 4, "holes": 0, "finish": "None", "qty": 150}),
    ("P09", "MS CRCA 1.2 mm clamp 90x40, 2 bends, 2 holes, zinc plating, qty 5000 nos, delivery 30 days",
     "purchase@kaveri-switchgear.example",
     {"material": "MS-CRCA", "thickness_mm": 1.2, "length_mm": 90, "width_mm": 40, "bends": 2, "holes": 2, "finish": "Zinc plating", "qty": 5000}),
    ("P10", "HR 6 mm base plate 300x300, no bends, 4 holes, 400 pcs, unpainted",
     "projects@hebbalpanels.example",
     {"material": "MS-HR", "thickness_mm": 6.0, "length_mm": 300, "width_mm": 300, "bends": 0, "holes": 4, "finish": "None", "qty": 400}),
    ("P11", "Please quote aluminium 1.5mm front plate 220 x 120 with 6 holes, 1 bend, powder coated, 600 pcs",
     "scm@tumkurauto.example",
     {"material": "AL5052", "thickness_mm": 1.5, "length_mm": 220, "width_mm": 120, "bends": 1, "holes": 6, "finish": "Powder coat", "qty": 600}),
    ("P12", "Rate required: CRCA 2.5 mm hinge bracket 140x60, 3 bends, 2 holes, powder coat, 3000 nos",
     "vd@deccanrail.example",
     {"material": "MS-CRCA", "thickness_mm": 2.5, "length_mm": 140, "width_mm": 60, "bends": 3, "holes": 2, "finish": "Powder coat", "qty": 3000}),
]

# Enquiries waiting in the inbox so the reviewer can test immediately
OPEN_ENQUIRIES = [
    ("C-101", "email", "purchase@kaveri-switchgear.example", "U-bracket RAL 7035", "MS-CRCA", 2.0, 300, 150, 4, 4, "Powder coat", 500, 28,
     PARSE_SAMPLES[0][1]),
    ("C-103", "WhatsApp", "vd@deccanrail.example", "Equipment base frame plate", "SS304", 10.0, 900, 600, 4, 8, "None", 60, 30,
     "SS 304 10 mm thick base plate 900x600, 4 bends, 8 holes, 60 nos"),
    ("C-105", "email", "projects@hebbalpanels.example", "Panel side sheet", "MS-CRCA", 2.0, 1200, 600, 4, 12, "Powder coat", 250, 45,
     "CRCA 2 mm panel side sheet 1200x600, 4 bends, 12 holes, powder coat, qty 250 nos"),
]


def load(path: str):
    rnd = random.Random(6385)
    now = datetime.now().replace(microsecond=0)
    with db.tx(path) as c:
        c.executemany("INSERT INTO customers VALUES(?,?,?,?,?,?)", CUSTOMERS)
        for m in MATERIALS:
            c.execute("INSERT INTO materials VALUES(?,?,?,?,?,?,?,?,?)",
                      (m[0], m[1], m[2], m[3], (now - timedelta(days=2)).isoformat(), m[4], m[5], m[6], m[7]))
        for k, v, label, unit, owner_only in CONFIG:
            c.execute("INSERT INTO config VALUES(?,?,?,?,?,?,?)", (k, v, label, unit, owner_only, now.isoformat(), "seed"))
        for mach, weeks in SHOP.items():
            for i, (cap, booked) in enumerate(weeks):
                c.execute("INSERT INTO shop_load VALUES(?,?,?,?)", (i, mach, cap, booked))
        for pid, text, sender, exp in PARSE_SAMPLES:
            c.execute("INSERT INTO parse_samples VALUES(?,?,?,?)", (pid, text, sender, json.dumps(exp)))
        db.audit(c, "system", "SEED", "database", "Demo data loaded (illustrative, not real GR data)")

        cfg = db.get_config(c)
        mats = {r["code"]: r for r in db.rows(c, "SELECT * FROM materials")}

        # ---- evaluation test set: 40 past jobs with "actual" job-card cost
        for i in range(40):
            code = rnd.choice(["MS-CRCA", "MS-CRCA", "MS-CRCA", "GI", "MS-HR", "SS304", "AL5052"])
            mat = dict(mats[code])
            t = rnd.choice([x for x in [1.0, 1.2, 1.5, 1.6, 2.0, 2.5, 3.0, 4.0, 5.0] if mat["min_t"] <= x <= min(mat["max_t"], mat["max_bend_t"])])
            spec = costing.PartSpec(code, t, rnd.choice([120, 150, 200, 250, 300, 400, 600]),
                                    rnd.choice([60, 80, 100, 150, 200, 300]), rnd.randint(0, 5), rnd.randint(0, 8),
                                    rnd.choice(FINISH), rnd.choice([100, 200, 300, 500, 1000, 2000]))
            mat["rate_per_kg"] = round(mat["rate_per_kg"] * rnd.uniform(0.9, 1.08), 1)  # historical rate
            est = costing.cost_part(spec, mat, cfg).unit_cost
            noise = rnd.gauss(1.0, 0.045)
            if i in (7, 19, 33):
                noise = [1.17, 0.86, 1.13][(7, 19, 33).index(i)]   # jobs that went wrong on the floor
            c.execute("INSERT INTO past_jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (f"JOB-{2401 + i}", (now - timedelta(days=30 + 9 * i)).date().isoformat(), code, t,
                       spec.length_mm, spec.width_mm, spec.bends, spec.holes, spec.finish, spec.qty,
                       mat["rate_per_kg"], round(est * noise, 2), "Costing head + accounts (demo)"))

        # ---- quote history: 24 sent quotes over the last ~90 days
        shop = db.rows(c, "SELECT * FROM shop_load")
        for i in range(24):
            cust = CUSTOMERS[i % len(CUSTOMERS)]
            code = rnd.choice(["MS-CRCA", "MS-CRCA", "GI", "MS-HR", "SS304"])
            mat = mats[code]
            t = rnd.choice([x for x in [1.2, 1.5, 2.0, 2.5, 3.0] if mat["min_t"] <= x <= mat["max_t"]])
            spec = costing.PartSpec(code, t, rnd.choice([150, 200, 300, 400]), rnd.choice([80, 100, 150, 200]),
                                    rnd.randint(1, 4), rnd.randint(2, 6), rnd.choice(FINISH), rnd.choice([200, 300, 500, 1000]))
            margin = rnd.choice([18, 18, 16, 20, 14])
            b = costing.cost_part(spec, mat, cfg, margin)
            lead = costing.earliest_lead_days(b.laser_hrs, b.brake_hrs, shop, spec.finish)["earliest_days"] or 30
            received = now - timedelta(days=95 - i * 3.6, hours=rnd.randint(0, 8))
            sent = received + timedelta(hours=rnd.choice([6, 20, 30, 48, 52, 72, 96, 120]))
            eid, qid = f"ENQ-{1001 + i}", f"Q-{1001 + i}"
            outcome = "WON" if i < 9 else "LOST" if i < 19 else None
            if i >= 19:
                outcome = None
            c.execute("INSERT INTO enquiries VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (eid, received.isoformat(), rnd.choice(["email", "WhatsApp"]), cust[4], cust[0],
                       "(historical)", "Bracket", code, t, spec.length_mm, spec.width_mm, spec.bends, spec.holes,
                       spec.finish, spec.qty, None, None, "manual", "QUOTED", None))
            q = dict(id=qid, version=1, enquiry_id=eid, customer_id=cust[0], material=code, thickness_mm=t,
                     length_mm=spec.length_mm, width_mm=spec.width_mm, bends=spec.bends, holes=spec.holes,
                     finish=spec.finish, qty=spec.qty, unit_price=round(b.unit_price, 2),
                     total=round(b.unit_price, 2) * spec.qty, lead_days=lead, config_version=cfg["_version"])
            h = guards.quote_hash(q)
            status = "SENT" if outcome is None else outcome
            c.execute("""INSERT INTO quotes(id,version,enquiry_id,customer_id,created_at,created_by,material,thickness_mm,
                length_mm,width_mm,bends,holes,finish,qty,unit_cost,unit_price,margin_pct,total,lead_days,earliest_days,
                breakdown,guards,config_version,rate_used,status,approval_route,approved_by,approved_at,approved_hash,
                sent_at,sent_to,outcome,outcome_at,actual_unit_cost,note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (qid, 1, eid, cust[0], (received + timedelta(hours=2)).isoformat(), "costing", code, t,
                       spec.length_mm, spec.width_mm, spec.bends, spec.holes, spec.finish, spec.qty,
                       round(b.unit_cost, 2), q["unit_price"], margin, q["total"], lead, lead,
                       json.dumps(b.as_dict()), "[]", cfg["_version"], mat["rate_per_kg"], status,
                       "OWNER" if margin < 18 else "AUTO", "owner" if margin < 18 else "rule",
                       sent.isoformat(), h, sent.isoformat(), cust[4], outcome,
                       (sent + timedelta(days=10)).isoformat() if outcome else None,
                       round(b.unit_cost * rnd.gauss(1.0, 0.05), 2) if outcome == "WON" else None,
                       "historical (demo)"))

        # ---- open enquiries for the reviewer to work on
        for j, e in enumerate(OPEN_ENQUIRIES):
            c.execute("INSERT INTO enquiries VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (f"ENQ-{1101 + j}", (now - timedelta(hours=5 - j)).isoformat(), e[1], e[2], e[0], e[13],
                       e[3], e[4], e[5], e[6], e[7], e[8], e[9], e[10], e[11], e[12], None, "seed", "NEW", None))
        db.audit(c, "system", "SEED", "history", "24 historical quotes, 40 past jobs, 3 open enquiries")
