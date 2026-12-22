"""
dashboard.py - PHC supervisor dashboard (Member 4 / Phase 4).
Use from app.py:   import dashboard   ...   dashboard.render()
"""
from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

import phc_db
import village_map

RISK_ORDER = ["High", "Medium", "Low"]
RISK_COLORS = {"High": "#d62728", "Medium": "#ff9f1c", "Low": "#2ca02c"}


def _bp_text(row):
    if pd.isna(row["bp_sys"]) or pd.isna(row["bp_dia"]):
        return "-"
    return f"{int(row['bp_sys'])}/{int(row['bp_dia'])}"


def _latest_per_person(df):
    """Each beneficiary's most recent visit = their CURRENT risk."""
    return df.sort_values(["visit_date", "id"]).groupby("beneficiary_id").tail(1)


def render():
    phc_db.migrate()
    # Member 1's card style is light-grey; force dark text so numbers stay readable in dark mode
    st.markdown("<style>div[data-testid='stMetric'] * {color:#143b55 !important;}</style>",
                unsafe_allow_html=True)
    st.subheader("PHC supervisor dashboard")

    pending = phc_db.pending_counts()
    src = st.radio("Data source", ["PHC server (synced records)", "This device (all records)"],
                   horizontal=True)
    source = "server" if src.startswith("PHC") else "local"
    if pending["total"]:
        st.caption(f"{pending['total']} record(s) on the ASHA's device are not synced yet, "
                   "so they are missing from the PHC server view.")

    visits = phc_db.load_visits(source)
    if visits.empty:
        st.info("No visit records here yet. Record a visit, then use **Sync & export** "
                "to send it to the PHC server.")
        return

    # ---------------- filters ----------------
    villages = sorted(visits["village"].dropna().unique())
    min_d, max_d = visits["visit_date"].min().date(), visits["visit_date"].max().date()
    f1, f2, f3 = st.columns(3)
    sel_villages = f1.multiselect("Village", villages, default=villages)
    sel_risk = f2.multiselect("Risk level", RISK_ORDER, default=RISK_ORDER)
    picked = f3.date_input("Visit dates", value=(min_d, max_d), min_value=min_d, max_value=max_d)
    start, end = (picked if isinstance(picked, (tuple, list)) and len(picked) == 2 else (min_d, max_d))

    base = visits[visits["village"].isin(sel_villages)
                  & (visits["visit_date"].dt.date >= start)
                  & (visits["visit_date"].dt.date <= end)]
    latest = _latest_per_person(base) if not base.empty else base
    visits_f = base[base["risk_level"].isin(sel_risk)]

    if base.empty:
        st.warning("No visits match these filters.")
        return

    # ---------------- summary cards ----------------
    ben = phc_db.load_beneficiaries()
    ben = ben[ben["village"].isin(sel_villages)]
    fups = phc_db.load_followups()
    fups = fups[fups["village"].isin(sel_villages) & (fups["status"] == "open")]
    overdue = int((pd.to_datetime(fups["due_date"], errors="coerce") < pd.Timestamp(date.today())).sum())
    level = latest["risk_level"].value_counts()

    c = st.columns(6)
    c[0].metric("Beneficiaries", len(ben))
    c[1].metric("Visits", len(visits_f))
    c[2].metric("High risk", int(level.get("High", 0)))
    c[3].metric("Medium risk", int(level.get("Medium", 0)))
    c[4].metric("Low risk", int(level.get("Low", 0)))
    c[5].metric("Overdue follow-ups", overdue)
    st.caption("Risk counts use each person's most recent visit. Overdue follow-ups come from this device's records.")

    # ---------------- high-risk table ----------------
    st.markdown("### Cases needing attention")
    include_medium = st.checkbox("Also show medium-risk cases", value=False)
    wanted = ["High", "Medium"] if include_medium else ["High"]
    cases = latest[latest["risk_level"].isin(wanted) & latest["risk_level"].isin(sel_risk)].copy()
    if cases.empty:
        st.success("No cases at this risk level for the selected filters.")
    else:
        cases["BP"] = cases.apply(_bp_text, axis=1)
        cases["rank"] = cases["risk_level"].map({"High": 0, "Medium": 1})
        cases = cases.sort_values(["rank", "visit_date"], ascending=[True, False])
        table = cases[["visit_date", "name", "village", "pregnancy_months", "BP",
                       "symptoms", "risk_level", "risk_flags"]].rename(columns={
            "visit_date": "Last visit", "name": "Name", "village": "Village",
            "pregnancy_months": "Month", "symptoms": "Symptoms",
            "risk_level": "Risk", "risk_flags": "Why flagged"})
        table["Last visit"] = table["Last visit"].dt.strftime("%Y-%m-%d")
        st.dataframe(table, hide_index=True, width="stretch")

    # ---------------- charts ----------------
    left, right = st.columns(2)

    with left:
        st.markdown("**Risk categories (current)**")
        counts = latest["risk_level"].value_counts().reindex(RISK_ORDER, fill_value=0).reset_index()
        counts.columns = ["Risk", "Beneficiaries"]
        fig = px.bar(counts, x="Risk", y="Beneficiaries", color="Risk",
                     color_discrete_map=RISK_COLORS, text="Beneficiaries")
        fig.update_layout(showlegend=False, margin=dict(t=10, b=10))
        st.plotly_chart(fig, width="stretch")

    with right:
        st.markdown("**High-risk cases per village**")
        high = latest[latest["risk_level"] == "High"].groupby("village").size()
        if high.empty:
            st.info("No high-risk cases for these filters.")
        else:
            hv = high.sort_values().reset_index()
            hv.columns = ["Village", "High-risk cases"]
            fig = px.bar(hv, x="High-risk cases", y="Village", orientation="h",
                         text="High-risk cases", color_discrete_sequence=[RISK_COLORS["High"]])
            fig.update_layout(margin=dict(t=10, b=10))
            st.plotly_chart(fig, width="stretch")

    left, right = st.columns(2)

    with left:
        st.markdown("**Visits over time (weekly)**")
        weekly = (visits_f.groupby(pd.Grouper(key="visit_date", freq="W")).size()
                  .reset_index(name="Visits").rename(columns={"visit_date": "Week"}))
        if weekly.empty:
            st.info("No visits for these filters.")
        else:
            fig = px.line(weekly, x="Week", y="Visits", markers=True)
            fig.update_layout(margin=dict(t=10, b=10))
            st.plotly_chart(fig, width="stretch")

    with right:
        st.markdown("**Most common symptoms**")
        sym = visits_f.explode("symptom_list")["symptom_list"].dropna()
        sym = sym[sym != ""].value_counts().reset_index()
        sym.columns = ["Symptom", "Reports"]
        if sym.empty:
            st.info("No symptoms recorded for these filters.")
        else:
            fig = px.pie(sym, names="Symptom", values="Reports", hole=0.45)
            fig.update_layout(margin=dict(t=10, b=10))
            st.plotly_chart(fig, width="stretch")

    # ---------------- village map ----------------
    village_map.render_map(latest)
