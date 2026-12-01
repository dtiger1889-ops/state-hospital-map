"""OpenStreetMap roads for the drive-time run (feeds/roads.py), from the FOSSGIS Overpass API (overpass-api.de; terms
saved in raw/routing-policy-2026-11-29/: one connection, a user agent naming the application).

    PY tools/federal_map/feeds/pull_roads.py

Two queries, each asked once; a saved answer is never asked again:
  roads    every way of the kept classes (drive_model.json keep_classes) in BBOX (the state plus a margin for the
           emergency rooms across the state line), with its nodes, in 9 tiles: bulk, saved to BULK (outside the repo)
  sample   for every road class in the state: how many ways, and the class and maxspeed of every way that has a
           maxspeed tag (a sample to confirm the model's assumed speeds), saved in the repo raw folder
The manifest (query, address, bytes, sha256, date) is saved in RAW_DIR/manifest.json.
"""
import hashlib
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
from sc_data import paths, state  # noqa: E402

HERE = Path(__file__).resolve().parent
MODEL = json.loads((HERE / "drive_model.json").read_text(encoding="utf-8"))
RAW_DIR = paths.RAW_ROOT / "osm-roads-2026-11-29"
BULK = paths.BULK / "osm_roads_2026-11-29"
URL = "https://overpass-api.de/api/interpreter"
UA = "sc-atlas-build/1.0"
BBOX = state.ROAD_BBOX  # south, west, north, east (config/state.json: the state plus a margin)
SAMPLE_CLASSES = ["motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
                  "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"]


def tiles(n_lat=3, n_lon=3):
    """BBOX cut into n_lat x n_lon tiles (one statewide answer was refused with a 502)."""
    s, w, n, e = BBOX
    out = []
    for i in range(n_lat):
        for j in range(n_lon):
            out.append((round(s + (n - s) * i / n_lat, 4), round(w + (e - w) * j / n_lon, 4),
                        round(s + (n - s) * (i + 1) / n_lat, 4), round(w + (e - w) * (j + 1) / n_lon, 4)))
    return out


def roads_query(bbox=BBOX):
    cls = "|".join(sorted({c.replace("_link", "") for c in MODEL["keep_classes"]}))
    return (f'[out:json][timeout:900];'
            f'way["highway"~"^({cls})(_link)?$"]{tuple(bbox)};out body;>;out skel qt;')


def road_files():
    return [BULK / f"osm_major_roads_tile{k}.json" for k in range(len(tiles()))]


def sample_query():
    parts = [f'[out:json][timeout:900];area["ISO3166-2"="{state.OVERPASS_AREA}"]->.st;']
    for c in SAMPLE_CLASSES:
        parts.append(f'way["highway"="{c}"](area.st);out count;'
                     f'way["highway"="{c}"]["maxspeed"](area.st);'
                     'convert w ::id=id(),highway=t["highway"],maxspeed=t["maxspeed"];out;')
    return "".join(parts)


def ask(query):
    body = urllib.parse.urlencode({"data": query}).encode()
    req = urllib.request.Request(URL, data=body, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=1800) as r:
        return r.read()


def main():
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    BULK.mkdir(parents=True, exist_ok=True)
    mpath = RAW_DIR / "manifest.json"
    manifest = json.loads(mpath.read_text(encoding="utf-8")) if mpath.exists() else {}
    jobs = [("sample", sample_query(), RAW_DIR / "osm_maxspeed_sample_sc.json")]
    jobs += [(f"roads_tile{k}", roads_query(b), f) for k, (b, f) in enumerate(zip(tiles(), road_files()))]
    for name, q, out in jobs:
        if name in manifest and out.exists():
            if hashlib.sha256(out.read_bytes()).hexdigest() != manifest[name]["sha256"]:
                print(f"STOP: {out.name} does not match its saved sha256")
                return 1
            continue
        if manifest:
            time.sleep(5)
        t0 = time.time()
        try:
            body = ask(q)
        except OSError as e:  # a busy server: wait a minute, ask once more
            print(f"  {name}: {e}; waiting 60 s, asking once more", flush=True)
            time.sleep(60)
            body = ask(q)
        out.write_bytes(body)
        manifest[name] = {"url": URL, "query": q, "file": str(out).replace("\\", "/"), "bytes": len(body),
                          "sha256": hashlib.sha256(body).hexdigest(), "pulled": date.today().isoformat(),
                          "seconds": round(time.time() - t0)}
        mpath.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"{name}: {len(body):,} bytes in {manifest[name]['seconds']} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
