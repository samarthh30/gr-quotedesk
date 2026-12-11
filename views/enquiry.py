import pandas as pd
import streamlit as st

from core import db, seed, services as S, parser
from views import ui

FINISHES = ["Powder coat", "Zinc plating", "None"]


def render():
    ui.hero("New enquiry", "Paste the customer's email or WhatsApp text. The reader fills the fields; you confirm them. "
            "The customer is matched by the sender's email domain, never by what the text claims.",
            ["Trigger", "Data", "Guard"])
    with db.tx() as c:
        customers = db.rows(c, "SELECT * FROM customers")
        materials = [r["code"] for r in db.rows(c, "SELECT code FROM materials")]

    key_note = "Model reader ON (API key found)" if parser._api_key() else \
        "No API key on this deployment → deterministic rule reader (same validation applies)"
    st.caption(f"🔎 {key_note}")

    left, right = st.columns([1, 1])
    with left:
        st.markdown("##### 1 · Incoming message")
        samples = {f"{s[0]} · {s[1][:60]}…": s for s in seed.PARSE_SAMPLES}
        pick = st.selectbox("Load a sample enquiry (optional)", ["—"] + list(samples))
        if pick != "—" and st.session_state.get("_last_pick") != pick:
            st.session_state["enq_text"] = samples[pick][1]
            st.session_state["enq_sender"] = samples[pick][2]
            st.session_state["_last_pick"] = pick
        channel = st.radio("Channel", ["email", "WhatsApp"], horizontal=True)
        sender = st.text_input("Sender email", key="enq_sender", placeholder="buyer@customer.example")
        text = st.text_area("Message", key="enq_text", height=150)
        if st.button("Read enquiry →", type="primary", disabled=not text):
            st.session_state["parsed"] = S.read_enquiry_text(text, sender)
    with right:
        st.markdown("##### 2 · Confirm fields")
        p = st.session_state.get("parsed")
        if not p:
            st.info("Read an enquiry first, or fill the form manually after reading an empty message.")
            return
        f = p["fields"]
        st.caption(f"Read by **{p['source']}** · {p['note']} · {p['customer_note']}"
                   + (f" · dropped keys: {p['dropped_keys']}" if p["dropped_keys"] else ""))
        with st.form("confirm"):
            ids = [c["id"] for c in customers]
            cust = st.selectbox("Customer (from sender domain)", ["— not matched —"] + ids,
                                index=(ids.index(f["customer_id"]) + 1) if f.get("customer_id") in ids else 0,
                                format_func=lambda x: x if x.startswith("—") else
                                f"{x} · {next(c['name'] for c in customers if c['id'] == x)}")
            part = st.text_input("Part name", f.get("part_name") or "")
            a, b, cc = st.columns(3)
            mat = a.selectbox("Material", ["—"] + materials,
                              index=(materials.index(f["material"]) + 1) if f.get("material") in materials else 0)
            t = b.number_input("Thickness (mm)", 0.0, 50.0, float(f.get("thickness_mm") or 0.0), 0.1)
            qty = cc.number_input("Quantity", 0, 100000, int(f.get("qty") or 0), 10)
            a, b, cc = st.columns(3)
            L = a.number_input("Blank length (mm)", 0.0, 6000.0, float(f.get("length_mm") or 0.0), 10.0)
            W = b.number_input("Blank width (mm)", 0.0, 3000.0, float(f.get("width_mm") or 0.0), 10.0)
            fin = cc.selectbox("Finish", FINISHES, index=FINISHES.index(f.get("finish", "None")))
            a, b, cc = st.columns(3)
            bends = a.number_input("Bends", 0, 40, int(f.get("bends") or 0))
            holes = b.number_input("Holes", 0, 200, int(f.get("holes") or 0))
            req = cc.number_input("Customer needs in (days, 0 = not stated)", 0, 365, int(f.get("required_days") or 0))
            sub = st.form_submit_button("Validate & log enquiry", type="primary")
        if sub:
            data = {"customer_id": None if cust.startswith("—") else cust, "part_name": part,
                    "material": None if mat == "—" else mat, "thickness_mm": t, "qty": qty, "length_mm": L,
                    "width_mm": W, "finish": fin, "bends": bends, "holes": holes, "required_days": req or None}
            res = S.create_enquiry(ui.role(), data, text, sender, channel, p["source"])
            ui.show_result(res, f"Logged {res.get('enquiry_id')}. Next: Costing desk.")

    st.markdown("##### Enquiry inbox")
    with db.tx() as c:
        df = pd.DataFrame(db.rows(c, "SELECT id, received_at, channel, customer_id, part_name, material, thickness_mm, "
                                     "qty, finish, parsed_by, status FROM enquiries ORDER BY received_at DESC LIMIT 15"))
    st.dataframe(df, hide_index=True, use_container_width=True)
