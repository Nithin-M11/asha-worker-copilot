"""
sync_page.py - offline-first sync demonstration (Member 4 / Phase 4).

Two functions are used from app.py:
    sync_page.sidebar_status()   # call once, right after the sidebar radio
    sync_page.render()           # the "Sync & export" page

Story for the demo: go OFFLINE -> record visits (saved on the device, status 'pending')
-> see the pending counter -> go ONLINE -> click Sync now -> open the PHC dashboard
(server view) and watch the new records appear.
"""
import time

import streamlit as st

import phc_db


def is_online():
    return st.session_state.get("online_mode", True)


def sidebar_status():
    """Online/Offline switch + pending counter, shown on every page."""
    phc_db.migrate()
    st.sidebar.divider()
    st.sidebar.toggle("Online mode", value=True, key="online_mode",
                      help="Switch off to pretend the village has no network.")
    if is_online():
        st.sidebar.success("Online")
    else:
        st.sidebar.warning("Offline - saving on this device only")
    st.sidebar.caption(f"{phc_db.pending_counts()['visits']} visit(s) waiting to sync")


def render():
    phc_db.migrate()
    st.subheader("Offline-first sync")
    st.write("Every visit is saved on the ASHA worker's device first, marked **pending**. "
             "When there is network, **Sync now** sends pending records to the PHC server.")

    msg = st.session_state.pop("sync_message", None)
    if msg:
        st.success(msg)

    online = is_online()
    pending = phc_db.pending_counts()
    local = phc_db.local_counts()
    server = phc_db.server_counts()
    last = phc_db.last_sync_time()

    a, b, c, d = st.columns(4)
    a.metric("Visits on this device", local["visits"])
    b.metric("Waiting to sync", pending["visits"])
    c.metric("Visits on PHC server", server["visits"])
    d.metric("Last sync", last.replace("T", " ") if last else "Never")

    if online:
        st.info("Online - records can be sent to the PHC server.")
    else:
        st.warning("Offline - new visits are still saved safely on this device. "
                   "Switch **Online mode** back on in the sidebar to sync.")

    waiting = phc_db.load_pending_visits()
    if waiting.empty:
        st.success("Everything on this device has reached the PHC server.")
    else:
        st.markdown(f"**Waiting to sync ({len(waiting)})**")
        st.dataframe(waiting.rename(columns={
            "id": "ID", "visit_date": "Visit date", "name": "Name", "village": "Village",
            "risk_level": "Risk", "risk_flags": "Why flagged"}),
            hide_index=True, width="stretch")

    if st.button("Sync now", type="primary", disabled=not online):
        bar = st.progress(0, text="Connecting to PHC server...")
        for pct in range(0, 101, 20):             # short pause so the demo feels like a real upload
            time.sleep(0.12)
            bar.progress(pct, text="Uploading records...")
        try:
            visits, followups = phc_db.sync_to_server()
        except Exception as error:               # nothing is marked synced if the server write fails
            bar.empty()
            st.error(f"Sync failed, records are still pending on this device: {error}")
        else:
            st.session_state["sync_message"] = (
                f"Synced {visits} visit(s) and refreshed follow-up statuses on the PHC server. "
                "Open **PHC dashboard** (PHC server view) to see them.")
            st.rerun()

    st.divider()
    st.markdown("**Export**")
    all_visits = phc_db.load_visits("local").drop(columns=["symptom_list"], errors="ignore")
    if all_visits.empty:
        st.caption("No visits to export yet.")
    else:
        st.download_button("Export all visits as CSV", all_visits.to_csv(index=False),
                           "asha_visits_export.csv", "text/csv")
