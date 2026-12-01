"""Statewide checks of the drive-time shading, over every emergency room and every shaded area (no sample).

Used by tests/test_shading.py and probe_map.py. Pure functions on GeoJSON dicts; no network.

The shading is drawn from road-traced drive-time zones (page/data/drive_zones.geojson, feeds/zones.py).
own_spot_problems: every emergency room's door must sit in an area of the shortest band (under 10 minutes).
shortest_zone_problems: every door in South Carolina must sit in the first zone (reached within 3 minutes).
neighbor_problems: run on the tract shapes as drawn (tracts_as_drawn: each tract carries the zone under its center of
    population); for every pair of touching areas with the same nearest emergency room, an area whose center is
    at least NEAR_KM closer to that door in a straight line must not be drawn more than SLACK_MIN minutes farther,
    or, where the door routes over every road (door_routes) already make the nearer tract farther, more than that
    route gap plus one drawn step. A real
    road detour (a lake with no bridge) shows in those routes; the old centroid-to-centroid method's inversions
    beside most hospitals did not. Each problem names both tracts, so a reader can check the road.
zone_jumps: touching drawn zones (the beyond-the-hour area too) more than JUMP_MIN minutes apart.
"""
import json
import math
import sys
from pathlib import Path

import shapely
from shapely.geometry import Point, shape

sys.path.insert(0, str(Path(__file__).resolve().parent))  # zones.py, also under python -I

NEAR_KM = 3.0
SLACK_MIN = 8.0
SHORTEST = 10.0
DETOUR_ROUNDING = 3.0  # minutes: one drawn step (pull_isochrones.STEP), two tracts each up to half a step off


def km(a, b):
    k = math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((a[0] - b[0]) * k, a[1] - b[1]) * 111.32


def _index(areas_fc):
    props = [f["properties"] for f in areas_fc["features"]]
    geoms = [shape(f["geometry"]) for f in areas_fc["features"]]
    return props, geoms, shapely.STRtree(geoms)


def own_spot_problems(areas_fc, doors):
    """doors: {hospital id: (lon, lat)} for every emergency room drawn. Returns [(id, area id or None, minutes)].
    areas_fc: the drawn zones (drive_zones.geojson, kind nearest) or any areas with m1 and a geoid or id."""
    props, geoms, tree = _index(areas_fc)
    out = []
    for hid in sorted(doors):
        hits = [int(i) for i in tree.query(Point(doors[hid]), predicate="intersects")]
        if not hits:
            continue  # a border hospital outside South Carolina: no South Carolina area under it
        m = min((props[i]["m1"] for i in hits if props[i]["m1"] is not None), default=None)
        if m is None or m >= SHORTEST:
            out.append((hid, props[hits[0]].get("geoid", props[hits[0]].get("id")), m))
    return out


def shortest_zone_problems(zones_fc, doors):
    """Every door inside South Carolina must sit in a zone of the first step (reached within zones.STEP minutes).
    Returns [(id, zone id or None, zone's hi)]."""
    import zones
    s = zones.Sampler(zones_fc, "nearest")
    out = []
    for hid in sorted(doors):
        z = s.zone_at(*doors[hid])
        if z is None:
            continue  # outside the state: no zone drawn under it
        if z["hi"] != zones.pi.STEP:
            out.append((hid, z["id"], z["hi"]))
    return out


JUMP_MIN = 9          # minutes: touching drawn zones further apart than this are listed
JUMP_SHARED_KM = 0.05  # a shared edge shorter than this is a corner, not a border


def beyond_hi():
    """The step value the beyond-the-hour area (hi null) is compared at: the first step past TOP (63), the least it
    can be."""
    import zones
    return zones.pi.TOP + zones.pi.STEP


def zone_jumps(zones_fc, min_jump=JUMP_MIN):
    """Every pair of touching drawn zone parts (kind nearest, a real border) whose steps differ by more than min_jump
    minutes: [(smaller hi, larger hi, inside point of the smaller part, inside point of the larger part)], points
    rounded to 0.01, one entry per touching pair (a list, so a second border between the same two kinds of zone
    still counts; rerun audit 2026-11-29 finding 4). This covers the areas actually drawn, inside tracts too (Sol
    audit 2026-11-29 finding 2), and the beyond-the-hour area (hi null), compared and reported at beyond_hi() (63;
    rerun audit 2026-11-29 finding 2). A real jump is a river, marsh or ridge a road reaches from one
    side only."""
    parts, his = [], []
    for f in zones_fc["features"]:
        p = f["properties"]
        if p.get("kind", "nearest") != "nearest":
            continue
        for g in shapely.get_parts(shape(f["geometry"])):
            parts.append(g)
            his.append(beyond_hi() if p["hi"] is None else p["hi"])
    tree = shapely.STRtree(parts)
    def pt(g):
        x, y = g.representative_point().coords[0]
        return (round(x, 2), round(y, 2))

    out = []
    for i, g in enumerate(parts):
        for j in tree.query(g, predicate="intersects"):
            j = int(j)
            if j <= i or abs(his[j] - his[i]) <= min_jump:
                continue
            if shapely.length(shapely.intersection(g.boundary, parts[j].boundary)) * 100 < JUMP_SHARED_KM:
                continue
            lo, hi = (i, j) if his[i] < his[j] else (j, i)
            out.append((his[lo], his[hi], pt(parts[lo]), pt(parts[hi])))
    return sorted(out)


def tracts_as_drawn(zones_fc, data_dir):
    """The census tract shapes, each carrying m1, the drawn zone's minutes at its center of population (what the map
    shows where the tract's people live), and n1, its nearest emergency room by the door-route table (tracts.geojson).
    The neighbor rule runs on these (geoid, n1, m1), as it did on the old one-color-per-tract shading."""
    import zones
    data_dir = Path(data_dir)
    s = zones.Sampler(zones_fc, "nearest")
    shapes = json.loads((data_dir / "tract_areas.geojson").read_text(encoding="utf-8"))
    tracts = {f["properties"]["geoid"]: (tuple(f["geometry"]["coordinates"]), f["properties"]["n1"])
              for f in json.loads((data_dir / "tracts.geojson").read_text(encoding="utf-8"))["features"]}
    feats = []
    for f in shapes["features"]:
        g = f["properties"]["geoid"]
        z = s.zone_at(*tracts[g][0]) if g in tracts else None
        feats.append({"type": "Feature", "geometry": f["geometry"],
                      "properties": {"geoid": g, "n1": tracts[g][1] if g in tracts else None,
                                     "m1": z["m1"] if z else None}})
    return {"type": "FeatureCollection", "features": feats}


def broken_fixture(areas_fc, centers, doors):
    """The old fault rebuilt on purpose: areas within 4 km of their emergency room's door drawn at 25 minutes, areas
    7 km or more out at 10 minutes or less. A check that passes this fixture cannot see the fault."""
    fc = json.loads(json.dumps(areas_fc))
    for f in fc["features"]:
        p = f["properties"]
        if p["n1"] in doors and p["m1"] is not None:
            d = km(centers[p["geoid"]], doors[p["n1"]])
            if d < 4:
                p["m1"] = 25.0
            elif d >= 7:
                p["m1"] = min(p["m1"], 10.0)
    return fc


def load_page_data(data_dir):
    """(zones, centers, doors) from the page's data folder: zones the drawn nearest-door zones (drive_zones.geojson,
    kind nearest), centers the tract centers of population, doors every emergency room drawn."""
    data_dir = Path(data_dir)
    rd = lambda n: json.loads((data_dir / n).read_text(encoding="utf-8"))  # noqa: E731
    z = rd("drive_zones.geojson")
    areas = {"type": "FeatureCollection", "features": [f for f in z["features"] if f["properties"]["kind"] == "nearest"]}
    centers = {f["properties"]["geoid"]: tuple(f["geometry"]["coordinates"]) for f in rd("tracts.geojson")["features"]}
    doors = {}
    for n in ("hospitals.geojson", "border_hospitals.geojson"):
        for f in rd(n)["features"]:
            if f["properties"].get("er", True):
                doors[f["properties"]["id"]] = tuple(f["geometry"]["coordinates"])
    return areas, centers, doors


def door_routes(path=None):
    """{tract geoid: {hospital id: minutes}} from the saved door routes (door_times.csv: OSRM over every OpenStreetMap
    road, tract center of population to each door), independent of the main-road run that draws the zones."""
    import zones
    return {g: {f"hospital:{c}": m for m, c in v} for g, v in zones.door_minutes(path or zones.DOOR_TIMES).items()}


def neighbor_problems(areas_fc, centers, doors, near_km=NEAR_KM, slack_min=SLACK_MIN, routes=None):
    """centers: {geoid: (lon, lat)} tract centers of population. Returns [(near geoid, far geoid, hospital id,
    near km, far km, near minutes, far minutes)] for every touching pair breaking the rule.
    routes (door_routes()): where the door routes over every road show the nearer tract's drive to that door is
    itself longer than the farther tract's (a river or swamp the roads go round), the drawing may be inverted by that
    route gap plus one drawn step (each tract shows its step's middle, up to half a step off: DETOUR_ROUNDING), never
    by the full slack on top (open-findings audit 2026-11-29 finding 1): a pair fails when near minutes > far minutes +
    max(slack_min, route gap + DETOUR_ROUNDING). Without a route for both tracts, or with no route gap, the plain
    rule holds."""
    props, geoms, tree = _index(areas_fc)
    out = []
    for i, p in enumerate(props):
        if p["m1"] is None or p["n1"] not in doors:
            continue
        for j in tree.query(geoms[i], predicate="touches"):
            q = props[int(j)]
            if q["n1"] != p["n1"] or q["m1"] is None:
                continue
            door = doors[p["n1"]]
            dp, dq = km(centers[p["geoid"]], door), km(centers[q["geoid"]], door)
            rp = (routes or {}).get(p["geoid"], {}).get(p["n1"])
            rq = (routes or {}).get(q["geoid"], {}).get(p["n1"])
            gap = rp - rq if rp is not None and rq is not None else 0.0
            allowed = max(slack_min, gap + DETOUR_ROUNDING) if gap > 0 else slack_min
            if dp + near_km <= dq and p["m1"] > q["m1"] + allowed:
                out.append((p["geoid"], q["geoid"], p["n1"], round(dp, 1), round(dq, 1), p["m1"], q["m1"]))
    return out


def main(argv):
    """PY feeds/shading_check.py [data dir]: prints one JSON line with the counts and the first problems (the probe
    runs this, since the probe's browser python has no shapely)."""
    data = Path(argv[0]) if argv else Path(__file__).resolve().parents[1] / "page" / "data"
    zones_fc, centers, doors = load_page_data(data)
    drawn = tracts_as_drawn(zones_fc, data)
    routes = door_routes()
    nb = neighbor_problems(drawn, centers, doors, routes=routes)
    own = own_spot_problems(zones_fc, doors)
    first = shortest_zone_problems(zones_fc, doors)
    neg = neighbor_problems(broken_fixture(drawn, centers, doors), centers, doors, routes=routes)
    print(json.dumps({"areas": len(drawn["features"]), "zones": len(zones_fc["features"]), "doors": len(doors),
                      "neighbor": nb[:5], "neighbor_n": len(nb), "own": own[:5], "own_n": len(own),
                      "first_zone_n": len(first), "first_zone": first[:5], "broken_neighbor_n": len(neg)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
