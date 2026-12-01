"""Drive minutes to the nearest and second-nearest emergency room over the main roads: one run outward from every
door at once.

    python -I tools/federal_map/feeds/roads.py          (needs scipy and shapely)

The model keeps highways and the main roads (about 55 mph and up) and leaves out the small local streets: most
drivers take the route with the fewest turns to an emergency room, along the major roads.

Model (drive_model.json, sources in raw/er-drive-speeds-2026-11-29/SOURCES.md):
  roads    the OpenStreetMap ways of keep_classes (pull_roads.py), one-way where tagged (motorways one-way by rule)
  speed    profile "osrm_car" (default): OSRM's car-profile class speeds, a tagged maxspeed times 0.8; profile
           "posted_limit": the tagged limit, else SC Code 56-5-1520's default; either times speeding_factor
  turns    road class only: small roads are not in the graph, so a route keeps to the arteries
  doors    each door joins its nearest road point by a straight connector at connector_mph (15.53 mph, the OSRM car
           profile's 25 km/h for the small roads the run drops; drive_model.json _connector_about)
  places   a place's minutes for a door = the least, over the access points within connector_max_km, of the
           point's minutes plus the straight connector at connector_mph; n1 the quickest door, n2 the quickest other
           door. The drawing (door_areas) uses the same access points and rule.
The run: one shortest-path search per door (81 searches) over the reversed graph (the drive TO the door), merged so
every road point keeps its smallest minutes (n1, m1) and the smallest from a different door (n2, m2). Merged
per-door searches give the same nearest door as one multi-source search and also give the second door exactly.
"""
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pull_isochrones as pi  # noqa: E402  (doors, page data path)
import pull_roads as pr  # noqa: E402

MODEL = pr.MODEL
KX = 111.32 * math.cos(math.radians(33.8))  # km per degree of longitude in South Carolina
KY = 111.32
LIMIT_MIN = 150.0
KMH_PER_MPH = 1.609344


def xy(lon, lat):
    return np.column_stack([np.asarray(lon) * KX, np.asarray(lat) * KY])


def mph(tag, cls, model=MODEL):
    """Speed for a way under the model's profile: its maxspeed tag times the profile's maxspeed_factor, or the
    profile's class default."""
    p = model["profiles"][model["profile"]]
    v = parse_mph(tag)
    return v * p["maxspeed_factor"] if v is not None else float(p["default_mph"][cls])


def parse_mph(tag):
    """'55 mph' -> 55, '45 mph;55 mph' -> 45, a bare number is km/h; None when absent or unreadable."""
    if tag:
        m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(mph)?", tag.split(";")[0])
        if m:
            v = float(m.group(1))
            v = v if m.group(2) else v / KMH_PER_MPH
            if 5 <= v <= 90:
                return v
    return None


def oneway(tags):
    o = tags.get("oneway", "")
    if o in ("yes", "true", "1"):
        return 1
    if o == "-1":
        return -1
    if o == "no":
        return 0
    return 1 if tags.get("highway") in ("motorway", "motorway_link") or tags.get("junction") == "roundabout" else 0


def load_roads(path=None, model=MODEL):
    """(node ids array, lon array, lat array, edges [u, v, minutes] arrays) for the kept classes."""
    els, seen = [], set()
    for p in ([path] if path else pr.road_files()):  # tiles overlap on their edges: each way once
        for e in json.loads(Path(p).read_text(encoding="utf-8"))["elements"]:
            if (e["type"], e["id"]) not in seen:
                seen.add((e["type"], e["id"]))
                els.append(e)
    data = {"elements": els}
    nodes = {e["id"]: (e["lon"], e["lat"]) for e in data["elements"] if e["type"] == "node"}
    ids = np.array(sorted(nodes))
    idx = {n: i for i, n in enumerate(ids)}
    lon = np.array([nodes[n][0] for n in ids])
    lat = np.array([nodes[n][1] for n in ids])
    keep = set(model["keep_classes"])
    us, vs, ms = [], [], []
    f = model["speeding_factor"]
    for e in data["elements"]:
        if e["type"] != "way":
            continue
        t = e.get("tags", {})
        cls = t.get("highway")
        if cls not in keep:
            continue
        sp = mph(t.get("maxspeed"), cls, model) * f
        ow = oneway(t)
        ns = [idx[n] for n in e["nodes"] if n in idx]
        a, b = np.array(ns[:-1]), np.array(ns[1:])
        if not len(a):
            continue
        km = np.hypot((lon[b] - lon[a]) * KX, (lat[b] - lat[a]) * KY)
        mins = km / (sp * KMH_PER_MPH) * 60
        if ow >= 0:
            us.append(a), vs.append(b), ms.append(mins)
        if ow <= 0:
            us.append(b), vs.append(a), ms.append(mins)
    return ids, lon, lat, np.concatenate(us), np.concatenate(vs), np.concatenate(ms)


def quickest_edges(us, vs, ms):
    """One edge per ordered node pair, the quickest: scipy's csr_matrix SUMS duplicate entries, so two ways sharing a
    node pair would otherwise add their times (Sol audit 2026-11-29 finding 5)."""
    order = np.lexsort((ms, vs, us))
    us, vs, ms = us[order], vs[order], ms[order]
    first = np.ones(len(us), bool)
    first[1:] = (us[1:] != us[:-1]) | (vs[1:] != vs[:-1])
    return us[first], vs[first], ms[first]


class Run:
    """The multi-door run. best[0]/[1]: minutes to the nearest / second door at every road point; who[0]/[1]: door
    index."""

    def __init__(self, lon, lat, us, vs, ms, doors, model=MODEL):
        from scipy.sparse import csr_matrix  # scipy only for the run, so the speed rules test without it
        from scipy.sparse.csgraph import connected_components, dijkstra
        from scipy.spatial import cKDTree
        n = len(lon)
        self.model = model
        us, vs, ms = quickest_edges(us, vs, ms)
        g = csr_matrix((ms + 1e-6, (us, vs)), shape=(n, n))
        _, lab = connected_components(g, directed=False)
        big = np.bincount(lab).argmax()
        self.ok = lab == big  # the main road network; stray pieces are never snapped to
        self.lon, self.lat = lon, lat
        self.tree = cKDTree(xy(lon[self.ok], lat[self.ok]))
        self.okidx = np.flatnonzero(self.ok)
        self.ids = sorted(doors)
        v = model["connector_mph"] * KMH_PER_MPH / 60  # km a minute
        self.best = np.full((2, n), np.inf)
        self.who = np.full((2, n), -1)
        gt = g.T.tocsr()  # reversed: from the door outward = the drive to the door
        self.snap = {}
        for k, hid in enumerate(self.ids):
            d, j = self.tree.query(xy([doors[hid][0]], [doors[hid][1]])[0])
            src = self.okidx[j]
            self.snap[hid] = (int(src), float(d))
            t = dijkstra(gt, directed=True, indices=src, limit=LIMIT_MIN) + d / v
            better = t < self.best[0]
            second = ~better & (t < self.best[1]) & (self.who[0] != k)
            self.best[1] = np.where(better, self.best[0], np.where(second, t, self.best[1]))
            self.who[1] = np.where(better, self.who[0], np.where(second, k, self.who[1]))
            self.best[0] = np.where(better, t, self.best[0])
            self.who[0] = np.where(better, k, self.who[0])

        self._access(cKDTree)

    def _access(self, cKDTree):
        """The access points both the minutes (at) and the drawing (areas) use, so the two agree by design (Sol audit
        2026-11-29 findings 3 and 4): every main-network road point with its nearest and its second door, thinned to
        the quickest per CELL_KM cell and door, kept up to the search limit (LIMIT_MIN), so a place farther than the
        drawn hour still gets its minutes (rerun audit 2026-11-29 finding 3). Thinning moves a door's access point by
        at most the cell diagonal (0.42 km): a place's minutes can shift by up to about 1.0 minute at the connector's
        15.53 mph, and a
        place within that distance of the connector reach can gain or lose a door (rerun audit finding 1; the
        minutes and the drawing still agree, since both read these points)."""
        v = self.model["connector_mph"] * KMH_PER_MPH / 60
        horizon = LIMIT_MIN
        idx, tt, kk = [], [], []
        for r in (0, 1):
            sel = np.flatnonzero(self.ok & (self.who[r] >= 0) & (self.best[r] < horizon))
            idx.append(sel), tt.append(self.best[r][sel]), kk.append(self.who[r][sel])
        idx, tt, kk = np.concatenate(idx), np.concatenate(tt), np.concatenate(kk)
        cell = np.floor(xy(self.lon[idx], self.lat[idx]) / CELL_KM).astype(np.int64)
        key = (cell[:, 0] * 10_000_000 + cell[:, 1]) * 1000 + kk
        order = np.lexsort((tt, key))
        first = np.ones(len(order), bool)
        first[1:] = key[order][1:] != key[order][:-1]
        keep = order[first]
        self.p_lon, self.p_lat = self.lon[idx[keep]], self.lat[idx[keep]]
        self.p_t, self.p_k = tt[keep], kk[keep]
        self.ptree = cKDTree(xy(self.p_lon, self.p_lat))

    def at(self, lon, lat):
        """[(n1, m1, n2, m2)] at each place: over every access point within connector_max_km, each door's least
        (point minutes + straight connector); n1 the quickest door, n2 the quickest other door."""
        v = self.model["connector_mph"] * KMH_PER_MPH / 60
        q = xy(lon, lat)
        out = []
        p_xy = xy(self.p_lon, self.p_lat)
        cap = self.model["connector_max_km"]
        balls = (self.ptree.query_ball_point(q, r=cap) if getattr(self, "ptree", None) is not None
                 else [np.flatnonzero(np.hypot(*(p_xy - row).T) <= cap) for row in q])  # no scipy: plain distances
        for row, hits in zip(q, balls):
            hits = np.asarray(hits, dtype=np.int64)
            ms = self.p_t[hits] + np.hypot(*(p_xy[hits] - row).T) / v if len(hits) else np.array([])
            best = {}
            for m, k in zip(ms.tolist(), self.p_k[hits].tolist()):
                if m < best.get(k, np.inf):
                    best[k] = m
            r = sorted((m, k) for k, m in best.items())
            f = r[0] if r else None
            s = r[1] if len(r) > 1 else None
            out.append((self.ids[f[1]] if f else None, round(f[0], 1) if f else None,
                        self.ids[s[1]] if s else None, round(s[0], 1) if s else None))
        return out


def build(model=MODEL, path=None):
    ids, lon, lat, us, vs, ms = load_roads(path, model)
    return Run(lon, lat, us, vs, ms, pi.doors(), model)


def truth(run, rank=0):
    """[(geoid, route minutes, run minutes)] at every tract center against the saved door routes (door_times.csv)."""
    import zones
    cent = zones.tract_centers()
    dm = zones.door_minutes()
    gs = [g for g in sorted(cent) if len(dm.get(g, [])) > rank]
    vals = run.at([cent[g][0][0] for g in gs], [cent[g][0][1] for g in gs])
    return [(g, round(dm[g][rank][0], 1), v[1 + 2 * rank]) for g, v in zip(gs, vals)]


def summary(rows):
    import statistics
    errs = [abs(m - r) for _, r, m in rows if m is not None]
    over = [g for g, r, m in rows if m is None or abs(m - r) > 5]
    signed = [m - r for _, r, m in rows if m is not None]
    return {"n": len(rows), "median": round(statistics.median(errs), 2), "worst": round(max(errs), 1),
            "within5": round(sum(e <= 5 for e in errs) / len(rows), 4), "over_n": len(over),
            "signed_median": round(statistics.median(signed), 2), "none": sum(m is None for _, _, m in rows)}


CELL_KM = 0.3  # road points closer than this are thinned to the quickest one before the areas are drawn
DRAW_SIMPLIFY = 0.004  # degrees, about 400 m: outline widening (half) and simplifying (zones.rings)


def door_areas(run):
    """{door index: {t: polygon}}: the places within t minutes of that door by the same rule as Run.at, from the same
    access points: each point of that door reached in under t minutes gets a disc of radius (t - its minutes) at
    connector speed, capped at connector_max_km. zones.nearest_areas / zones.next_areas then give the places within t
    of one door / of two different doors (Sol audit 2026-11-29 findings 3 and 4)."""
    import shapely
    v = run.model["connector_mph"] * KMH_PER_MPH / 60
    cap = run.model["connector_max_km"]
    out = {}
    for k in np.unique(run.p_k):
        m = run.p_k == k
        tk, lon, lat = run.p_t[m], run.p_lon[m], run.p_lat[m]
        steps, prev = {}, shapely.Polygon()
        for t in pi.CONTOURS:
            new = (tk < t) & (tk > t - pi.STEP - cap / v)
            if new.any():
                r_km = np.minimum(cap, (t - tk[new]) * v)
                # discs drawn with longitude stretched by KX / KY so each is round on the ground, then stretched back
                discs = shapely.buffer(shapely.points(lon[new] * KX / KY, lat[new]), r_km / KY, quad_segs=3)
                u = shapely.transform(shapely.union_all(discs),
                                      lambda c: np.column_stack([c[:, 0] * KY / KX, c[:, 1]]))
                prev = shapely.union(prev, u)
            steps[t] = prev
        out[int(k)] = steps
    return out


def sample_table(path=None):
    """{class: {ways, tagged, median_mph, share_35_45, share_50_up, under_35}} from the saved maxspeed sample, which
    checks the assumption that most roads below a major artery are posted between 35 and 45 mph."""
    import statistics
    path = path or pr.RAW_DIR / "osm_maxspeed_sample_sc.json"
    els = json.loads(Path(path).read_text(encoding="utf-8"))["elements"]
    out, cls = {}, None
    for e in els:
        if e["type"] == "count":
            cls = pr.SAMPLE_CLASSES[len(out)]
            out[cls] = {"ways": int(e["tags"]["ways"]), "speeds": []}
        elif e["type"] == "w" and cls:
            v = parse_mph(e["tags"].get("maxspeed"))
            if v is not None:
                out[cls]["speeds"].append(v)
    table = {}
    for c, r in out.items():
        s = r["speeds"]
        table[c] = {"ways": r["ways"], "tagged": len(s),
                    "median_mph": statistics.median(s) if s else None,
                    "under_35": round(sum(v < 35 for v in s) / len(s), 3) if s else None,
                    "share_35_45": round(sum(35 <= v <= 45 for v in s) / len(s), 3) if s else None,
                    "share_50_up": round(sum(v >= 50 for v in s) / len(s), 3) if s else None}
    return table


def drop_next(path=None):
    """Rewrite the drawn zones file without its "next" features, the other features unchanged.
    Used in place of a --draw rebuild while a rebuild redraws the nearest zones differently (closure-scenarios step 5)."""
    import zones
    path = path or zones.OUT
    fc = json.loads(path.read_text(encoding="utf-8"))
    kept = [f for f in fc["features"] if f["properties"]["kind"] != "next"]
    body = json.dumps(dict(fc, features=kept), separators=(",", ":"))
    path.write_text(body, encoding="utf-8")
    return {"features": len(kept), "dropped": len(fc["features"]) - len(kept), "bytes": len(body)}


def main(argv):
    if "--sample" in argv:
        print(json.dumps(sample_table(), indent=1))
        return 0
    if "--drop-next" in argv:
        print(json.dumps(drop_next(), indent=1))
        return 0
    run = build()
    rep = {"nodes": len(run.lon), "main_network_nodes": int(run.ok.sum()),
           "nearest": summary(truth(run, 0)), "next": summary(truth(run, 1)),
           "door_snap_m_max": round(max(d for _, d in run.snap.values()) * 1000)}
    if "--draw" in argv:
        import zones
        sc = zones.state_outline()
        door_pts = list(pi.doors().values())
        cs = door_areas(run)
        near = zones.rings(zones.nearest_areas(cs), sc, keep_pts=door_pts, simplify=DRAW_SIMPLIFY)
        # no "next" zones: nothing on the page draws them since the next-closest switch was removed
        raw_fc = {"type": "FeatureCollection", "features": zones.features(near, [])}
        steps = {h: zones.mid(h) for h in pi.CONTOURS}
        fc = zones.calibrated(raw_fc, {"nearest": steps})  # step middles, no fitted factor
        body = json.dumps(fc, separators=(",", ":"))
        zones.OUT.write_text(body, encoding="utf-8")
        rep["drawn_bytes"] = len(body)
        s = zones.error_summary(zones.error_table(fc, k="nearest", rank=0))
        rep["drawn_nearest"] = dict({x: y for x, y in s.items() if x != "over"}, over_n=len(s["over"]))
    print(json.dumps(rep, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
