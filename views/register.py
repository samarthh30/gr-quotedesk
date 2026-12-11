import pandas as pd
import streamlit as st

from core import db, guards, services as S
from views import ui


def render():
    ui.hero("Quote register & send", "Only approved quotes can be sent; the send step recomputes the version hash and "
            "binds the recipient to the customer's registered domain. Sending is simulated (outbox).",
            ["Act", "Guard", "Observe"])
    with db.tx() as c:
        qs = db.rows(c, "SELECT q.*, c.name cname, c.email cemail FROM quotes q JOIN customers c ON c.id=q.customer_id "
                        "ORDER BY q.created_at DESC")
        out = db.rows(c, "SELECT * FROM outbox ORDER BY id DESC")
        cfg = db.get_config(c)
    df = pd.DataFrame([{k: q[k] for k in ["id", "version", "cname", "material", "thickness_mm", "qty", "unit_price",
                                          "margin_pct", "total", "lead_days", "status", "approval_route", "sent_at"]}
                       for q in qs])
    status = st.multiselect("Filter status", sorted(df["status"].unique()), default=[])
    st.dataframe(df[df["status"].isin(status)] if status else df, hide_index=True, use_container_width=True, height=260)

    actionable = [q for q in qs if q["status"] in ("APPROVED", "SENT", "PENDING_OWNER")]
    if not actionable:
        return
    key = st.selectbox("Open quote", [f"{q['id']} v{q['version']} · {q['status']} · {q['cname']}" for q in actionable])
    q = actionable[[f"{x['id']} v{x['version']} · {x['status']} · {x['cname']}" for x in actionable].index(key)]

    a, b = st.columns([2, 3])
    with a:
        st.markdown(f"**{q['id']} v{q['version']}** — {q['status']}")
        st.markdown(f"Total **{ui.inr(q['total'])}** ({ui.usd(q['total'], cfg['usd_inr'])}) · lead {q['lead_days']} d")
        h_now = guards.quote_hash(q)
        st.code(f"approved: {q['approved_hash'] or '—'}\ncurrent : {h_now}", language=None)
        st.download_button("⬇ Download quote PDF", S.quote_pdf(q["id"], q["version"]), f"{q['id']}_v{q['version']}.pdf",
                           "application/pdf", use_container_width=True)
    with b:
        if q["status"] == "APPROVED":
            st.markdown("##### Send (simulated email)")
            to = st.text_input("To", q["cemail"], key=f"to{q['id']}{q['version']}")
            if st.button("Send quote", type="primary"):
                ui.show_result(S.send_quote(ui.role(), q["id"], q["version"], to), f"Sent to {to} (logged in outbox).")
            with st.expander("🕵️ Insider-attack simulation (demo)"):
                st.caption("Changes the price directly in the database after approval, as someone with DB access "
                           "might. Then try to send: G8 blocks it and alerts the owner.")
                newp = st.number_input("New unit price", 0.0, 1e6, float(q["unit_price"]) * 0.9, 1.0)
                if st.button("Tamper with approved quote"):
                    S.simulate_insider_edit(ui.role(), q["id"], q["version"], round(newp, 2))
                    st.warning("Price edited after approval. Now press Send.")
        elif q["status"] == "SENT":
            st.markdown("##### Record outcome")
            oc = st.radio("Outcome", ["WON", "LOST"], horizontal=True)
            act = st.number_input("Actual unit cost from job card (₹, if won)", 0.0, 1e6, 0.0) if oc == "WON" else None
            if st.button("Save outcome", type="primary"):
                ui.show_result(S.mark_outcome(ui.role(), q["id"], q["version"], oc, act or None), "Outcome recorded.")
        else:
            st.info("Waiting for Owner approval. Sending is blocked until then.")

    st.markdown("##### Outbox (simulated sends)")
    st.dataframe(pd.DataFrame(out) if out else pd.DataFrame(columns=["ts", "quote_id", "to_addr"]),
                 hide_index=True, use_container_width=True)
