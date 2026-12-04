"""
export_page.py - CSV export and reports (Member 4 / Phase 4).

build_exports()  -> pure function, returns the 5 report tables as DataFrames (easy to test)
render()         -> Streamlit UI with filters and download buttons
Shown at the bottom of the "Sync & export" page (see sync_page.py).
"""
from datetime import date

import pandas as pd
import streamlit as st

import phc_db

RISK_ORDER = ["High", "Medium", "Low"]

VISIT_COLS = ["visit_id", "visit_date", "beneficiary_id", "name", "village", "pregnancy_months",
              "bp_sys", "bp_dia", "weight", "symptoms", "risk_level", "risk_flags"]
FOLLOWUP_COLS = ["followup_id", "beneficiary_id", "name", "village", "task", "due_date", "status", "overdue"]
BENEFICIARY_COLS = ["id", "name", "village", "age", "category", "due_date"]
SUMMARY_COLS = ["village", "beneficiaries", "visits", "high_risk", "medium_risk", "low_risk",
                "overdue_followups"]


def _latest(df):
    """Each beneficiary's most recent visit (= current risk)."""
    return df.sort_values(["visit_date", "id"]).groupby("beneficiary_id").tail(1)


def _visit_table(df):
    if df.empty:
        return pd.DataFrame(columns=VISIT_COLS)
    out = df.rename(columns={"id": "visit_id"}).copy()
    out["visit_date"] = out["visit_date"].dt.strftime("%Y-%m-%d")
    return out[VISIT_COLS].reset_index(drop=True)


def build_exports(source="local", villages=None, risks=None, start=None, end=None):
    """
    Returns {"visits", "high_risk", "beneficiaries", "followups", "village_summary"}.
    villages/risks = None means "all". start/end are datetime.date (visit dates).
    Risk filter only applies to the visits report; the other reports always use all risk levels.
    """
    visits = phc_db.load_visits(source)
    ben = phc_db.load_beneficiaries()
    fups = phc_db.load_followups()

    known = set(ben["village"].dropna())
    if not visits.empty:
        known |= set(visits["village"].dropna())
    villages = sorted(known) if villages is None else list(villages)
    risks = RISK_ORDER if risks is None else list(risks)

    ben = ben[ben["village"].isin(villages)]
    fups = fups[fups["village"].isin(villages)].copy()

    base = visits
    if not visits.empty:
        base = visits[visits["village"].isin(villages)]
        if start:
            base = base[base["visit_date"].dt.date >= start]
        if end:
            base = base[base["visit_date"].dt.date <= end]
    latest = _latest(base) if not base.empty else base

    # follow-ups, with an explicit overdue column
    due = pd.to_datetime(fups["due_date"], errors="coerce")
    fups["overdue"] = ((fups["status"] == "open") & (due < pd.Timestamp(date.today()))).map(
        {True: "Yes", False: "No"})
    fups = fups.rename(columns={"id": "followup_id"})
    followups = fups[FOLLOWUP_COLS].reset_index(drop=True) if not fups.empty \
        else pd.DataFrame(columns=FOLLOWUP_COLS)

    # village summary
    summary = pd.DataFrame(index=pd.Index(villages, name="village"))
    summary["beneficiaries"] = ben.groupby("village").size()
    summary["visits"] = base.groupby("village").size() if not base.empty else 0
    for level in RISK_ORDER:
        col = f"{level.lower()}_risk"
        summary[col] = latest[latest["risk_level"] == level].groupby("village").size() \
            if not latest.empty else 0
    summary["overdue_followups"] = fups[fups["overdue"] == "Yes"].groupby("village").size()
    summary = summary.fillna(0).astype(int).reset_index()[SUMMARY_COLS]

    high = _visit_table(latest[latest["risk_level"] == "High"]) if not latest.empty \
        else pd.DataFrame(columns=VISIT_COLS)
    if not high.empty:
        high = high.sort_values("visit_date", ascending=False).reset_index(drop=True)

    return {
        "visits": _visit_table(base[base["risk_level"].isin(risks)]) if not base.empty
        else pd.DataFrame(columns=VISIT_COLS),
        "high_risk": high,
        "beneficiaries": ben[BENEFICIARY_COLS].reset_index(drop=True),
        "followups": followups,
        "village_summary": summary,
    }


def _download(label, df, filename, key):
    # utf-8-sig so Excel opens the file correctly
    st.download_button(f"Download {label} ({len(df)} rows)", df.to_csv(index=False).encode("utf-8-sig"),
                       filename, "text/csv", key=key, disabled=df.empty, width="stretch")


def render():
    st.markdown("### Export reports (CSV)")
    src = st.radio("Export data from", ["PHC server (synced records)", "This device (all records)"],
                   horizontal=True, key="export_source")
    source = "server" if src.startswith("PHC") else "local"

    visits = phc_db.load_visits(source)
    if visits.empty:
        st.info("No visit records in this data source yet. Sync first, or switch to 'This device'.")
        return

    villages = sorted(visits["village"].dropna().unique())
    min_d, max_d = visits["visit_date"].min().date(), visits["visit_date"].max().date()
    f1, f2, f3 = st.columns(3)
    sel_villages = f1.multiselect("Village", villages, default=villages, key="export_villages")
    sel_risk = f2.multiselect("Risk level (visits report)", RISK_ORDER, default=RISK_ORDER, key="export_risk")
    picked = f3.date_input("Visit dates", value=(min_d, max_d), min_value=min_d, max_value=max_d,
                           key="export_dates")
    start, end = (picked if isinstance(picked, (tuple, list)) and len(picked) == 2 else (min_d, max_d))

    data = build_exports(source, sel_villages, sel_risk, start, end)
    stamp = date.today().isoformat()

    a, b = st.columns(2)
    with a:
        _download("visits", data["visits"], f"asha_visits_{stamp}.csv", "dl_visits")
        _download("high-risk cases", data["high_risk"], f"asha_high_risk_cases_{stamp}.csv", "dl_high")
        _download("beneficiaries", data["beneficiaries"], f"asha_beneficiaries_{stamp}.csv", "dl_ben")
    with b:
        _download("follow-ups", data["followups"], f"asha_followups_{stamp}.csv", "dl_fups")
        _download("village summary", data["village_summary"], f"asha_village_summary_{stamp}.csv", "dl_summary")

    st.caption("Filters apply to all reports. The risk filter only changes the visits report. "
               "High-risk cases use each person's latest visit. Follow-ups come from this device.")
    with st.expander("Preview village summary"):
        st.dataframe(data["village_summary"], hide_index=True, width="stretch")
