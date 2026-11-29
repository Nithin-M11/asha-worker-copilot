"""
Tests for export_page.build_exports (Phase 4 CSV export).
Run:  python -m pytest test_export.py -v
Uses a temporary database, never your real one.
"""
import io
from datetime import date

import pandas as pd
import pytest

import database
import export_page
import phc_db
from engine import assess_risk


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "asha_copilot.db")
    monkeypatch.setattr(phc_db, "SERVER_DB_PATH", tmp_path / "phc_server.db")
    database.init_db()
    database.seed_demo_data()
    phc_db.migrate()
    phc_db.sync_to_server()
    return tmp_path


def add_visit(pid, sys_, dia, symptoms):
    flags = assess_risk({"bp_sys": sys_, "bp_dia": dia, "symptoms": symptoms})
    database.save_visit(pid, date.today().isoformat(), 7, sys_, dia, 58.0, symptoms, "t", flags)


def test_all_five_reports_returned(db):
    data = export_page.build_exports("local")
    assert set(data) == {"visits", "high_risk", "beneficiaries", "followups", "village_summary"}
    assert list(data["visits"].columns) == export_page.VISIT_COLS


def test_high_risk_report_only_high_and_one_row_per_person(db):
    add_visit("B005", 150, 95, ["headache", "swelling"])
    add_visit("B005", 152, 96, ["headache", "swelling"])       # same person again
    high = export_page.build_exports("local")["high_risk"]
    assert (high["risk_level"] == "High").all()
    assert high["beneficiary_id"].is_unique


def test_village_filter_applies_everywhere(db):
    data = export_page.build_exports("local", villages=["Mallapura"])
    assert set(data["visits"]["village"]) <= {"Mallapura"}
    assert set(data["beneficiaries"]["village"]) == {"Mallapura"}
    assert list(data["village_summary"]["village"]) == ["Mallapura"]


def test_risk_filter_only_changes_visits_report(db):
    add_visit("B005", 150, 95, ["headache", "swelling"])
    only_low = export_page.build_exports("local", risks=["Low"])
    everything = export_page.build_exports("local")
    assert (only_low["visits"]["risk_level"] == "Low").all()
    assert len(only_low["high_risk"]) == len(everything["high_risk"]) > 0


def test_village_summary_totals_match(db):
    s = export_page.build_exports("local")["village_summary"]
    people_with_visits = phc_db.load_visits()["beneficiary_id"].nunique()
    assert (s["high_risk"] + s["medium_risk"] + s["low_risk"]).sum() == people_with_visits
    assert s["visits"].sum() == len(phc_db.load_visits())


def test_date_filter_can_exclude_everything_without_crashing(db):
    data = export_page.build_exports("local", start=date(2000, 1, 1), end=date(2000, 1, 2))
    assert data["visits"].empty and data["high_risk"].empty
    assert (data["village_summary"]["visits"] == 0).all()


def test_no_villages_selected_gives_empty_reports(db):
    data = export_page.build_exports("local", villages=[])
    assert all(df.empty for df in data.values())


def test_server_source_matches_after_sync(db):
    add_visit("B005", 150, 95, ["headache"])
    local = export_page.build_exports("local")["visits"]
    server_before = export_page.build_exports("server")["visits"]
    assert len(server_before) == len(local) - 1               # new visit not synced yet
    phc_db.sync_to_server()
    assert len(export_page.build_exports("server")["visits"]) == len(local)


def test_csv_round_trip_keeps_columns_and_symptoms(db):
    add_visit("B005", 150, 95, ["headache", "swelling"])
    visits = export_page.build_exports("local")["visits"]
    csv = visits.to_csv(index=False).encode("utf-8-sig")
    back = pd.read_csv(io.BytesIO(csv))
    assert list(back.columns) == export_page.VISIT_COLS
    assert back["symptoms"].str.contains("headache, swelling").any()


def test_overdue_column_is_yes_or_no(db):
    f = export_page.build_exports("local")["followups"]
    assert set(f["overdue"]) <= {"Yes", "No"}
