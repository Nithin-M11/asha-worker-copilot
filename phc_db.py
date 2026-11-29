"""
phc_db.py - Member 4 (Phase 4) database layer.

Sits ON TOP of Member 1's database.py without changing it:
  * migrate()             adds the columns Phase 4 needs (safe to run many times)
  * ensure_risk_levels()  fills risk_level (High/Medium/Low) from Member 1's risk_flags text
  * sync_to_server()      copies pending local records into phc_server.db (the "PHC server")
  * pending_counts()      how many records are waiting to sync
  * load_*()              DataFrames for the dashboard and exports
"""
import json
import sqlite3
from datetime import datetime

import pandas as pd

from database import conn, DB_PATH

SERVER_DB_PATH = DB_PATH.parent / "phc_server.db"


# ---------------------------------------------------------------- migration
def _cols(c, table):
    return [r[1] for r in c.execute(f"PRAGMA table_info({table})")]


def migrate():
    """Add Phase 4 columns if they are missing. Safe to call on every page load."""
    with conn() as c:
        v = _cols(c, "visits")
        if "risk_level" not in v:
            c.execute("ALTER TABLE visits ADD COLUMN risk_level TEXT")
        if "synced_at" not in v:
            c.execute("ALTER TABLE visits ADD COLUMN synced_at TEXT")
        f = _cols(c, "followups")
        if "sync_status" not in f:
            c.execute("ALTER TABLE followups ADD COLUMN sync_status TEXT DEFAULT 'pending'")
        if "synced_at" not in f:
            c.execute("ALTER TABLE followups ADD COLUMN synced_at TEXT")
    ensure_risk_levels()


# ---------------------------------------------------------------- risk level
def level_from_flags(flags_text):
    """
    TEMPORARY bridge until Member 3's engine writes risk_level itself.
    Maps the wording of Member 1's flags to a level.
    """
    t = (flags_text or "").strip().lower()
    if not t:
        return "Low"
    if any(w in t for w in ("urgent", "emergency", "same-day")):
        return "High"
    return "Medium"


def ensure_risk_levels():
    """Fill risk_level only where it is empty, so Member 3's values are never overwritten."""
    with conn() as c:
        rows = c.execute(
            "SELECT id, risk_flags FROM visits WHERE risk_level IS NULL OR risk_level=''"
        ).fetchall()
        for r in rows:
            c.execute("UPDATE visits SET risk_level=? WHERE id=?",
                      (level_from_flags(r["risk_flags"]), r["id"]))


# ---------------------------------------------------------------- sync
SERVER_SCHEMA = """
CREATE TABLE IF NOT EXISTS beneficiaries(id TEXT PRIMARY KEY,name TEXT,village TEXT,age INTEGER,category TEXT,due_date TEXT);
CREATE TABLE IF NOT EXISTS visits(local_id INTEGER PRIMARY KEY,beneficiary_id TEXT,visit_date TEXT,pregnancy_months INTEGER,
  bp_sys INTEGER,bp_dia INTEGER,weight REAL,symptoms TEXT,notes TEXT,risk_flags TEXT,risk_level TEXT,synced_at TEXT);
CREATE TABLE IF NOT EXISTS followups(local_id INTEGER PRIMARY KEY,beneficiary_id TEXT,task TEXT,due_date TEXT,status TEXT,synced_at TEXT);
"""


def pending_counts():
    with conn() as c:
        pv = c.execute("SELECT COUNT(*) FROM visits WHERE sync_status='pending'").fetchone()[0]
        pf = c.execute("SELECT COUNT(*) FROM followups WHERE sync_status='pending'").fetchone()[0]
    return {"visits": pv, "followups": pf, "total": pv + pf}


def server_counts():
    if not SERVER_DB_PATH.exists():
        return {"visits": 0, "followups": 0, "beneficiaries": 0}
    s = sqlite3.connect(SERVER_DB_PATH)
    try:
        s.executescript(SERVER_SCHEMA)
        return {t: s.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("visits", "followups", "beneficiaries")}
    finally:
        s.close()


def sync_to_server():
    """Push pending local records to phc_server.db, then mark them synced. Returns (visits, followups)."""
    ensure_risk_levels()
    now = datetime.now().isoformat(timespec="seconds")
    srv = sqlite3.connect(SERVER_DB_PATH)
    srv.executescript(SERVER_SCHEMA)
    try:
        with conn() as c:
            for r in c.execute("SELECT * FROM beneficiaries"):
                srv.execute("INSERT OR REPLACE INTO beneficiaries VALUES(?,?,?,?,?,?)", tuple(r))

            # also catch rows Member 1's seed marked 'synced' that never actually reached the server
            visits = c.execute(
                "SELECT * FROM visits WHERE sync_status='pending' OR synced_at IS NULL").fetchall()
            for r in visits:
                srv.execute(
                    "INSERT OR REPLACE INTO visits VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (r["id"], r["beneficiary_id"], r["visit_date"], r["pregnancy_months"],
                     r["bp_sys"], r["bp_dia"], r["weight"], r["symptoms"], r["notes"],
                     r["risk_flags"], r["risk_level"], now))
            # follow-ups can change (open -> done), so re-send them all on every sync
            fups = c.execute("SELECT * FROM followups").fetchall()
            for r in fups:
                srv.execute("INSERT OR REPLACE INTO followups VALUES(?,?,?,?,?,?)",
                            (r["id"], r["beneficiary_id"], r["task"], r["due_date"], r["status"], now))
            srv.commit()  # server write must succeed BEFORE we mark local rows synced

            n_v = len(visits)
            n_f = c.execute("SELECT COUNT(*) FROM followups WHERE sync_status='pending'").fetchone()[0]
            c.execute("UPDATE visits SET sync_status='synced', synced_at=? WHERE sync_status='pending' OR synced_at IS NULL", (now,))
            c.execute("UPDATE followups SET sync_status='synced', synced_at=? WHERE sync_status='pending'", (now,))
        return n_v, n_f
    finally:
        srv.close()


def local_counts():
    with conn() as c:
        return {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("beneficiaries", "visits", "followups")}


def last_sync_time():
    """Most recent successful sync time (text) or None if never synced."""
    with conn() as c:
        return c.execute("SELECT MAX(synced_at) FROM visits").fetchone()[0]


def load_pending_visits():
    """Visits saved on the device that the PHC server has not received yet."""
    ensure_risk_levels()
    with conn() as c:
        return pd.read_sql_query("""
            SELECT v.id, v.visit_date, b.name, b.village, v.risk_level, v.risk_flags
            FROM visits v LEFT JOIN beneficiaries b ON b.id = v.beneficiary_id
            WHERE v.sync_status='pending' ORDER BY v.id DESC
        """, c)


# ---------------------------------------------------------------- loaders
def _explode_symptoms(raw):
    try:
        return json.loads(raw or "[]")
    except (TypeError, ValueError):
        return [s.strip() for s in str(raw).split(",") if s.strip()]


def load_visits(source="local"):
    """Visits joined with beneficiary info. source = 'local' or 'server'."""
    if source == "server":
        if not SERVER_DB_PATH.exists():
            return pd.DataFrame()
        s = sqlite3.connect(SERVER_DB_PATH)
        s.executescript(SERVER_SCHEMA)
        df = pd.read_sql_query("""
            SELECT v.local_id AS id, v.beneficiary_id, v.visit_date, b.name, b.village,
                   v.pregnancy_months, v.bp_sys, v.bp_dia, v.weight, v.symptoms,
                   v.risk_flags, v.risk_level, v.synced_at
            FROM visits v LEFT JOIN beneficiaries b ON b.id = v.beneficiary_id
        """, s)
        s.close()
    else:
        ensure_risk_levels()
        with conn() as c:
            df = pd.read_sql_query("""
                SELECT v.id, v.beneficiary_id, v.visit_date, b.name, b.village,
                       v.pregnancy_months, v.bp_sys, v.bp_dia, v.weight, v.symptoms,
                       v.risk_flags, v.risk_level, v.sync_status, v.synced_at
                FROM visits v LEFT JOIN beneficiaries b ON b.id = v.beneficiary_id
            """, c)
    if df.empty:
        return df
    df["symptom_list"] = df["symptoms"].apply(_explode_symptoms)
    df["symptoms"] = df["symptom_list"].apply(", ".join)
    df["visit_date"] = pd.to_datetime(df["visit_date"], errors="coerce")
    return df.sort_values(["visit_date", "id"], ascending=False).reset_index(drop=True)


def load_followups():
    with conn() as c:
        return pd.read_sql_query("""
            SELECT f.id, f.beneficiary_id, b.name, b.village, f.task, f.due_date, f.status, f.sync_status
            FROM followups f LEFT JOIN beneficiaries b ON b.id = f.beneficiary_id
        """, c)


def load_beneficiaries():
    with conn() as c:
        return pd.read_sql_query("SELECT * FROM beneficiaries ORDER BY village, name", c)
