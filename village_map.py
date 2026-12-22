"""
village_map.py - village-wise risk map (Member 4 / Phase 4).

build_map(latest)       -> folium.Map (or None if there is no data)   [easy to test]
render_map(latest)      -> draws the map inside a Streamlit page

`latest` = one row per beneficiary (their most recent visit) with columns: village, risk_level.
Marker colour is based on the number of HIGH-risk cases in the village:
    green: 0-2     orange: 3-4     red: 5 or more
Village positions are APPROXIMATE and only for the demo (the data itself is synthetic).
"""
import hashlib
import math

import folium
import streamlit as st
import streamlit.components.v1 as components

# Approximate positions around Hoskote, Bengaluru Rural. Add your own villages here.
COORDS = {
    "Hoskote":      (13.0707, 77.7980),
    "Nandagudi":    (13.0980, 77.9150),
    "Sulibele":     (13.1330, 77.8120),
    "Budigere":     (13.0560, 77.7340),
    "Mallapura":    (13.1100, 77.7600),
    "Kolarahatti":  (13.0450, 77.8500),
    "Doddanahalli": (13.1500, 77.8700),
    "Muthsandra":   (13.0200, 77.7800),
}
CENTER = (13.08, 77.82)

RED, ORANGE, GREEN = "#d62728", "#ff9f1c", "#2ca02c"
RED_AT, ORANGE_AT = 5, 3          # high-risk cases needed for red / orange


def village_coords(name):
    """Known village -> its position. Unknown village -> a stable spot near the centre."""
    if name in COORDS:
        return COORDS[name]
    h = int(hashlib.md5(str(name).encode()).hexdigest(), 16)
    angle = math.radians(h % 360)
    radius = 0.04 + ((h // 360) % 5) * 0.01
    return (CENTER[0] + radius * math.sin(angle), CENTER[1] + radius * math.cos(angle))


def risk_color(high_cases):
    if high_cases >= RED_AT:
        return RED
    if high_cases >= ORANGE_AT:
        return ORANGE
    return GREEN


def build_map(latest):
    if latest is None or latest.empty:
        return None
    counts = latest.groupby(["village", "risk_level"]).size().unstack(fill_value=0)
    for level in ("High", "Medium", "Low"):
        if level not in counts.columns:
            counts[level] = 0

    fmap = folium.Map(location=CENTER, zoom_start=11, tiles="OpenStreetMap", control_scale=True)
    points = []
    for village, row in counts.iterrows():
        lat, lon = village_coords(village)
        points.append((lat, lon))
        high, med, low = int(row["High"]), int(row["Medium"]), int(row["Low"])
        popup = (f"<b>{village}</b><br>High risk: {high}<br>Medium risk: {med}<br>"
                 f"Low risk: {low}<br>People with visits: {high + med + low}")
        folium.CircleMarker(
            location=(lat, lon), radius=min(10 + 2 * high, 30),
            color=risk_color(high), fill=True, fill_color=risk_color(high), fill_opacity=0.7,
            weight=2, tooltip=f"{village}: {high} high-risk", popup=folium.Popup(popup, max_width=240),
        ).add_to(fmap)
    if len(points) > 1:
        fmap.fit_bounds([[min(p[0] for p in points), min(p[1] for p in points)],
                         [max(p[0] for p in points), max(p[1] for p in points)]], padding=(30, 30))
    return fmap


def render_map(latest, height=480):
    st.markdown("### Village risk map")
    fmap = build_map(latest)
    if fmap is None:
        st.info("No data to show on the map for these filters.")
        return
    components.html(fmap.get_root().render(), height=height)
    st.caption("Circle colour = high-risk cases in the village (green 0-2, orange 3-4, red 5 or more); "
               "bigger circle = more cases. Click a circle for details. "
               "Village positions are approximate (demo data). The map background needs internet.")
