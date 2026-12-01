"""Neighborhood shapes for the drive-time shading and the what-if view.

    PY tools/federal_map/feeds/areas.py

Pulls the 2020 census tract shapes for the state (config/state.json) from Census TIGERweb, one county per request (a statewide
request is refused), into the bulk data folder (about 50 MB, outside the repo; sc_data/paths.py BULK) with a manifest in the repo. A county
file already saved is read, never downloaded again. Then, with no network:
  page/data/tract_areas.geojson    one simplified polygon per tract: geoid, n1, m1, n2, m2 from tracts.geojson
`routes` (one line per next-nearest emergency room a closed hospital's neighborhoods would turn to) is kept for the
tests; its file, closure_routes.geojson, is no longer written (the page draws a what-if's routes itself).
Must run after access.py and hospitals.py.
"""
import hashlib
import json
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

import shapely
from shapely.geometry import mapping, shape

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
from sc_data import paths, state  # noqa: E402

FM =Path(__file__).resolve().parents[1]
PAGE_DATA = FM / "page" / "data"
BULK = paths.BULK / "tigerweb_tracts"
MANIFEST = paths.ACCESS_RAW / "tigerweb_tracts_manifest.json"
BASE = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Tracts_Blocks/MapServer/0/query"
TOLERANCE = 0.0015  # degrees, about 150 m; shared edges stay shared (coverage simplify)
PRECISION = 0.0001  # degrees, about 10 m: keeps the phone download near 1 MB
MIN_SHARE = 0.05    # a next-nearest emergency room gets its own line when at least 5% of the people go to it


class StopError(ValueError):
    pass


def query_url(county3):
    q = {"where": f"STATE='{state.FIPS}' AND COUNTY='{county3}'", "outFields": "GEOID,STATE,COUNTY,TRACT",
         "outSR": "4326", "f": "geojson", "returnGeometry": "true"}
    return BASE + "?" + urllib.parse.urlencode(q)


def fetch(url):
    with urllib.request.urlopen(url, timeout=300) as r:
        return r.read()


def load_county(county3, manifest, fetcher=None, bulk=None):
    """Body of one county's raw answer. A saved file is evidence: read it, never download over it."""
    bulk = bulk or BULK
    name = f"tigerweb_tracts_{state.FIPS}{county3}.geojson"
    raw = bulk / name
    url = query_url(county3)
    if raw.exists():
        return raw.read_bytes()
    body = (fetcher or fetch)(url)
    data = json.loads(body)
    if "features" not in data:
        raise StopError(f"TIGERweb gave no features for county {state.FIPS}{county3}: {body[:120]!r}")
    bulk.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(body)
    manifest[name] = {"url": url, "rows": len(data["features"]), "bytes": len(body),
                      "sha256": hashlib.sha256(body).hexdigest(), "pulled": date.today().isoformat(),
                      "stored": str(raw).replace("\\", "/")}
    return body


def join(shapes, tracts):
    """shapes: {geoid: geometry dict}; tracts: list of tract properties. Every tract needs exactly one shape."""
    want = {t["geoid"] for t in tracts}
    missing = sorted(want - set(shapes))
    extra = sorted(set(shapes) - want)
    if missing:
        raise StopError(f"tract with no shape: {missing[0]} ({len(missing)} in all)")
    if extra:
        raise StopError(f"shape for a tract not in the tract table: {extra[0]} ({len(extra)} in all)")
    out = []
    for t in sorted(tracts, key=lambda t: t["geoid"]):
        out.append(({"geoid": t["geoid"], "n1": t["n1"], "m1": t["m1"], "n2": t["n2"], "m2": t["m2"]},
                    shape(shapes[t["geoid"]])))
    return out


def simplify(geoms):
    simp = shapely.coverage_simplify(geoms, TOLERANCE)
    return shapely.set_precision(simp, PRECISION)


def routes(tract_points, hospitals):
    """Closure route lines. tract_points: list of tract properties with lon, lat; hospitals: {id: {name, city, lon, lat}}
    for every emergency room in the state and across its border. Returns GeoJSON features."""
    by_h = {}
    for t in tract_points:
        if t["n1"] and t["n2"] and t["n1"].startswith("hospital:" + state.CCN_PREFIX):
            by_h.setdefault(t["n1"], []).append(t)
    feats = []
    for hid in sorted(by_h):
        if hid not in hospitals:
            continue
        ts = by_h[hid]
        total = sum(t["pop"] for t in ts)
        groups = {}
        for t in ts:
            groups.setdefault(t["n2"], []).append(t)
        rows = []
        for to, g in groups.items():
            people = sum(t["pop"] for t in g)
            if people <= 0 or to not in hospitals:
                continue
            if people / total < MIN_SHARE:
                continue
            lon = sum(t["lon"] * t["pop"] for t in g) / people
            lat = sum(t["lat"] * t["pop"] for t in g) / people
            added = round(sum((t["m2"] - t["m1"]) * t["pop"] for t in g) / people, 1)
            rows.append((people, to, lon, lat, added))
        rows.sort(key=lambda r: (-r[0], r[1]))
        for rank, (people, to, lon, lat, added) in enumerate(rows):
            h = hospitals[to]
            props = {"from_id": hid, "to_id": to, "to_name": h["name"], "to_city": h["city"],
                     "people": people, "added_min": added, "rank": rank, "label": h["name"]}
            feats.append({"type": "Feature", "properties": props,
                          "geometry": {"type": "LineString",
                                       "coordinates": [[round(lon, 5), round(lat, 5)], [h["lon"], h["lat"]]]}})
            feats.append({"type": "Feature", "properties": dict(props),
                          "geometry": {"type": "Point", "coordinates": [h["lon"], h["lat"]]}})
    return feats


def read_fc(name):
    return json.loads((PAGE_DATA / name).read_text(encoding="utf-8"))["features"]


def main():
    tracts_fc = read_fc("tracts.geojson")
    tracts = [f["properties"] for f in tracts_fc]
    counties = sorted({t["county_fips"][2:] for t in tracts})
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    shapes = {}
    try:
        for c in counties:
            data = json.loads(load_county(c, manifest))
            for f in data["features"]:
                shapes[f["properties"]["GEOID"]] = f["geometry"]
        joined = join(shapes, tracts)
    except StopError as e:
        print(f"STOP: {e}")
        return 1
    finally:
        MANIFEST.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    geoms = simplify([g for _, g in joined])
    out = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": p, "geometry": mapping(g)} for (p, _), g in zip(joined, geoms)]}
    body = json.dumps(out, separators=(",", ":"))
    (PAGE_DATA / "tract_areas.geojson").write_text(body, encoding="utf-8")
    # closure_routes.geojson is no longer written: the page draws a what-if's routes itself (page/whatif.js);
    # routes() stays, the tests compare against it
    print(f"tract shapes {len(joined):,} from {len(counties)} counties ({len(manifest)} raw files); "
          f"tract_areas.geojson {len(body):,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
