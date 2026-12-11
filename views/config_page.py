from datetime import datetime

import pandas as pd
import streamlit as st

from core import db, services as S
from views import ui


def render():
    ui.hero("Config & rates", "The settings that decide every price. Owner changes apply at once and are logged; anyone "
            "else's change waits for owner sign-off. Lowering the margin floor or moving a steel rate >10% raises an alert.",
            ["Guard", "Data", "Observe"])
    with db.tx() as c:
        cfg_rows = db.rows(c, "SELECT * FROM config WHERE key!='kill_switch' ORDER BY owner_only DESC, key")
        mats = db.rows(c, "SELECT * FROM materials")
        hist = db.rows(c, "SELECT * FROM config_changes ORDER BY id DESC")
        cfg = db.get_config(c)

    st.markdown("##### Steel & material rates")
    now = datetime.now()
    mt = pd.DataFrame([{"Code": m["code"], "Material": m["name"], "₹/kg": m["rate_per_kg"],
                        "$/kg": round(m["rate_per_kg"] / float(cfg["usd_inr"]), 3),
                        "Updated": m["rate_updated_at"],
                        "Age (days)": round((now - datetime.fromisoformat(m["rate_updated_at"])).total_seconds() / 86400, 1),
                        "Fresh?": "✅" if (now - datetime.fromisoformat(m["rate_updated_at"])).days <= float(cfg["rate_max_age_days"])
                        else "⛔ STALE", "Thickness range (mm)": f"{m['min_t']}–{m['max_t']}",
                        "Max bend t": m["max_bend_t"]} for m in mats])
    st.dataframe(mt, hide_index=True, use_container_width=True)

    a, b = st.columns(2)
    with a.form("chg"):
        st.markdown("**Change a setting**")
        targets = [f"rate:{m['code']}" for m in mats] + [f"config:{r['key']}" for r in cfg_rows]
        tgt = st.selectbox("Setting", targets)
        cur = (next(str(m["rate_per_kg"]) for m in mats if f"rate:{m['code']}" == tgt) if tgt.startswith("rate")
               else next(r["value"] for r in cfg_rows if f"config:{r['key']}" == tgt))
        st.caption(f"Current value: {cur}")
        nv = st.text_input("New value", cur)
        reason = st.text_input("Reason (required)", placeholder="e.g. dealer price list 11-Dec")
        go = st.form_submit_button("Apply" if ui.role() == "Owner" else "Request change (needs owner sign-off)",
                                   type="primary")
    if go:
        if not reason:
            a.error("A reason is required.")
        else:
            r = S.request_config_change(ui.role(), tgt, nv, reason)
            with a:
                ui.show_result(r, f"{r.get('status')}" + (f" — 🚨 {r['alert']}" if r.get("alert") else ""))
    with b:
        st.markdown("**Demo helper — test the stale-rate guard**")
        code = st.selectbox("Material", [m["code"] for m in mats])
        if st.button(f"Age {code} rate by 10 days"):
            S.make_rate_stale(ui.role(), code, 10)
            st.warning(f"{code} rate is now 10 days old. Costing with it will be blocked by G3.")
        st.caption("Rate freshness limit: " + cfg["rate_max_age_days"] + " days. Quotes are valid for the same "
                   "number of days, so a quote can never outlive the rate it was built on.")

    st.markdown("##### All settings")
    st.dataframe(pd.DataFrame([{"Setting": r["label"], "Key": r["key"], "Value": r["value"], "Unit": r["unit"],
                                "Owner-critical": "★" if r["owner_only"] else "", "Last changed": r["updated_at"],
                                "By": r["updated_by"]} for r in cfg_rows]), hide_index=True, use_container_width=True)
    st.markdown("##### Change history")
    st.dataframe(pd.DataFrame(hist) if hist else pd.DataFrame(columns=["target", "status"]), hide_index=True,
                 use_container_width=True)
