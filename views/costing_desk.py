import pandas as pd
import streamlit as st

from core import db, services as S
from views import ui


def render():
    ui.hero("Costing desk", "Every rupee comes from a formula and an owner-signed rate. The margin and promised lead "
            "time are the only inputs here, and both are checked by guards before anything is saved.",
            ["Decide", "Guard"])
    with db.tx() as c:
        enq = db.rows(c, "SELECT * FROM enquiries WHERE status IN ('NEW','COSTED') ORDER BY received_at DESC")
        cfg = db.get_config(c)
    if not enq:
        st.info("No open enquiries. Log one on the New enquiry page.")
        return
    labels = {e["id"]: f"{e['id']} · {e['customer_id']} · {e['part_name']} · {e['material']} {e['thickness_mm']:g} mm "
                       f"· {e['qty']} pcs · {e['status']}" for e in enq}
    eid = st.selectbox("Enquiry", list(labels), format_func=labels.get)
    e = next(x for x in enq if x["id"] == eid)
    with st.expander("Original message"):
        st.write(e["raw_text"] or "—")

    a, b = st.columns(2)
    margin = a.slider("Margin (markup on cost, %)", 0.0, 40.0, float(cfg["margin_target_pct"]), 0.5,
                      help=f"Target {cfg['margin_target_pct']}% · floor {cfg['margin_floor_pct']}% (hard stop)")
    base = S.preview_quote(eid, margin, None)
    earliest = (base.get("earliest") or {}).get("earliest_days")
    promised = b.number_input("Promised lead time (days)", 1, 120, int(earliest or 30),
                              help="Defaults to the earliest date the shop schedule allows.")
    pv = S.preview_quote(eid, margin, promised)
    bd = pv.get("breakdown")

    left, right = st.columns([3, 2])
    with left:
        st.markdown("##### Cost build-up (per piece)")
        if bd:
            rate = cfg["usd_inr"]
            mat = pv["material"]
            rows = [
                ("Blank weight", f"{bd.blank_kg:.3f} kg", f"{e['length_mm']:g}×{e['width_mm']:g}×{e['thickness_mm']:g} mm × {mat['density']:.0f} kg/m³"),
                ("Gross weight (with scrap)", f"{bd.gross_kg:.3f} kg", f"× (1 + {cfg['scrap_pct']}% scrap/nesting)"),
                ("Material", ui.inr(bd.material), f"gross kg × ₹{mat['rate_per_kg']}/kg"),
                ("Laser cutting", ui.inr(bd.laser), f"{bd.cut_m:.2f} m × ₹{cfg['laser_rate_per_m_mm']}/m/mm × {e['thickness_mm']:g} mm × {mat['cut_mult']} + {1 + int(e['holes'] or 0)} pierces × ₹{cfg['pierce_rate']}"),
                ("Bending", ui.inr(bd.bending), f"{e['bends']} bends × ₹{cfg['bend_rate']}"),
                ("Finish", ui.inr(bd.finish), e["finish"]),
                ("Set-up share", ui.inr(bd.setup_per_pc), f"₹{cfg['setup_per_batch']} ÷ {e['qty']} pcs"),
                ("Factory cost", ui.inr(bd.factory_cost), "sum of the above"),
                ("Overhead", ui.inr(bd.overhead), f"{cfg['overhead_pct']}% of factory cost"),
                ("Packing", ui.inr(bd.packing), f"{cfg['packing_pct']}%"),
                ("UNIT COST", ui.inr(bd.unit_cost), ui.usd(bd.unit_cost, rate)),
                ("UNIT PRICE", ui.inr(pv["unit_price"]), f"cost × (1 + {margin}%) · {ui.usd(pv['unit_price'], rate)}"),
                ("QUOTE TOTAL", ui.inr(pv["total"]), f"× {e['qty']} pcs · {ui.usd(pv['total'], rate)}"),
            ]
            st.dataframe(pd.DataFrame(rows, columns=["Line", "Amount", "Formula / assumption"]),
                         hide_index=True, use_container_width=True, height=490)
            ea = pv["earliest"]
            st.caption(f"⏱ Machine load: laser {bd.laser_hrs:.1f} h, press brake {bd.brake_hrs:.1f} h → "
                       f"earliest {ea['earliest_days']} days ({ea['reason']}).")
        else:
            st.warning("Cannot cost: the enquiry data failed validation.")
    with right:
        st.markdown("##### Guard checks (live)")
        ui.guard_cards(pv["results"])
        st.markdown("")
        if st.button("Create quote", type="primary", use_container_width=True):
            res = S.create_quote(ui.role(), eid, margin, int(promised))
            if res.get("ok"):
                st.success(f"{res['quote_id']} v{res['version']} created → **{res['status']}**"
                           + (f" · hash {res['hash'][:12]}…" if res["status"] == "APPROVED" else ""))
                st.caption("Auto-approved by rule (value and margin within limits)." if res["status"] == "APPROVED"
                           else "Waiting in the Owner approval queue.")
            else:
                ui.show_result(res, "")
