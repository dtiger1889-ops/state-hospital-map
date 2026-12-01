"""Build the state's county and congressional district GeoJSON from Census TIGERweb.

Saves each raw response to the map raw folder (sc_data/paths.py MAP_RAW), writes SOURCES.md
there, then writes page/data/counties.geojson and page/data/districts.geojson.
Run: python -I tools/federal_map/feeds/boundaries.py
"""
import hashlib
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import shapely
from shapely.geometry import mapping, shape

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
from sc_data import paths, state  # noqa: E402

ROOT = paths.ROOT
RAW = paths.MAP_RAW
OUT = ROOT / "tools" / "federal_map" / "page" / "data"
BASE = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb"
SOURCES = [
    # (raw file, service/layer path, where clause, label)
    (f"tigerweb_counties_layer1_{state.LOWER}.geojson", "State_County/MapServer/1", f"STATE='{state.FIPS}'", "Counties"),
    (f"tigerweb_cd119_layer4_{state.LOWER}.geojson", "Legislative/MapServer/4", f"STATE='{state.FIPS}'",
     "119th Congressional Districts"),
]
TOLERANCE = 0.002  # degrees, about 200 m


def fetch(path, where):
    q = {"where": where, "outFields": "*", "outSR": "4326", "f": "geojson", "returnGeometry": "true"}
    url = f"{BASE}/{path}/query?" + urllib.parse.urlencode(q)
    with urllib.request.urlopen(url, timeout=120) as r:
        return url, r.read()


def load_raw(fname, path, where, fetcher=None):
    """Return (url, body, fetched). A raw file already saved is evidence: read it, never re-download over it."""
    raw = RAW / fname
    url = f"{BASE}/{path}/query?" + urllib.parse.urlencode(
        {"where": where, "outFields": "*", "outSR": "4326", "f": "geojson", "returnGeometry": "true"})
    if raw.exists():
        return url, raw.read_bytes(), False
    url, body = (fetcher or fetch)(path, where)
    raw.write_bytes(body)
    return url, body, True


def simplify(features):
    geoms = [shape(f["geometry"]) for f in features]
    simp = shapely.coverage_simplify(geoms, TOLERANCE)
    simp = shapely.set_precision(simp, 0.00001)
    return simp


def write(name, feats, geoms):
    out = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": p, "geometry": mapping(g)} for p, g in zip(feats, geoms)]}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    rows = []
    parsed = {}
    any_fetched = False
    for fname, path, where, label in SOURCES:
        url, body, fetched = load_raw(fname, path, where)
        any_fetched = any_fetched or fetched
        data = json.loads(body)
        parsed[label] = data["features"]
        rows.append(f"| {fname} | {url} | {len(data['features'])} | {len(body)} | {hashlib.sha256(body).hexdigest()} |")
    if any_fetched:
        (RAW / "SOURCES.md").write_text(
        f"# Sources: {state.POSTAL} federal map boundaries\n\nCensus TIGERweb REST, query with f=geojson, state {state.FIPS}. "
        "Raw responses, read-only evidence.\n\n| file | URL (query) | rows | bytes | sha256 |\n|---|---|---|---|---|\n"
        + "\n".join(rows) + "\n", encoding="utf-8")

    cf = parsed["Counties"]
    cf.sort(key=lambda f: f["properties"]["GEOID"])
    cg = simplify(cf)
    write("counties.geojson",
          [{"county_fips": f["properties"]["GEOID"], "county": f["properties"]["BASENAME"]} for f in cf], cg)

    df = parsed["119th Congressional Districts"]
    df.sort(key=lambda f: int(f["properties"]["CD119"]))
    dg = simplify(df)
    write("districts.geojson", [{"cd": int(f["properties"]["CD119"])} for f in df], dg)


if __name__ == "__main__":
    main()
