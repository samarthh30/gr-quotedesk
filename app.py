"""GR QuoteDesk — enquiry-to-quote automation for one custom sheet-metal part.
BUAN/MIS 6385 Final Assignment ("The Teardown"). Run:  streamlit run app.py
"""
import streamlit as st

from core import db, services as S
from views import ui, overview, enquiry, costing_desk, approvals, register, config_page, evaluation, audit_page

st.set_page_config(page_title="GR QuoteDesk", page_icon="🛠️", layout="wide")


@st.cache_resource
def _boot():
    db.init()
    return True


_boot()
ui.css()
st.logo("assets/logo.svg", size="large", icon_image="assets/icon.svg")

with st.sidebar:
    st.markdown('<div class="gr-brand"><div class="s">BANGALORE · ISO 9001:2015 · ENQUIRY-TO-QUOTE</div></div>',
                unsafe_allow_html=True)
    st.session_state.setdefault("role", "Sales")
    st.radio("Acting as (demo role switcher)", ["Sales", "Costing", "Owner"], key="role",
             help="No real logins in the demo. Each role can only do what services.py permits.")
    st.caption({"Sales": "Logs enquiries · sends approved quotes · marks won/lost",
                "Costing": "Costs & prices enquiries · requests rate changes",
                "Owner": "Approves quotes · signs off config · releases kill switch"}[ui.role()])
    st.divider()
    with db.tx() as c:
        ks = db.get_config(c)["kill_switch"]
    st.markdown(f"**Kill switch:** {'🔴 ON' if ks == 'ON' else '🟢 OFF'}")
    if ks == "OFF":
        reason = st.text_input("Reason to stop", placeholder="e.g. steel price spike", key="ks_reason")
        if st.button("⛔ STOP automated quoting", use_container_width=True):
            S.set_kill_switch(ui.role(), True, reason or "no reason given")
            st.rerun()
    else:
        if st.button("Release kill switch (Owner only)", use_container_width=True):
            r = S.set_kill_switch(ui.role(), False, "released from sidebar")
            if not r["ok"]:
                st.error("Only the Owner can release the kill switch.")
            else:
                st.rerun()
    st.divider()
    if ui.role() == "Owner" and st.button("↺ Reset demo data", use_container_width=True):
        db.init(force=True)
        st.rerun()
    st.caption("All customers, rates and history are illustrative demo data.")

pages = {
    "Overview": [st.Page(overview.render, title="Control room", icon="🏭", default=True)],
    "Workflow": [
        st.Page(enquiry.render, title="1 · New enquiry", icon="📥", url_path="enquiry"),
        st.Page(costing_desk.render, title="2 · Costing desk", icon="🧮", url_path="costing"),
        st.Page(approvals.render, title="3 · Owner approvals", icon="✅", url_path="approvals"),
        st.Page(register.render, title="4 · Quote register & send", icon="📤", url_path="register"),
    ],
    "Control": [
        st.Page(config_page.render, title="Config & rates", icon="⚙️", url_path="config"),
        st.Page(evaluation.render, title="Evaluation", icon="🧪", url_path="evaluation"),
        st.Page(audit_page.render, title="Audit log", icon="📜", url_path="audit"),
    ],
}
st.navigation(pages).run()
