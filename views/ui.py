"""Shared UI helpers: GR industrial styling, guard cards, money formatting."""
from __future__ import annotations

import streamlit as st

from core import db

LAYERS = {
    "Trigger": ("#2563EB", "New enquiry arrives"),
    "Data": ("#0891B2", "Validate customer, material, spec"),
    "Decide": ("#7C3AED", "Rules: weight, cost, margin, lead time"),
    "Act": ("#059669", "Quote PDF + send"),
    "Guard": ("#DC2626", "Code-level stops"),
    "Observe": ("#D97706", "Audit, register, metrics, evaluation"),
}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@500&display=swap');
html, body, [class*="css"], .stMarkdown, .stText, button, input, textarea, select { font-family: 'IBM Plex Sans', sans-serif; }
.block-container { padding-top: 3.2rem; max-width: 1280px; }
section[data-testid="stSidebar"] { background: #16263A; }
section[data-testid="stSidebar"] * { color: #E6EBF1 !important; }
section[data-testid="stSidebar"] input { color:#16263A !important; }
[data-testid="stSidebarHeader"] img, [data-testid="stLogo"] { height: 2.6rem !important; max-width: 230px; }
section[data-testid="stSidebar"] .stButton button { background:#22364F; border:1px solid #3A5272; }
section[data-testid="stSidebar"] .stButton button:hover { border-color:#E8731C; }
.gr-brand { border-left: 4px solid #E8731C; padding: 4px 0 4px 12px; margin-bottom: 14px; }
.gr-brand .n { font-size: 1.35rem; font-weight: 700; letter-spacing: .06em; }
.gr-brand .s { font-size: .74rem; opacity: .75; letter-spacing: .04em; }
.gr-hero { background: linear-gradient(100deg,#16263A 0%,#22364F 70%,#2C4565 100%); color:#fff; border-radius: 6px;
  padding: 18px 22px 16px; margin-bottom: 18px; border-bottom: 4px solid #E8731C; position: relative; overflow: hidden; }
.gr-hero:after { content:""; position:absolute; right:-40px; top:0; bottom:0; width:260px;
  background: repeating-linear-gradient(135deg, rgba(255,255,255,.05) 0 12px, transparent 12px 24px); }
.gr-hero h1 { color:#fff; font-size: 1.55rem; margin: 0 0 2px; font-weight: 700; }
.gr-hero p { color:#C8D3E0; margin: 0; font-size: .92rem; }
.gr-chip { display:inline-block; font-size:.7rem; font-weight:600; letter-spacing:.06em; text-transform:uppercase;
  padding: 2px 9px; border-radius: 3px; color:#fff; margin-right:6px; }
.gr-kpi { background:#fff; border:1px solid #DCE2E9; border-top: 3px solid #16263A; border-radius:4px; padding:12px 14px; height: 100%; }
.gr-kpi .l { font-size:.72rem; color:#5B6B7D; text-transform:uppercase; letter-spacing:.05em; font-weight:600; }
.gr-kpi .v { font-size:1.6rem; font-weight:700; color:#16263A; font-family:'IBM Plex Mono', monospace; }
.gr-kpi .h { font-size:.74rem; color:#7A8796; }
.gr-guard { border-radius:4px; padding:8px 12px; margin:5px 0; font-size:.88rem; border-left:5px solid; background:#fff; }
.gr-guard b { font-family:'IBM Plex Mono', monospace; font-size:.78rem; margin-right:8px; }
.gr-BLOCK { border-color:#DC2626; background:#FEF2F2; }
.gr-ESCALATE { border-color:#D97706; background:#FFFBEB; }
.gr-OK { border-color:#16A34A; background:#F0FDF4; }
.gr-kill { background:#DC2626; color:#fff; padding:10px 16px; border-radius:4px; font-weight:600; margin-bottom:14px; }
.gr-layer { background:#fff; border:1px solid #DCE2E9; border-radius:4px; padding:10px 12px; height:100%; }
.gr-layer .t { font-weight:700; font-size:.92rem; }
.gr-layer .d { font-size:.78rem; color:#5B6B7D; }
.gr-layer .m { font-family:'IBM Plex Mono', monospace; font-size:1.05rem; margin-top:4px; color:#16263A; }
.gr-note { font-size:.8rem; color:#5B6B7D; }
div[data-testid="stMetricValue"] { font-family:'IBM Plex Mono', monospace; }
</style>
"""


def css():
    st.markdown(CSS, unsafe_allow_html=True)


def role() -> str:
    return st.session_state.get("role", "Sales")


def hero(title: str, sub: str, layers: list[str]):
    chips = "".join(f'<span class="gr-chip" style="background:{LAYERS[l][0]}">{l}</span>' for l in layers)
    st.markdown(f'<div class="gr-hero"><div style="margin-bottom:6px">{chips}</div><h1>{title}</h1><p>{sub}</p></div>',
                unsafe_allow_html=True)
    with db.tx() as c:
        ks = db.get_config(c).get("kill_switch")
    if ks == "ON":
        st.markdown('<div class="gr-kill">⛔ KILL SWITCH IS ON — automated costing, approval and sending are stopped. '
                    'Enquiries are still recorded for manual quoting. Only the Owner can release it.</div>',
                    unsafe_allow_html=True)


def kpi(col, label, value, hint=""):
    col.markdown(f'<div class="gr-kpi"><div class="l">{label}</div><div class="v">{value}</div>'
                 f'<div class="h">{hint}</div></div>', unsafe_allow_html=True)


def guard_cards(results: list, only_problems: bool = False):
    for r in results:
        d = r if isinstance(r, dict) else r.as_dict()
        if only_problems and d["severity"] == "OK":
            continue
        icon = {"BLOCK": "⛔", "ESCALATE": "⚠️", "OK": "✅"}[d["severity"]]
        st.markdown(f'<div class="gr-guard gr-{d["severity"]}">{icon} <b>{d["code"]}</b>{d["message"]}</div>',
                    unsafe_allow_html=True)


def inr(x) -> str:
    return "—" if x is None else f"₹{x:,.2f}"


def usd(x, rate) -> str:
    return "—" if x is None else f"${x / float(rate):,.2f}"


def show_result(res: dict, success: str):
    if res.get("ok"):
        st.success(success)
    elif res.get("status") == "ESCALATED":
        st.warning("Escalated to the Owner — the system will not price this enquiry.")
    else:
        st.error("Blocked by guard — nothing was saved or sent. See reasons below.")
    guard_cards(res.get("guards", []), only_problems=not res.get("ok"))
