import pandas as pd
import streamlit as st

from core import db
from views import ui


def render():
    ui.hero("Audit log", "Append-only and hash-chained: each row's hash includes the previous row's hash, so editing or "
            "deleting any past row breaks the chain from that point on.", ["Observe", "Guard"])
    a, b = st.columns([1, 3])
    if a.button("🔐 Verify chain", type="primary"):
        with db.tx() as c:
            ok, bad = db.verify_audit_chain(c)
        if ok:
            b.success("Chain intact — no row has been altered.")
        else:
            b.error(f"Chain broken at row {bad}.")
    with db.tx() as c:
        rows = db.rows(c, "SELECT id, ts, actor, action, entity, detail, substr(hash,1,12) AS hash FROM audit ORDER BY id DESC")
    actions = sorted({r["action"] for r in rows})
    pick = st.multiselect("Filter actions", actions)
    df = pd.DataFrame(rows)
    st.dataframe(df[df["action"].isin(pick)] if pick else df, hide_index=True, use_container_width=True, height=560)
