"""The road model's speed rules (feeds/roads.py, feeds/drive_model.json) against their sources: OSRM's car profile and
SC Code 56-5-1520, both saved raw in raw/er-drive-speeds-2026-11-29/."""
import re
import sys
from pathlib import Path

FM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FM / "feeds"))
import roads  # noqa: E402

RAW = roads.pr.paths.RAW_ROOT / "er-drive-speeds-2026-11-29"


def car_lua_kmh():
    """{class: km/h} from the saved OSRM car profile's speed table."""
    text = (RAW / "osrm_car_profile_car.lua").read_text(encoding="utf-8")
    block = text[text.index("speeds = Sequence"):]
    block = block[:block.index("}")]
    return {k: int(v) for k, v in re.findall(r"(\w+)\s*=\s*(\d+)", block)}


def test_osrm_profile_speeds_are_the_saved_car_profile():
    kmh = car_lua_kmh()
    p = roads.MODEL["profiles"]["osrm_car"]
    for cls in roads.MODEL["keep_classes"]:
        assert abs(p["default_mph"][cls] - kmh[cls] / roads.KMH_PER_MPH) < 0.01, cls
    assert "speed_reduction           = 0.8" in (RAW / "osrm_car_profile_car.lua").read_text(encoding="utf-8")
    assert p["maxspeed_factor"] == 0.8


def test_connector_drives_at_the_profile_speed_of_the_dropped_roads():
    """The straight connector stands in for the small roads the run leaves out, so it takes the saved OSRM car
    profile's speed for them (unclassified and residential, 25 km/h), not a faster guess."""
    kmh = car_lua_kmh()
    assert kmh["unclassified"] == kmh["residential"] == 25
    assert not {"unclassified", "residential"} & set(roads.MODEL["keep_classes"])
    assert abs(roads.MODEL["connector_mph"] - kmh["residential"] / roads.KMH_PER_MPH) < 0.01


def test_negative_old_connector_speed_is_caught():
    """The old 20 mph connector is faster than the profile's small-road speed: the test above would fail on it."""
    assert abs(20 - car_lua_kmh()["residential"] / roads.KMH_PER_MPH) >= 0.01


def test_posted_profile_follows_sc_code_56_5_1520():
    text = (RAW / "sc_code_title56_ch5.html").read_text(encoding="utf-8")
    assert "seventy miles an hour on the interstate highway system" in text
    assert "fifty-five miles an hour in other locations" in text
    p = roads.MODEL["profiles"]["posted_limit"]["default_mph"]
    assert p["motorway"] == 70 and p["trunk"] == 60 and p["primary"] == p["secondary"] == p["tertiary"] == 55


def test_maxspeed_tags_read_as_mph():
    assert roads.parse_mph("55 mph") == 55
    assert roads.parse_mph("45 mph;55 mph") == 45
    assert abs(roads.parse_mph("100") - 62.14) < 0.01  # a bare number is km/h
    assert roads.parse_mph(None) is None and roads.parse_mph("signals") is None


def test_speed_rule_uses_tag_then_class_default():
    m = dict(roads.MODEL, profile="osrm_car")
    assert roads.mph("55 mph", "primary", m) == 44.0
    assert roads.mph(None, "primary", m) == m["profiles"]["osrm_car"]["default_mph"]["primary"]
    m = dict(roads.MODEL, profile="posted_limit")
    assert roads.mph("45 mph", "secondary", m) == 45 and roads.mph(None, "secondary", m) == 55


def test_default_is_no_speeding():
    """The access studies drive at the posted limit with no urgency factor (SOURCES.md)."""
    assert roads.MODEL["speeding_factor"] == 1.0


def test_parallel_edges_keep_the_quickest():
    """Two ways sharing a node pair (2 and 3 minutes): one edge at 2, never 5 (Sol audit 2026-11-29 finding 5)."""
    import numpy as np
    us, vs, ms = roads.quickest_edges(np.array([0, 0, 1]), np.array([1, 1, 2]), np.array([3.0, 2.0, 4.0]))
    assert list(zip(us.tolist(), vs.tolist(), ms.tolist())) == [(0, 1, 2.0), (1, 2, 4.0)]


def fake_run(points):
    """A Run with only its access points set: points = [(lon, lat, minutes, door index)]."""
    import numpy as np
    r = roads.Run.__new__(roads.Run)
    r.model = roads.MODEL
    r.ids = ["hospital:A", "hospital:B"]
    a = np.array(points, dtype=float)
    r.p_lon, r.p_lat, r.p_t, r.p_k = a[:, 0], a[:, 1], a[:, 2], a[:, 3].astype(int)
    r.ptree = None
    return r


def drawn_step(cs_areas, lon, lat):
    """The first 3-minute step whose area holds the place, or None."""
    import shapely
    p = shapely.Point(lon, lat)
    return next((t for t in sorted(cs_areas) if cs_areas[t].covers(p)), None)


def test_minutes_and_drawing_share_one_access_rule():
    """Sol audit 2026-11-29 finding 3: sixteen slow points beside a place and one quick point 1 km off. The place's
    minutes and the drawn zone both come from the quick point."""
    import zones
    slow = [(-81.0 + i * 1e-5, 34.0, 30.0, 0) for i in range(16)]
    quick = [(-81.0 + 1 / roads.KX, 34.0, 0.0, 0)]
    run = fake_run(slow + quick)
    n1, m1, _, _ = run.at([-81.0], [34.0])[0]
    v = roads.MODEL["connector_mph"] * roads.KMH_PER_MPH / 60
    assert n1 == "hospital:A" and abs(m1 - 1 / v) < 0.1
    step = drawn_step(zones.nearest_areas(roads.door_areas(run)), -81.0, 34.0)
    assert step is not None and step - 3 < m1 <= step


def test_second_door_is_a_different_door_reached_from_the_place():
    """Sol audit 2026-11-29 finding 4: door A beside one road point, door B beside another 1 km away. The midpoint is
    within a few minutes of both, in the minutes and in the drawn second-door zones."""
    import zones
    x = 1 / roads.KX
    run = fake_run([(-81.0, 34.0, 0.0, 0), (-81.0, 34.0, 30.0, 1),
                    (-81.0 + x, 34.0, 0.0, 1), (-81.0 + x, 34.0, 30.0, 0)])
    mid = -81.0 + x / 2
    n1, m1, n2, m2 = run.at([mid], [34.0])[0]
    assert {n1, n2} == {"hospital:A", "hospital:B"} and m2 < 3
    step = drawn_step(zones.next_areas(roads.door_areas(run)), mid, 34.0)
    assert step == 3


def test_negative_one_door_has_no_second_zone_nearby():
    """Only door A near the place: no second-door zone within 3 minutes there."""
    import zones
    run = fake_run([(-81.0, 34.0, 0.0, 0), (-81.0 + 1 / roads.KX, 34.0, 0.0, 0)])
    assert drawn_step(zones.next_areas(roads.door_areas(run)), -81.0, 34.0) is None


def test_negative_wrong_class_speed_is_caught():
    kmh = car_lua_kmh()
    assert abs(65 / roads.KMH_PER_MPH - kmh["secondary"] / roads.KMH_PER_MPH) > 0.01
