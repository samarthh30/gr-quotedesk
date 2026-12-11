import pandas as pd
import streamlit as st

from core import db, services as S
from views import ui


def render():
    ui.hero("Evaluation", "Re-cost 40 past jobs with today's rules and compare with the actual job-card cost. If too "
            "many are off, the system stops itself.", ["Observe", "Guard"])
    with db.tx() as c:
        cfg = db.get_config(c)
        runs = db.rows(c, "SELECT ts, actor, kind, n, metric, threshold, breached FROM eval_runs ORDER BY id DESC LIMIT 12")
    st.markdown(f"**Stop rule:** halt if more than **{cfg['eval_max_outside_pct']}%** of test jobs have estimated cost "
                f"off by more than **±{cfg['eval_tolerance_pct']}%** from actual. Breach → kill switch engages "
                f"automatically. Each job is re-costed at the steel rate *of its own date*, so this tests the cost "
                f"model, not steel-price movement.")
    a, b = st.columns([2, 1])
    drift = a.slider("Stress scenario: shop costs drift vs. the model (%)", -20, 20, 0,
                     help="Simulates the floor getting more expensive (power, labour, rejects) while the rates stay put.")
    if b.button("▶ Run cost test set", type="primary", use_container_width=True):
        st.session_state["eval"] = S.run_cost_eval(ui.role(), drift)
    if b.button("▶ Run enquiry-reader test set", use_container_width=True):
        st.session_state["peval"] = S.run_parse_eval(ui.role())

    r = st.session_state.get("eval")
    if r:
        c = st.columns(4)
        ui.kpi(c[0], "Jobs tested", r["n"], "seeded past jobs (demo)")
        ui.kpi(c[1], "Outside ±tol", f"{r['outside']}", f"±{r['tolerance']:.0f}%")
        ui.kpi(c[2], "Stop metric", f"{r['metric']:.1f}%", f"threshold {r['threshold']:.0f}%")
        ui.kpi(c[3], "Verdict", "⛔ STOP" if r["breached"] else "✅ PASS",
               "kill switch engaged" if r["breached"] else "keep running")
        df = pd.DataFrame(r["detail"])
        st.markdown("###### Error per job (estimated vs actual, %)")
        st.bar_chart(df.set_index("job")["error_pct"], color="#E8731C")
        st.dataframe(df, hide_index=True, use_container_width=True, height=260)
    p = st.session_state.get("peval")
    if p:
        st.markdown(f"###### Enquiry reader: **{p['accuracy']:.1f}%** of critical fields correct on {p['n']} labelled "
                    f"messages (threshold {p['threshold']:.0f}%) · model calls used: {p['model_calls']} → "
                    f"{'⛔ BELOW THRESHOLD' if p['breached'] else '✅ PASS'}")
        st.dataframe(pd.DataFrame(p["detail"]), hide_index=True, use_container_width=True)
    st.markdown("##### Run history")
    st.dataframe(pd.DataFrame(runs) if runs else pd.DataFrame(columns=["ts", "kind", "metric"]), hide_index=True,
                 use_container_width=True)
