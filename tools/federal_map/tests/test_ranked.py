"""Ranked lists for the what-if view (feeds/ranked.py)."""
import json
import sys
from pathlib import Path

import pytest

FM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FM / "feeds"))
import access  # noqa: E402
import ranked  # noqa: E402

DATA = FM / "page" / "data"


@pytest.fixture(scope="module")
def built():
    f = DATA / "er_ranked.json"
    if not f.exists():
        pytest.skip("er_ranked.json not built")
    return json.loads(f.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def tracts():
    return ranked.read_tracts()


def test_every_neighborhood_with_door_times_has_a_list_of_8_or_more(built):
    times = access.read_door_times(ranked.DOOR_TIMES)
    assert set(built["lists"]) == set(times)
    assert len(built["lists"]) == 1321
    assert min(len(v) for v in built["lists"].values()) >= 8


def test_entries_rise_in_minutes(built):
    for g, lst in built["lists"].items():
        mins = [m for _, m in lst]
        assert mins == sorted(mins), g
        assert len({d for d, _ in lst}) == len(lst), g


def test_entries_1_and_2_equal_the_tract_table(built, tracts):
    doors = built["doors"]
    for g, lst in built["lists"].items():
        t = tracts[g]
        assert (doors[lst[0][0]], lst[0][1]) == (t["n1"], t["m1"]), g
        assert (doors[lst[1][0]], lst[1][1]) == (t["n2"], t["m2"]), g


def test_every_door_index_resolves_to_a_name(built):
    names = ranked.read_names()
    n = len(built["doors"])
    assert n == 110
    for d in built["doors"]:
        assert names.get(d), d
    for lst in built["lists"].values():
        for i, _ in lst:
            assert 0 <= i < n


def test_file_is_small(built):
    assert (DATA / "er_ranked.json").stat().st_size < 300_000


def test_border_file_holds_every_listed_door_and_draws_only_the_used(built, tracts):
    border = {f["properties"]["id"]: f["properties"]
              for f in json.loads((DATA / "border_hospitals.geojson").read_text(encoding="utf-8"))["features"]}
    sc = {f["properties"]["id"] for f in json.loads((DATA / "hospitals.geojson").read_text(encoding="utf-8"))["features"]
          if f["properties"].get("er")}
    across = {d for d in built["doors"] if d not in sc}
    assert set(border) == across and len(border) == 47
    used = {t[k] for t in tracts.values() for k in ("n1", "n2") if t[k] in border}
    assert {i for i, p in border.items() if p["drawn"]} == used
    for p in border.values():
        assert p["name"] and p["city"] and p["state"] in ("NC", "GA")


def fixture_times(second_first=False):
    """Two neighborhoods; one door pair that the tract table below disagrees with when second_first is set."""
    a = {"420001": 600.0, "420002": 700.0, "420003": 800.0}
    b = {"420001": 900.0, "420002": 500.0, "420003": 950.0}
    if second_first:
        a = {"420001": 700.0, "420002": 600.0, "420003": 800.0}
    return {"45001000100": a, "45001000200": b}


TRACTS = {"45001000100": {"n1": "hospital:420001", "m1": 10.0, "n2": "hospital:420002", "m2": 11.7},
          "45001000200": {"n1": "hospital:420002", "m1": 8.3, "n2": "hospital:420001", "m2": 15.0}}
NAMES = {"hospital:42000%d" % i: "Hospital %d" % i for i in (1, 2, 3)}


def test_fixture_builds():
    out = ranked.build(fixture_times(), TRACTS, NAMES)
    assert out["doors"] == ["hospital:420001", "hospital:420002", "hospital:420003"]
    assert out["lists"]["45001000100"] == [[0, 10.0], [1, 11.7], [2, 13.3]]


def test_a_neighborhood_whose_nearest_differs_stops_with_its_geoid():
    with pytest.raises(ranked.RankedError, match="45001000100"):
        ranked.build(fixture_times(second_first=True), TRACTS, NAMES)


def test_a_door_with_no_name_stops_with_its_key():
    names = dict(NAMES)
    del names["hospital:420003"]
    with pytest.raises(ranked.RankedError, match="hospital:420003"):
        ranked.build(fixture_times(), TRACTS, names)


def test_border_features_keep_listed_doors_and_mark_drawn_ones():
    sys.path.insert(0, str(FM / "feeds"))
    import hospitals as h
    info = {"hospital:110028": {"name": "X", "city": "Y", "state": "GA", "lon": -82.0, "lat": 33.4},
            "hospital:110029": {"name": "Z", "city": "W", "state": "GA", "lon": -82.1, "lat": 33.5}}
    tr = [{"n1": "hospital:110028", "n2": None}]
    feats = h.border_features(tr, info, {"hospital:110029"})
    drawn = {f["properties"]["id"]: f["properties"]["drawn"] for f in feats}
    assert drawn == {"hospital:110028": True, "hospital:110029": False}
