"""Road-traced drive-time zones for the hospital map's shading, merged so each place takes its nearest emergency room.

    PY tools/federal_map/feeds/zones.py

Reads the saved Valhalla answers (pull_isochrones.py; hashes checked) and, with no network, writes
page/data/drive_zones.geojson, the file the page's drive-time layer draws. Two kinds of feature, one per step:
  kind "nearest"  the places that first come within `hi` minutes of an emergency room door (and not within
                  lo = hi - STEP): m1 the middle of the step (hi - STEP/2). The last feature (hi null, m1 null) is the
                  rest of the state: no door within TOP minutes by road.
  kind "next"     the same for the SECOND emergency room (no page control draws these; the switch that did was
                  removed, and the shipped file carries no next zones, roads.py --drop-next): the places that
                  first come within `hi` minutes of two different doors; m2 the middle of the step, null past TOP.
Merge rule (nearest door wins): area(door, t) is the door's t-minute contour, made to contain its smaller ones; the
nearest layer's area at t is the union over every door, the next layer's the union of every place inside two doors'
areas. Each is simplified by SIMPLIFY (about 200 m), its holes under MIN_PART_KM2 filled, and made to contain the one
before; step t's zone is the area at t minus the area at t - STEP, clipped to the state (the union of the page's
census tract shapes). Parts smaller than MIN_PART_KM2 (slivers where two contour edges nearly meet) join the touching
zone they share the most edge with. No grid: every edge is a Valhalla contour or the state line.

zone_at() reads the drawn value at a point; error_table() holds the zones to the door-route minutes already in the repo
(raw/shading-split-2026-11-29/door_times/door_times.csv, tract center of population to door).
"""
import csv
import json
import statistics
import sys
from pathlib import Path

import shapely
from shapely.geometry import Point, mapping, shape

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pull_isochrones as pi  # noqa: E402
from sc_data import state  # noqa: E402

PAGE_DATA = pi.PAGE_DATA
OUT = PAGE_DATA / "drive_zones.geojson"
DOOR_TIMES = pi.paths.RAW_ROOT / "shading-split-2026-11-29" / "door_times" / "door_times.csv"
SIMPLIFY = 0.008    # degrees, about 800 m: each area is widened by half this, then its outline simplified by this
#                     (widening first keeps the thin road-following fingers a plain simplify cuts off)
DOOR_KM = 1.5       # within this of a door the area is kept exactly as the router drew it
PRECISION = 0.0005  # degrees, about 50 m
MIN_PART_KM2 = 1.0  # a zone part or hole smaller than this joins its neighbor (a sliver, not a place)
KM2_PER_DEG2 = state.KM2_PER_DEG2  # at the middle latitude of the state's bounds (config/state.json)
ERROR_OK = 5.0      # minutes: the accepted error, plus or minus


def contours(saved):
    """{hospital id: {minutes: polygon}} from the saved replies, each door's areas made nested (t contains t - STEP)."""
    raw = {}
    for (hid, _), body in saved.items():
        for f in json.loads(body)["features"]:
            g = shapely.make_valid(shape(f["geometry"]))
            raw.setdefault(hid, {})[int(round(f["properties"]["contour"]))] = g
    out = {}
    for hid, by_t in raw.items():
        if sorted(by_t) != pi.CONTOURS:
            raise ValueError(f"{hid}: contours {sorted(by_t)} are not {pi.CONTOURS}")
        acc, nested = None, {}
        for t in pi.CONTOURS:
            acc = by_t[t] if acc is None else shapely.union(acc, by_t[t])
            nested[t] = acc
        out[hid] = nested
    return out


def state_outline(data_dir=PAGE_DATA):
    fc = json.loads((Path(data_dir) / "tract_areas.geojson").read_text(encoding="utf-8"))
    return shapely.make_valid(shapely.union_all([shape(f["geometry"]) for f in fc["features"]]))


def polys(g):
    """Only the area parts of a geometry (an overlay can leave lines or points on shared edges)."""
    parts = [p for p in shapely.get_parts(g) if p.geom_type in ("Polygon", "MultiPolygon") and not p.is_empty]
    return shapely.union_all(parts) if parts else shapely.Polygon()


def nearest_areas(cs):
    """{t: the places within t minutes of at least one door}."""
    return {t: shapely.union_all([cs[h][t] for h in sorted(cs)]) for t in pi.CONTOURS}


def next_areas(cs):
    """{t: the places within t minutes of at least two different doors}."""
    hids = sorted(cs)
    out = {}
    for t in pi.CONTOURS:
        gs = [cs[h][t] for h in hids]
        tree = shapely.STRtree(gs)
        parts = []
        for i, g in enumerate(gs):
            nb = [gs[int(j)] for j in tree.query(g, predicate="intersects") if int(j) > i]
            if nb:
                parts.append(shapely.intersection(g, shapely.union_all(nb)))
        out[t] = polys(shapely.union_all(parts)) if parts else shapely.Polygon()
    return out


def fill_small_holes(g, min_km2=MIN_PART_KM2):
    """g with every hole smaller than min_km2 filled (an unreached pocket that small is a contour artifact)."""
    out = []
    for p in shapely.get_parts(g):
        keep = [r for r in p.interiors if shapely.Polygon(r).area * KM2_PER_DEG2 >= min_km2]
        out.append(shapely.Polygon(p.exterior, keep))
    return shapely.union_all(out) if out else shapely.Polygon()


def rings(areas, sc, keep_pts=(), simplify=None):
    """[(hi or None, polygon)]: step t's zone = the (simplified, nested) area at t minus the area at t - STEP, in sc;
    the last, hi None, is the rest of sc. Each zone edge is one area's outline, so touching zones share it exactly.
    Slivers then join a touching zone (merge_slivers)."""
    out, prev = [], shapely.Polygon()
    discs = shapely.union_all([shapely.buffer(shapely.Point(p), DOOR_KM / 111.32) for p in keep_pts]) \
        if keep_pts else shapely.Polygon()
    for t in pi.CONTOURS:
        tol = SIMPLIFY if simplify is None else simplify
        wide = shapely.buffer(areas[t], tol / 2, quad_segs=1)
        a = polys(shapely.make_valid(shapely.simplify(wide, tol, preserve_topology=True)))
        a = shapely.union(shapely.difference(a, discs), shapely.intersection(areas[t], discs))  # doors exact
        a = fill_small_holes(polys(a))
        a = shapely.union(a, prev)
        out.append([t, polys(shapely.intersection(shapely.difference(a, prev), sc))])
        prev = a
    out.append([None, polys(shapely.difference(sc, prev))])
    return merge_slivers(out, keep_pts=keep_pts)


def merge_slivers(zs, min_km2=MIN_PART_KM2, keep_pts=()):
    """Each part of a zone smaller than min_km2 joins the touching zone that shares the most edge with it (if none
    touches it, it stays). A part holding an emergency room door (keep_pts) is a place, never a sliver: it stays.
    Returns [(hi, polygon)] without empty zones."""
    zs = [list(z) for z in zs]
    pts = [shapely.Point(p) for p in keep_pts]
    for i in range(len(zs)):
        keep, moved = [], {}
        for p in shapely.get_parts(zs[i][1]):
            if p.area * KM2_PER_DEG2 >= min_km2 or any(shapely.intersects(p, q) for q in pts):
                keep.append(p)
                continue
            best, best_len = None, 0.0
            for j in range(len(zs)):
                if j != i and not zs[j][1].is_empty and shapely.intersects(p, zs[j][1]):
                    shared = shapely.length(shapely.intersection(p.boundary, zs[j][1]))
                    if shared > best_len:
                        best, best_len = j, shared
            if best is None:
                keep.append(p)
            else:
                moved.setdefault(best, []).append(p)
        zs[i][1] = shapely.union_all(keep) if keep else shapely.Polygon()
        for j, ps in moved.items():
            zs[j][1] = polys(shapely.union_all([zs[j][1]] + ps))
    return [(hi, g) for hi, g in zs if not g.is_empty]


def mid(hi):
    return None if hi is None else hi - pi.STEP / 2


def features(near, nxt):
    """GeoJSON features from rings(nearest_areas) and rings(next_areas), simplified together per kind."""
    out = []
    for k, m, zs in (("nearest", "m1", near), ("next", "m2", nxt)):
        gs = shapely.set_precision([g for _, g in zs], PRECISION)
        for (hi, _), g in zip(zs, gs):
            g = polys(g)
            if g.is_empty:
                continue
            p = {"kind": k, "id": f"{k}:{hi or 'over'}", m: mid(hi), "lo": (hi - pi.STEP) if hi else pi.TOP, "hi": hi}
            out.append({"type": "Feature", "properties": p, "geometry": mapping(g)})
    return out


def load(path=OUT):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def kind(fc, k):
    return {"type": "FeatureCollection", "features": [f for f in fc["features"] if f["properties"]["kind"] == k]}


class Sampler:
    """zone_at(lon, lat) -> properties of the drawn zone of one kind under the point (None outside the state)."""

    def __init__(self, fc, k="nearest"):
        self.props = [f["properties"] for f in fc["features"] if f["properties"]["kind"] == k]
        self.geoms = [shape(f["geometry"]) for f in fc["features"] if f["properties"]["kind"] == k]
        self.tree = shapely.STRtree(self.geoms)

    def zone_at(self, lon, lat):
        hits = [int(i) for i in self.tree.query(Point(lon, lat), predicate="intersects")]
        if not hits:
            return None
        # on a shared edge both zones touch the point: the drawn value is the smaller one
        return min((self.props[i] for i in hits), key=lambda p: (p["hi"] is None, p["hi"] or 0))


def door_minutes(path=DOOR_TIMES):
    """{tract geoid: [(minutes, ccn), ...] sorted} from the saved door-route table."""
    out = {}
    with open(path, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["duration_sec"]:
                out.setdefault(r["origin_id"], []).append((float(r["duration_sec"]) / 60, r["ccn"]))
    return {g: sorted(v) for g, v in out.items()}


def tract_centers(data_dir=PAGE_DATA):
    fc = json.loads((Path(data_dir) / "tracts.geojson").read_text(encoding="utf-8"))
    return {f["properties"]["geoid"]: (tuple(f["geometry"]["coordinates"]), f["properties"]) for f in fc["features"]}


def error_table(fc, data_dir=PAGE_DATA, path=DOOR_TIMES, k="nearest", rank=0):
    """[{geoid, route, route_er, drawn, lo, hi, err}] for every tract center with a door route: route is the door-route
    minutes to its nearest emergency room (rank 1 and k "next": its second), drawn the zone's middle minutes at that
    center, err drawn - route (None when the center is in no zone, or in the zone past TOP)."""
    s = Sampler(fc, k)
    m = "m1" if k == "nearest" else "m2"
    rows = []
    dm = door_minutes(path)
    for g, ((lon, lat), _) in sorted(tract_centers(data_dir).items()):
        if len(dm.get(g, [])) <= rank:
            continue
        route, er = dm[g][rank]
        z = s.zone_at(lon, lat)
        drawn = z[m] if z else None
        rows.append({"geoid": g, "route": round(route, 1), "route_er": f"hospital:{er}", "drawn": drawn,
                     "lo": z["lo"] if z else None, "hi": z["hi"] if z else None,
                     "err": None if drawn is None else round(drawn - route, 1)})
    return rows


FIT_MIN = 8  # a step needs this many tract centers to get its own factor


def fit_steps(fc, k="nearest", rank=0, keep=None):
    """{hi: minutes}: the calibration.
    Valhalla's car speeds run faster than the door routes' (OSRM) on long drives, so each contour step gets one factor:
    the median of door-route minutes / step middle over the tract centers drawn in that step (keep: only these geoids,
    for the holdout). A step with fewer than FIT_MIN centers takes the factor of the nearest step that has them.
    Minutes never go down from one step to the next."""
    rows = [r for r in error_table(uncalibrated(fc), k=k, rank=rank)
            if r["hi"] is not None and (keep is None or r["geoid"] in keep)]
    ratio = {}
    for hi in pi.CONTOURS:
        rs = [r["route"] / mid(hi) for r in rows if r["hi"] == hi]
        if len(rs) >= FIT_MIN:
            ratio[hi] = statistics.median(rs)
    out, last = {}, 0.0
    for hi in pi.CONTOURS:
        f = ratio[min(ratio, key=lambda h: (abs(h - hi), h))]
        last = max(last, round(mid(hi) * f, 1))
        out[hi] = last
    return out


def uncalibrated(fc):
    """fc with every zone's minutes back at its step's middle."""
    feats = []
    for f in fc["features"]:
        p = dict(f["properties"])
        p["m1" if p["kind"] == "nearest" else "m2"] = mid(p["hi"])
        feats.append({"type": "Feature", "properties": p, "geometry": f["geometry"]})
    return {"type": "FeatureCollection", "features": feats}


def calibrated(fc, fits):
    """fc with each zone's minutes set from fits {kind: {hi: minutes}}; the step middle kept as `mid`."""
    feats = []
    for f in fc["features"]:
        p = dict(f["properties"])
        m = "m1" if p["kind"] == "nearest" else "m2"
        p["mid"] = mid(p["hi"])
        p[m] = fits[p["kind"]].get(p["hi"]) if p["hi"] is not None else None
        p["m2" if m == "m1" else "m1"] = None  # every feature carries both fields (check_layers reads the first)
        feats.append({"type": "Feature", "properties": p, "geometry": f["geometry"]})
    return {"type": "FeatureCollection", "features": feats}


def holdout(fc):
    """Fit on every other tract (by geoid order), score the rest before and after: {kind: (before, after)}."""
    geoids = sorted(tract_centers())
    fit_on, test_on = set(geoids[0::2]), set(geoids[1::2])
    out = {}
    for k, rank in (("nearest", 0), ("next", 1)):
        fits = {"nearest": {}, "next": {}}
        fits[k] = fit_steps(fc, k, rank, keep=fit_on)
        before = [r for r in error_table(uncalibrated(fc), k=k, rank=rank) if r["geoid"] in test_on]
        after = [r for r in error_table(calibrated(fc, fits), k=k, rank=rank) if r["geoid"] in test_on]
        out[k] = (error_summary(before), error_summary(after))
    return out


def error_summary(rows):
    errs = [abs(r["err"]) for r in rows if r["err"] is not None]
    over = [r for r in rows if r["err"] is None or abs(r["err"]) > ERROR_OK]
    return {"n": len(rows), "median": round(statistics.median(errs), 2), "worst": max(errs),
            "within5": round(sum(e <= ERROR_OK for e in errs) / len(rows), 4), "over": over,
            "signed_median": round(statistics.median(r["err"] for r in rows if r["err"] is not None), 2)}


def main():
    door_pts = pi.doors()
    manifest = json.loads((pi.RAW_DIR / "manifest.json").read_text(encoding="utf-8"))
    try:
        saved = pi.saved_answers(manifest, pi.RAW_DIR, door_pts)
    except (OSError, ValueError) as e:
        print(f"STOP: {e}")
        return 1
    missing = pi.todo(door_pts, saved)
    if missing:
        print(f"STOP: {len(missing)} answers not saved yet (first {missing[0]}); run pull_isochrones.py")
        return 1
    cs = contours(saved)
    sc = state_outline()
    near = rings(nearest_areas(cs), sc, keep_pts=list(door_pts.values()))
    nxt = rings(next_areas(cs), sc)
    raw_fc = {"type": "FeatureCollection", "features": features(near, nxt)}
    fits = {"nearest": fit_steps(raw_fc, "nearest", 0), "next": fit_steps(raw_fc, "next", 1)}
    fc = calibrated(raw_fc, fits)
    body = json.dumps(fc, separators=(",", ":"))
    OUT.write_text(body, encoding="utf-8")
    report = {"bytes": len(body), "nearest": len(near), "next": len(nxt), "doors": len(cs), "fits": fits}
    for k, rank in (("nearest", 0), ("next", 1)):
        for name, f in (("before", raw_fc), ("after", fc)):
            s = error_summary(error_table(f, k=k, rank=rank))
            report[f"{k}_{name}"] = dict({x: v for x, v in s.items() if x != "over"}, over_n=len(s["over"]))
    report["holdout"] = {k: [dict({x: v for x, v in s.items() if x != "over"}, over_n=len(s["over"])) for s in pair]
                         for k, pair in holdout(raw_fc).items()}
    report["over_after"] = error_summary(error_table(fc))["over"]
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
