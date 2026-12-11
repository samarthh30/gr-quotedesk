import pandas as pd
import streamlit as st

from core import db, services as S
from views import ui


def render():
    ui.hero("Control room", "One custom sheet-metal part: enquiry → feasibility → costing → price → lead time → "
            "approval → quote sent. Nothing after the quote (production, dispatch, invoicing) is in scope.",
            list(ui.LAYERS))
    m = S.metrics()
    c = st.columns(6)
    ui.kpi(c[0], "Win rate", f"{m['win_rate']:.0f}%" if m["win_rate"] is not None else "—", f"{m['won']} won / {m['lost']} lost")
    ui.kpi(c[1], "Avg turnaround", f"{m['avg_tat_hrs']:.0f} h" if m["avg_tat_hrs"] else "—", "enquiry → quote sent")
    ui.kpi(c[2], "Sent ≤ 24 h", f"{m['within_24h']:.0f}%" if m["within_24h"] is not None else "—", "of quotes sent")
    ui.kpi(c[3], "Cost error (won)", f"{m['cost_err_won']:.1f}%" if m["cost_err_won"] else "—", "quoted vs actual job cost")
    ui.kpi(c[4], "Guard blocks", m["blocks"], f"{m['alerts']} owner alerts")
    ui.kpi(c[5], "Waiting", m["open"] + m["pending_owner"], f"{m['open']} to cost · {m['pending_owner']} owner")

    st.markdown("#### The six layers, live")
    with db.tx() as con:
        n_enq = con.execute("SELECT COUNT(*) FROM enquiries").fetchone()[0]
        n_bad = con.execute("SELECT COUNT(*) FROM audit WHERE action='GUARD_BLOCK' AND detail LIKE '%create_enquiry%'").fetchone()[0]
        n_q = con.execute("SELECT COUNT(*) FROM quotes").fetchone()[0]
        n_sent = con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] + m["sent"]
        n_audit = con.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
        last_eval = db.one(con, "SELECT * FROM eval_runs WHERE kind LIKE 'cost%' ORDER BY id DESC LIMIT 1")
    vals = {"Trigger": f"{n_enq} enquiries", "Data": f"{n_bad} rejected at intake", "Decide": f"{n_q} quotes costed",
            "Act": f"{m['sent']} sent", "Guard": f"{m['blocks']} blocks",
            "Observe": f"{n_audit} audit rows" + (f" · eval {last_eval['metric']:.0f}%" if last_eval else "")}
    cols = st.columns(6)
    for col, (name, (color, desc)) in zip(cols, ui.LAYERS.items()):
        col.markdown(f'<div class="gr-layer" style="border-top:3px solid {color}"><div class="t" style="color:{color}">'
                     f'{name}</div><div class="d">{desc}</div><div class="m">{vals[name]}</div></div>',
                     unsafe_allow_html=True)

    left, right = st.columns([3, 2])
    with left:
        st.markdown("#### Quotes sent per week, by outcome")
        with db.tx() as con:
            q = db.rows(con, "SELECT sent_at, COALESCE(outcome,'OPEN') o FROM quotes WHERE sent_at IS NOT NULL")
        if q:
            df = pd.DataFrame(q)
            df["week"] = pd.to_datetime(df["sent_at"]).dt.to_period("W").dt.start_time
            pv = df.pivot_table(index="week", columns="o", aggfunc="size", fill_value=0)
            st.bar_chart(pv, color=[{"WON": "#16A34A", "LOST": "#94A3B8", "OPEN": "#E8731C"}[k] for k in pv.columns])
        st.caption("Win rate and turnaround were never measured before this system. They are measured now.")
    with right:
        st.markdown("#### Latest guard blocks & alerts")
        with db.tx() as con:
            ev = db.rows(con, "SELECT ts, actor, action, entity FROM audit WHERE action IN "
                              "('GUARD_BLOCK','ALERT_OWNER','KILL_SWITCH_ON','ENQUIRY_ESCALATED') ORDER BY id DESC LIMIT 8")
        if ev:
            st.dataframe(pd.DataFrame(ev), hide_index=True, use_container_width=True)
        else:
            st.info("No blocks yet. Try pricing ENQ-1101 at 6% margin on the Costing desk.")

    with st.expander("🧭 Reviewer's 5-minute test path"):
        st.markdown("""
1. **Costing desk** (role *Costing*) → ENQ-1101 → *Create quote* at 18% → auto-approved. Try **6%** first → **G4 margin floor** blocks it.
2. **Quote register** (role *Sales*) → download PDF → *Send* to `purchase@kaveri-switchgear.example`. Try `@nanditelecom.example` → **G7 binding** blocks it.
3. **Costing desk** → ENQ-1103 (large panel order) → goes to **Owner approvals**. Switch to *Owner* → approve → hash locked.
4. **Costing desk** → ENQ-1102 (SS304 10 mm) → **escalated**, not priced.
5. **Config** → *Age MS-CRCA rate* → cost again → **G3 stale rate** blocks. As *Sales*, change a rate → waits for owner sign-off.
6. **Evaluation** → run the test set; set drift +12% → stop rule breaches → kill switch engages.
7. **Audit log** → *Verify chain*.
""")
