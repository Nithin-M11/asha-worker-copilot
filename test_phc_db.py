"""
Automated tests for phc_db.py (Phase 4).
Run from the project folder:   python -m pytest -v

Every test uses a TEMPORARY database, so your real data/asha_copilot.db is never touched.
"""
import pytest

import database
import phc_db
from engine import assess_risk


@pytest.fixture()
def db(tmp_path, monkeypatch):
    """Point the app at a fresh temp database with the demo seed data."""
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "asha_copilot.db")
    monkeypatch.setattr(phc_db, "SERVER_DB_PATH", tmp_path / "phc_server.db")
    database.init_db()
    database.seed_demo_data()
    phc_db.migrate()
    return tmp_path


def add_high_risk_visit(person_id="B005"):
    flags = assess_risk({"bp_sys": 145, "bp_dia": 92, "symptoms": ["headache", "swelling"]})
    database.save_visit(person_id, "2026-11-29", 7, 145, 92, 58.0,
                        ["headache", "swelling"], "test note", flags)


# ---------- migration ----------
def test_migrate_adds_columns(db):
    with database.conn() as c:
        visit_cols = [r[1] for r in c.execute("PRAGMA table_info(visits)")]
        fup_cols = [r[1] for r in c.execute("PRAGMA table_info(followups)")]
    assert "risk_level" in visit_cols and "synced_at" in visit_cols
    assert "sync_status" in fup_cols and "synced_at" in fup_cols


def test_migrate_is_safe_to_repeat(db):
    phc_db.migrate()
    phc_db.migrate()  # must not raise "duplicate column"


# ---------- risk level ----------
@pytest.mark.parametrize("flags, expected", [
    ("", "Low"),
    (None, "Low"),
    ("Urgent referral prompt: bleeding reported", "High"),
    ("Emergency referral prompt: convulsions reported", "High"),
    ("Same-day PHC review prompt: elevated BP", "High"),
    ("Prompt clinical review: severe abdominal pain reported.", "Medium"),
    ("Follow-up reminder: more than 35 days since last ANC", "Medium"),
])
def test_level_from_flags(flags, expected):
    assert phc_db.level_from_flags(flags) == expected


def test_bp_145_92_with_symptoms_is_high(db):
    add_high_risk_visit()
    df = phc_db.load_visits()
    assert df.iloc[0]["risk_level"] == "High"


def test_existing_risk_level_is_not_overwritten(db):
    """If Member 3 later writes risk_level themselves, we must not replace it."""
    with database.conn() as c:
        c.execute("UPDATE visits SET risk_level='Medium' WHERE id=1")
    phc_db.ensure_risk_levels()
    with database.conn() as c:
        assert c.execute("SELECT risk_level FROM visits WHERE id=1").fetchone()[0] == "Medium"


# ---------- sync ----------
def test_new_visit_is_pending(db):
    before = phc_db.pending_counts()["visits"]
    add_high_risk_visit()
    assert phc_db.pending_counts()["visits"] == before + 1


def test_sync_clears_pending_and_fills_server(db):
    add_high_risk_visit()
    assert phc_db.server_counts()["visits"] == 0
    phc_db.sync_to_server()
    assert phc_db.pending_counts()["total"] == 0
    assert phc_db.server_counts()["visits"] == 4          # 3 seeded + 1 new
    assert phc_db.server_counts()["beneficiaries"] == 8


def test_second_sync_pushes_nothing(db):
    phc_db.sync_to_server()
    assert phc_db.sync_to_server() == (0, 0)


def test_server_keeps_risk_level(db):
    add_high_risk_visit()
    phc_db.sync_to_server()
    server = phc_db.load_visits("server")
    assert (server["risk_level"] == "High").sum() >= 2    # seeded Lakshmi + new visit


# ---------- edge cases ----------
def test_empty_server_db_does_not_crash(db):
    assert phc_db.load_visits("server").empty


def test_missing_measurements_do_not_crash(db):
    """Zero BP/weight is stored as NULL by save_visit; loaders must cope."""
    database.save_visit("B002", "2026-11-29", 0, 0, 0, 0, [], "no vitals", [])
    df = phc_db.load_visits()
    assert df.iloc[0]["bp_sys"] != df.iloc[0]["bp_sys"]   # NaN
    assert df.iloc[0]["risk_level"] == "Low"


# ---------- sync page helpers ----------
def test_last_sync_time_none_before_sync(db):
    assert phc_db.last_sync_time() is None


def test_last_sync_time_set_after_sync(db):
    phc_db.sync_to_server()
    assert phc_db.last_sync_time() is not None


def test_pending_visits_list_shrinks_after_sync(db):
    add_high_risk_visit()
    pending = phc_db.load_pending_visits()
    assert len(pending) == 3                       # 2 seeded pending + 1 new
    assert "High" in pending["risk_level"].values
    phc_db.sync_to_server()
    assert phc_db.load_pending_visits().empty


def test_local_counts(db):
    counts = phc_db.local_counts()
    assert counts["beneficiaries"] == 8 and counts["visits"] == 3
