import json

import pandas as pd
import streamlit as st

from core import db, services as S
from views import ui


def render():
    ui.hero("Owner approvals", "Quotes above the value limit or below target margin, infeasible enquiries, and config "
            "changes requested by others all wait here. Approval locks the quote with a SHA-256 version hash.",
            ["Guard", "Decide"])
    if ui.role() != "Owner":
        st.info("You are viewing as **{}**. Switch to **Owner** in the sidebar to act; the buttons will refuse "
                "other roles server-side anyway.".format(ui.role()))
    with db.tx() as c:
        pend = db.rows(c, "SELECT * FROM quotes WHERE status='PENDING_OWNER' ORDER BY created_at")
        esc = db.rows(c, "SELECT * FROM enquiries WHERE status='ESCALATED'")
        chg = db.rows(c, "SELECT * FROM config_changes WHERE status='PENDING' ORDER BY id")
        custs = {r["id"]: r["name"] for r in db.rows(c, "SELECT id,name FROM customers")}
        cfg = db.get_config(c)

    t1, t2, t3 = st.tabs([f"Quotes ({len(pend)})", f"Escalated enquiries ({len(esc)})", f"Config sign-off ({len(chg)})"])
    with t1:
        if not pend:
            st.success("Queue empty.")
        for q in pend:
            with st.container(border=True):
                a, b = st.columns([3, 2])
                a.markdown(f"**{q['id']} v{q['version']}** · {custs[q['customer_id']]} · {q['material']} "
                           f"{q['thickness_mm']:g} mm · {q['qty']} pcs")
                a.markdown(f"Unit cost {ui.inr(q['unit_cost'])} → price **{ui.inr(q['unit_price'])}** · margin "
                           f"**{q['margin_pct']:.1f}%** · total **{ui.inr(q['total'])}** ({ui.usd(q['total'], cfg['usd_inr'])}) "
                           f"· lead {q['lead_days']} d (earliest {q['earliest_days']} d)")
                ui.guard_cards([g for g in json.loads(q["guards"]) if g["severity"] != "OK"])
                note = b.text_input("Note", key=f"n{q['id']}{q['version']}")
                c1, c2 = b.columns(2)
                if c1.button("Approve & lock", key=f"a{q['id']}{q['version']}", type="primary"):
                    ui.show_result(S.approve_quote(ui.role(), q["id"], q["version"], True, note), "Approved and hash-locked.")
                if c2.button("Reject", key=f"r{q['id']}{q['version']}"):
                    ui.show_result(S.approve_quote(ui.role(), q["id"], q["version"], False, note), "Rejected; enquiry back to Costing.")
    with t2:
        st.caption("The system refuses to price these. Deciding to outsource, buy new tooling or decline is "
                   "deliberately left with a human.")
        if not esc:
            st.success("Nothing escalated.")
        for e in esc:
            with st.container(border=True):
                st.markdown(f"**{e['id']}** · {custs.get(e['customer_id'])} · {e['material']} {e['thickness_mm']:g} mm "
                            f"· {e['length_mm']:g}×{e['width_mm']:g} · {e['bends']} bends · {e['qty']} pcs")
                st.markdown(f'<div class="gr-guard gr-ESCALATE">⚠️ {e["note"]}</div>', unsafe_allow_html=True)
                note = st.text_input("Decision note", key=f"en{e['id']}")
                c1, c2 = st.columns(2)
                if c1.button("Send regret (decline)", key=f"rg{e['id']}"):
                    ui.show_result(S.resolve_escalation(ui.role(), e["id"], "REGRET", note), "Marked REGRET.")
                if c2.button("Quote manually outside system", key=f"mq{e['id']}"):
                    ui.show_result(S.resolve_escalation(ui.role(), e["id"], "MANUAL", note), "Marked MANUAL_QUOTE.")
    with t3:
        if not chg:
            st.success("No pending changes.")
        for ch in chg:
            with st.container(border=True):
                st.markdown(f"**#{ch['id']} {ch['target']}**: {ch['old_value']} → **{ch['new_value']}** · by "
                            f"{ch['requested_by']} · “{ch['reason']}”")
                if ch["alert"]:
                    st.markdown(f'<div class="gr-guard gr-BLOCK">🚨 <b>ALERT</b>{ch["alert"]}</div>', unsafe_allow_html=True)
                c1, c2 = st.columns(2)
                if c1.button("Sign off", key=f"cs{ch['id']}", type="primary"):
                    ui.show_result(S.decide_config_change(ui.role(), ch["id"], True), "Applied.")
                if c2.button("Reject", key=f"cr{ch['id']}"):
                    ui.show_result(S.decide_config_change(ui.role(), ch["id"], False), "Rejected.")
