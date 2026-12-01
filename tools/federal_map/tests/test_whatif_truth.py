"""The first-open rule against a second router (the truth gate: every layer is held to an answer key from outside our code).

Answer key from outside our code: the second router's saved table in
raw/map-truth-review-2026-11-29/osrm_results.json (171 random neighborhood centers, each routed to
81 doors; the door order is in osrm_inputs.json). The saved lists in page/data/er_ranked.json were picked by a
different source (OpenTimes), so the test shows they hold the right door at every depth a closed set reaches. It does
not test the routing engine: both servers run OSRM on OpenStreetMap roads.
"""
import json
import math
import random
import sys
from pathlib import Path

import pytest

FM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FM / "feeds"))
import areas  # noqa: E402
import hospitals as hosp_feed  # noqa: E402
import whatif  # noqa: E402

DATA = FM / "page" / "data"
REVIEW = areas.paths.RAW_ROOT / "map-truth-review-2026-11-29"
MATCH_KM = 0.6          # a word-id campus is the nearest South Carolina emergency room within this distance
WITHIN_TO_BEST_MIN = 2  # our first open door is within this of the router's quickest open door, by the router
MINUTES_GAP = 5         # and our minutes to it are within this of the router's minutes to it
MAX_SKIPPED = 0.05


def km(lon1, lat1, lon2, lat2):
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))


def sc_door_points():
    data = json.loads((DATA / "hospitals.geojson").read_text(encoding="utf-8"))
    return {f["properties"]["id"]: tuple(f["geometry"]["coordinates"]) for f in data["features"]
            if f["properties"].get("er")}


def panel_door_ids():
    """The panel's 81 doors as map door ids: by Medicare number where the panel id is hospital:<number>, and for its
    campuses with word ids by position (the nearest South Carolina emergency room within MATCH_KM)."""
    pts = sc_door_points()
    out = []
    for d in json.loads((REVIEW / "osrm_inputs.json").read_text(encoding="utf-8"))["destinations"]:
        if d["id"].startswith("hospital:"):
            out.append(d["id"])
            continue
        near = sorted((km(d["lon"], d["lat"], lon, lat), hid) for hid, (lon, lat) in pts.items())[0]
        out.append(near[1] if near[0] <= MATCH_KM else None)
    return out


def router_table():
    """{geoid: {map door id: minutes}} for the 171 random neighborhood centers."""
    ids = panel_door_ids()
    out = {}
    for r in json.loads((REVIEW / "osrm_results.json").read_text(encoding="utf-8")):
        if r["origin"]["id"].startswith("tract:"):
            out[r["origin"]["tract"]] = {h: s / 60 for h, s in zip(ids, r["durations"]) if h and s is not None}
    return out


def evaluate(ranked, router, closed_sets, rule):
    """Run `rule(entries, closed index set)` for every panel neighborhood whose nearest door is closed in each set.
    Counts: cases, skipped (the answer is a door the panel never routed), runouts (no answer), misses (a closed door
    answered, a door more than WITHIN_TO_BEST_MIN behind the router's quickest open one, or minutes more than
    MINUTES_GAP from the router's) and the largest minutes gap."""
    doors = ranked["doors"]
    index = {d: i for i, d in enumerate(doors)}
    c = {"cases": 0, "skipped": 0, "runouts": 0, "misses": 0, "max_gap": 0.0}
    for closed_ids in closed_sets:
        closed = {index[d] for d in closed_ids}
        for g, secs in router.items():
            entries = ranked["lists"][g]
            if entries[0][0] not in closed:
                continue
            c["cases"] += 1
            ans = rule(entries, closed)
            if ans is None:
                c["runouts"] += 1
                continue
            if ans["door"] in closed:
                c["misses"] += 1
                continue
            door = doors[ans["door"]]
            if door not in secs:
                c["skipped"] += 1
                continue
            best = min(m for d, m in secs.items() if d not in closed_ids)
            gap = abs(ans["min"] - secs[door])
            c["max_gap"] = max(c["max_gap"], gap)
            if secs[door] - best > WITHIN_TO_BEST_MIN or gap > MINUTES_GAP:
                c["misses"] += 1
    return c


def second_nearest_always(entries, closed):
    """The old rule: always answer the second-nearest (n2), closed or not."""
    return {"i": 1, "door": entries[1][0], "min": entries[1][1]} if len(entries) > 1 else None


def first_two_only(entries, closed):
    return whatif.first_open(entries[:2], closed)


@pytest.fixture(scope="module")
def ranked():
    f = DATA / "er_ranked.json"
    if not f.exists():
        pytest.skip("er_ranked.json not built")
    return whatif.read_ranked()


@pytest.fixture(scope="module")
def router():
    return router_table()


def sc_doors(ranked):
    return sorted(d for d in sc_door_points() if d in set(ranked["doors"]))


def scenario_sets():
    """Each scenario's hospitals at each of its stops (feeds/scenarios.py, step 4)."""
    try:
        import scenarios
    except ImportError:
        return []
    sets = scenarios.closed_sets()
    assert sets, "scenarios.py gives no closed sets"
    return sets


def random_sets(ranked, n=300):
    rng = random.Random(20261130)
    pool = sc_doors(ranked)
    return [sorted(rng.sample(pool, rng.randint(2, 6))) for _ in range(n)]


def test_every_panel_campus_with_a_word_id_is_a_map_door():
    ids = panel_door_ids()
    dests = json.loads((REVIEW / "osrm_inputs.json").read_text(encoding="utf-8"))["destinations"]
    word = [(d["id"], h) for d, h in zip(dests, ids) if not d["id"].startswith("hospital:")]
    assert len(word) == 10 and all(h for _, h in word), word


def test_truth_whatif_first_open(ranked, router):
    assert len(router) == 171
    singles = [[d] for d in sc_doors(ranked)]
    sets = singles + scenario_sets() + random_sets(ranked)
    one = evaluate(ranked, router, singles, whatif.first_open)
    allsets = evaluate(ranked, router, sets, whatif.first_open)
    for res in (one, allsets):
        assert res["misses"] == 0 and res["runouts"] == 0, res
        assert res["skipped"] <= MAX_SKIPPED * res["cases"], res
    assert one["cases"] >= 100 and allsets["cases"] >= 2000, (one, allsets)
    assert allsets["max_gap"] <= MINUTES_GAP


def test_negative_always_the_second_nearest_fails(ranked, router):
    """The old rule answers a closed door wherever the first two are both closed."""
    res = evaluate(ranked, router, random_sets(ranked), second_nearest_always)
    assert res["misses"] > 0, res


def test_negative_lists_cut_to_two_entries_run_out(ranked, router):
    res = evaluate(ranked, router, random_sets(ranked), first_two_only)
    assert res["runouts"] > 0, res


def test_truth_whatif_single_equals_record(ranked):
    """A sameness check on our own files, listed for the record; it counts toward no gate. For each of the 63 doors,
    what_if with that door alone gives the numbers hospitals.reliance gives, and its `dest` groups are the lines
    areas.routes draws."""
    tracts = whatif.read_tracts()
    plist = list(tracts.values())
    doors = sc_doors(ranked)
    assert len(doors) == 63
    hosp = {}
    for name in ("hospitals.geojson", "border_hospitals.geojson"):
        for f in json.loads((DATA / name).read_text(encoding="utf-8"))["features"]:
            p = f["properties"]
            if name == "hospitals.geojson" and not p["er"]:
                continue
            hosp[p["id"]] = {"name": p["name"], "city": p["city"], "lon": f["geometry"]["coordinates"][0],
                             "lat": f["geometry"]["coordinates"][1]}
    lines = areas.routes(plist, hosp)
    for d in doors:
        want = hosp_feed.reliance(plist, d)
        got = whatif.what_if(ranked, tracts, [d])
        assert got["people"] == want["people"], d
        assert got["pushed"] == want["pushed"], d
        assert got["added_min"] == want["added_min"], d
        assert got["far_min"] == want["far_min"], d
        assert got["out_people"] == want["no_other"], d
        mine = {r["to"]: r for r in got["dest"]}
        for f in lines:
            p = f["properties"]
            if p["from_id"] != d or f["geometry"]["type"] != "LineString":
                continue
            r = mine[p["to_id"]]
            assert (r["people"], r["added_min"]) == (p["people"], p["added_min"]), (d, p["to_id"])
            assert [round(r["lon"], 5), round(r["lat"], 5)] == f["geometry"]["coordinates"][0], (d, p["to_id"])


def test_what_if_basics(ranked):
    tracts = whatif.read_tracts()
    none = whatif.what_if(ranked, tracts, [])
    assert none["people"] == 0 and none["changed"] == {} and none["added_min"] is None
    # closing every South Carolina door leaves lists that hold only border doors answering, never a closed door
    everything = whatif.what_if(ranked, tracts, sc_doors(ranked))
    for c in everything["changed"].values():
        assert c["to"] is None or c["to"] not in everything["closed"]
