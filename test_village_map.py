"""
Tests for village_map.py.   Run:  python -m pytest test_village_map.py -v
"""
import pandas as pd

import village_map


def latest_df(rows):
    return pd.DataFrame(rows, columns=["village", "risk_level"])


def test_color_thresholds():
    assert village_map.risk_color(0) == village_map.GREEN
    assert village_map.risk_color(2) == village_map.GREEN
    assert village_map.risk_color(3) == village_map.ORANGE
    assert village_map.risk_color(4) == village_map.ORANGE
    assert village_map.risk_color(5) == village_map.RED
    assert village_map.risk_color(40) == village_map.RED


def test_known_villages_have_distinct_positions():
    spots = {village_map.village_coords(v) for v in village_map.COORDS}
    assert len(spots) == len(village_map.COORDS)


def test_unknown_village_gets_stable_position():
    a = village_map.village_coords("Brand New Village")
    assert a == village_map.village_coords("Brand New Village")
    assert a != village_map.village_coords("Another New Village")


def test_empty_data_gives_no_map():
    assert village_map.build_map(latest_df([])) is None
    assert village_map.build_map(None) is None


def test_map_has_one_marker_per_village_with_right_colours():
    rows = ([("Mallapura", "High")] * 6 + [("Hoskote", "High")] * 3 +
            [("Budigere", "High")] * 1 + [("Budigere", "Low")] * 4)
    html = village_map.build_map(latest_df(rows)).get_root().render()
    assert html.count("L.circleMarker(") == 3
    assert village_map.RED in html and village_map.ORANGE in html and village_map.GREEN in html
    for name in ("Mallapura", "Hoskote", "Budigere"):
        assert name in html


def test_village_with_only_low_risk_is_green():
    html = village_map.build_map(latest_df([("Hoskote", "Low")] * 3)).get_root().render()
    assert village_map.GREEN in html
    assert village_map.RED not in html
    assert village_map.ORANGE not in html
