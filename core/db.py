"""DATA + OBSERVE storage. SQLite, one file, with a hash-chained audit log.

On Streamlit Community Cloud the file lives on the container's disk, so it is
reset whenever the app restarts. That is fine for a demo; the Owner can also
reset it from the sidebar.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime

_LOCK = threading.RLock()
DEFAULT_PATH = os.environ.get("GRQ_DB", os.path.join(os.path.dirname(__file__), "..", "data", "quotedesk.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers(id TEXT PRIMARY KEY, name TEXT, industry TEXT, contact TEXT,
    email TEXT, domain TEXT);
CREATE TABLE IF NOT EXISTS materials(code TEXT PRIMARY KEY, name TEXT, density REAL, rate_per_kg REAL,
    rate_updated_at TEXT, min_t REAL, max_t REAL, max_bend_t REAL, cut_mult REAL);
CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY, value TEXT, label TEXT, unit TEXT, owner_only INTEGER,
    updated_at TEXT, updated_by TEXT);
CREATE TABLE IF NOT EXISTS config_changes(id INTEGER PRIMARY KEY AUTOINCREMENT, target TEXT, old_value TEXT,
    new_value TEXT, reason TEXT, requested_by TEXT, requested_at TEXT, status TEXT, decided_by TEXT,
    decided_at TEXT, alert TEXT);
CREATE TABLE IF NOT EXISTS shop_load(week_idx INTEGER, machine TEXT, capacity_hrs REAL, booked_hrs REAL,
    PRIMARY KEY(week_idx, machine));
CREATE TABLE IF NOT EXISTS enquiries(id TEXT PRIMARY KEY, received_at TEXT, channel TEXT, sender TEXT,
    customer_id TEXT, raw_text TEXT, part_name TEXT, material TEXT, thickness_mm REAL, length_mm REAL,
    width_mm REAL, bends INTEGER, holes INTEGER, finish TEXT, qty INTEGER, required_days INTEGER,
    cut_length_m REAL, parsed_by TEXT, status TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS quotes(id TEXT, version INTEGER, enquiry_id TEXT, customer_id TEXT, created_at TEXT,
    created_by TEXT, material TEXT, thickness_mm REAL, length_mm REAL, width_mm REAL, bends INTEGER,
    holes INTEGER, finish TEXT, qty INTEGER, unit_cost REAL, unit_price REAL, margin_pct REAL, total REAL,
    lead_days INTEGER, earliest_days INTEGER, breakdown TEXT, guards TEXT, config_version INTEGER,
    rate_used REAL, status TEXT, approval_route TEXT, approved_by TEXT, approved_at TEXT, approved_hash TEXT,
    sent_at TEXT, sent_to TEXT, outcome TEXT, outcome_at TEXT, actual_unit_cost REAL, note TEXT,
    PRIMARY KEY(id, version));
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, quote_id TEXT, version INTEGER,
    to_addr TEXT, subject TEXT, attachment TEXT, hash TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, action TEXT,
    entity TEXT, detail TEXT, prev_hash TEXT, hash TEXT);
CREATE TABLE IF NOT EXISTS past_jobs(id TEXT PRIMARY KEY, job_date TEXT, material TEXT, thickness_mm REAL,
    length_mm REAL, width_mm REAL, bends INTEGER, holes INTEGER, finish TEXT, qty INTEGER, rate_at_job REAL,
    actual_unit_cost REAL, labelled_by TEXT);
CREATE TABLE IF NOT EXISTS parse_samples(id TEXT PRIMARY KEY, text TEXT, sender TEXT, expected TEXT);
CREATE TABLE IF NOT EXISTS eval_runs(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, kind TEXT,
    n INTEGER, metric REAL, threshold REAL, breached INTEGER, detail TEXT);
"""


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _connect(path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    c = sqlite3.connect(path, check_same_thread=False, timeout=10)
    c.row_factory = sqlite3.Row
    return c


@contextmanager
def tx(path: str | None = None):
    """One transaction per action. A guard failure raises before commit, so a
    blocked action leaves nothing half-written."""
    with _LOCK:
        c = _connect(path or DEFAULT_PATH)
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()


def rows(c, sql, args=()) -> list[dict]:
    return [dict(r) for r in c.execute(sql, args).fetchall()]


def one(c, sql, args=()) -> dict | None:
    r = c.execute(sql, args).fetchone()
    return dict(r) if r else None


def init(path: str | None = None, force: bool = False):
    path = path or DEFAULT_PATH
    if force and os.path.exists(path):
        os.remove(path)
    fresh = not os.path.exists(path)
    with tx(path) as c:
        c.executescript(SCHEMA)
    if fresh:
        from . import seed
        seed.load(path)


# ---------------------------------------------------------------- audit (Observe)
def audit(c, actor: str, action: str, entity: str, detail: dict | str):
    prev = c.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    prev_hash = prev["hash"] if prev else "GENESIS"
    ts = now_iso()
    det = detail if isinstance(detail, str) else json.dumps(detail, default=str)
    h = hashlib.sha256(f"{prev_hash}|{ts}|{actor}|{action}|{entity}|{det}".encode()).hexdigest()
    c.execute("INSERT INTO audit(ts,actor,action,entity,detail,prev_hash,hash) VALUES(?,?,?,?,?,?,?)",
              (ts, actor, action, entity, det, prev_hash, h))


def verify_audit_chain(c) -> tuple[bool, int | None]:
    """Recompute every hash. Returns (ok, first_bad_id). Editing or deleting a
    past row breaks the chain from that row on."""
    prev = "GENESIS"
    for r in c.execute("SELECT * FROM audit ORDER BY id"):
        h = hashlib.sha256(f"{prev}|{r['ts']}|{r['actor']}|{r['action']}|{r['entity']}|{r['detail']}".encode()).hexdigest()
        if r["prev_hash"] != prev or r["hash"] != h:
            return False, r["id"]
        prev = r["hash"]
    return True, None


def get_config(c) -> dict:
    cfg = {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM config")}
    cfg["_version"] = c.execute("SELECT COUNT(*) FROM config_changes WHERE status='APPLIED'").fetchone()[0] + 1
    return cfg
