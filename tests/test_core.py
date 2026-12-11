"""Part 7 test suite. TC1–TC5 are the five core test cases in the report;
the rest check each remaining guard. Run:  pytest -v
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from core import db, services as S, seed  # noqa: E402


@pytest.fixture()
def P(tmp_path):
    path = str(tmp_path / "t.db")
    db.init(path, force=True)
    return path


def q(P, qid, ver=1):
    with db.tx(P) as c:
        return db.one(c, "SELECT * FROM quotes WHERE id=? AND version=?", (qid, ver))


def actions(P):
    with db.tx(P) as c:
        return [r["action"] for r in db.rows(c, "SELECT action FROM audit ORDER BY id")]


# --------------------------------------------------------------- TC1 happy path
def test_TC1_happy_path_enquiry_to_sent_pdf(P):
    text, sender = seed.PARSE_SAMPLES[0][1], seed.PARSE_SAMPLES[0][2]
    parsed = S.read_enquiry_text(text, sender, P)
    f = parsed["fields"]
    assert f["customer_id"] == "C-101" and f["material"] == "MS-CRCA" and f["thickness_mm"] == 2.0
    assert f["qty"] == 500 and f["bends"] == 4 and f["finish"] == "Powder coat"
    f["part_name"] = "U-bracket"
    r = S.create_enquiry("Sales", f, text, sender, "email", parsed["source"], P)
    assert r["ok"], r
    eid = r["enquiry_id"]
    pv = S.preview_quote(eid, 18, None, P)
    r = S.create_quote("Costing", eid, 18, pv["promised_days"], P)
    assert r["ok"] and r["status"] == "APPROVED", r          # auto-approved by rule
    qq = q(P, r["quote_id"])
    assert abs(qq["unit_price"] - 132.81) < 0.01                # matches the worked example in Part 4
    pdf = S.quote_pdf(r["quote_id"], 1, P)
    assert pdf[:4] == b"%PDF" and len(pdf) > 1500
    s = S.send_quote("Sales", r["quote_id"], 1, "purchase@kaveri-switchgear.example", P)
    assert s["ok"], s
    assert q(P, r["quote_id"])["status"] == "SENT"
    a = actions(P)
    for ev in ["ENQUIRY_CREATED", "QUOTE_CREATED", "QUOTE_AUTO_APPROVED", "QUOTE_SENT"]:
        assert ev in a


# --------------------------------------------------------------- TC2 margin floor
def test_TC2_below_margin_quote_blocked(P):
    r = S.create_quote("Costing", "ENQ-1101", 6, 40, P)          # floor is 10%
    assert not r["ok"] and r["status"] == "BLOCKED"
    assert any(g["code"] == "G4-MARGIN-FLOOR" and g["severity"] == "BLOCK" for g in r["guards"])
    assert q(P, "Q-1101") is None                                   # nothing written
    assert "GUARD_BLOCK" in actions(P)
    r2 = S.create_quote("Owner", "ENQ-1101", 6, 40, P)              # owner cannot bypass either
    assert not r2["ok"]


# --------------------------------------------------------------- TC3 stale steel rate
def test_TC3_stale_steel_rate_blocked(P):
    S.make_rate_stale("Owner", "MS-CRCA", 10, P)
    r = S.create_quote("Costing", "ENQ-1101", 18, 40, P)
    assert not r["ok"]
    assert any(g["code"] == "G3-STALE-RATE" for g in r["guards"])
    up = S.request_config_change("Owner", "rate:MS-CRCA", "70", "Dealer rate today", P)
    assert up["status"] == "APPLIED"
    r = S.create_quote("Costing", "ENQ-1101", 18, 40, P)
    assert r["ok"], r


# --------------------------------------------------------------- TC4 owner approval
def test_TC4_large_quote_routed_to_owner(P):
    pv = S.preview_quote("ENQ-1103", 18, None, P)
    assert pv["total"] > 200000
    r = S.create_quote("Costing", "ENQ-1103", 18, max(pv["promised_days"], 45), P)
    assert r["ok"] and r["status"] == "PENDING_OWNER"
    blocked = S.send_quote("Sales", r["quote_id"], 1, "projects@hebbalpanels.example", P)
    assert not blocked["ok"]                                        # cannot send before approval
    assert not S.approve_quote("Sales", r["quote_id"], 1, True, "", P)["ok"]   # wrong role
    ok = S.approve_quote("Owner", r["quote_id"], 1, True, "Key account", P)
    assert ok["ok"] and len(ok["hash"]) == 64
    assert S.send_quote("Sales", r["quote_id"], 1, "projects@hebbalpanels.example", P)["ok"]


# --------------------------------------------------------------- TC5 infeasible spec
def test_TC5_infeasible_spec_escalated_not_priced(P):
    r = S.create_quote("Costing", "ENQ-1102", 18, 40, P)            # SS304 10 mm, beyond 6 mm limit
    assert not r["ok"] and r["status"] == "ESCALATED"
    assert any(g["code"] == "G2-THICKNESS" for g in r["guards"])
    assert q(P, "Q-1102") is None
    with db.tx(P) as c:
        assert db.one(c, "SELECT status FROM enquiries WHERE id='ENQ-1102'")["status"] == "ESCALATED"
    assert S.resolve_escalation("Owner", "ENQ-1102", "REGRET", "Beyond capability", P)["ok"]


# --------------------------------------------------------------- supporting guard tests
def test_G6_lead_time_cannot_be_promised_early(P):
    pv = S.preview_quote("ENQ-1101", 18, None, P)
    r = S.create_quote("Costing", "ENQ-1101", 18, pv["promised_days"] - 3, P)
    assert not r["ok"] and any(g["code"] == "G6-LEADTIME" for g in r["guards"])


def test_G7_wrong_customer_domain_blocked(P):
    pv = S.preview_quote("ENQ-1101", 18, None, P)
    r = S.create_quote("Costing", "ENQ-1101", 18, pv["promised_days"], P)
    s = S.send_quote("Sales", r["quote_id"], 1, "purchase@nanditelecom.example", P)
    assert not s["ok"] and any(g["code"] == "G7-BINDING" and g["severity"] == "BLOCK" for g in s["guards"])


def test_G8_insider_edit_after_approval_blocked(P):
    pv = S.preview_quote("ENQ-1101", 18, None, P)
    r = S.create_quote("Costing", "ENQ-1101", 18, pv["promised_days"], P)
    S.simulate_insider_edit("Sales", r["quote_id"], 1, 99.0, P)
    s = S.send_quote("Sales", r["quote_id"], 1, "purchase@kaveri-switchgear.example", P)
    assert not s["ok"] and any(g["code"] == "G8-LOCK" and g["severity"] == "BLOCK" for g in s["guards"])
    assert "ALERT_OWNER" in actions(P)


def test_G9_config_change_needs_owner_signoff(P):
    r = S.request_config_change("Sales", "rate:MS-CRCA", "55", "friend's order", P)
    assert r["status"] == "PENDING" and r["alert"]                  # -19% flagged
    with db.tx(P) as c:
        assert db.one(c, "SELECT rate_per_kg FROM materials WHERE code='MS-CRCA'")["rate_per_kg"] == 68.0
    assert not S.decide_config_change("Costing", r["change_id"], True, P)["ok"]
    assert S.decide_config_change("Owner", r["change_id"], False, P)["ok"]


def test_G0_kill_switch_stops_everything_and_only_owner_releases(P):
    assert S.set_kill_switch("Sales", True, "test", P)["ok"]
    r = S.create_quote("Costing", "ENQ-1101", 18, 40, P)
    assert not r["ok"] and any(g["code"] == "G0-KILL" for g in r["guards"])
    assert not S.set_kill_switch("Sales", False, "", P)["ok"]
    assert S.set_kill_switch("Owner", False, "resolved", P)["ok"]


def test_evaluation_baseline_passes_and_drift_breaches(P):
    base = S.run_cost_eval("Owner", 0, P)
    assert base["n"] == 40 and not base["breached"], base["metric"]
    bad = S.run_cost_eval("Owner", 12, P)
    assert bad["breached"]
    with db.tx(P) as c:
        assert db.get_config(c)["kill_switch"] == "ON"              # stop rule engaged the kill switch


def test_parser_eval_rules_meet_threshold(P):
    r = S.run_parse_eval("Owner", P)
    assert r["accuracy"] >= r["threshold"], r["detail"]


def test_audit_chain_detects_tampering(P):
    S.create_quote("Costing", "ENQ-1101", 6, 40, P)
    with db.tx(P) as c:
        assert db.verify_audit_chain(c)[0]
        c.execute("UPDATE audit SET detail='edited' WHERE id=2")
    with db.tx(P) as c:
        ok, bad = db.verify_audit_chain(c)
        assert not ok and bad == 2
