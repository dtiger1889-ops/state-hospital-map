"""Road-traced drive-time zones around every emergency room door, from the FOSSGIS Valhalla server.

    PY tools/federal_map/feeds/pull_isochrones.py            ask only what no saved answer covers
    PY tools/federal_map/feeds/pull_isochrones.py --count    print how many requests that would be, ask nothing

For each emergency room door the page draws (page/data/hospitals.geojson with er true, and
page/data/border_hospitals.geojson), this asks https://valhalla1.openstreetmap.de/isochrone for the area from which a
car reaches the door within each of CONTOURS minutes ("reverse": the drive TO the door, as the door-time table measures
it). The server takes at most 4 contours a request (its error 152 reply is saved as probe_limit_5_contours.json), so each
door is asked in CHUNKS. Terms (raw/routing-policy-2026-11-29/SOURCES.md, which covers
valhalla1.openstreetmap.de): at most one request a second, one connection, a user agent naming the application.

Every answer is saved first, gzipped, as RAW_DIR/<door>_<chunk>.json.gz with its URL, door, contours and the sha256 of
the reply as received in RAW_DIR/manifest.json, and is never asked again. A saved answer is used only after its hash,
door and URL check out (saved_answers).
"""
import gzip
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
from sc_data import paths  # noqa: E402

PAGE_DATA = Path(__file__).resolve().parents[1] / "page" / "data"
RAW_DIR = paths.RAW_ROOT / "valhalla-isochrones-2026-11-29" / "isochrones"
URL = "https://valhalla1.openstreetmap.de/isochrone"
UA = "sc-atlas-build/1.0"
STEP = 3      # minutes between zones: 20 shades from 3 to 60
TOP = 60      # the old shading's top class was "over 60 minutes"
MAX_CONTOURS = 4  # the server's limit (probe_limit_5_contours.json: "Exceeded max contours: 4")
CONTOURS = list(range(STEP, TOP + 1, STEP))
CHUNKS = [CONTOURS[i:i + MAX_CONTOURS] for i in range(0, len(CONTOURS), MAX_CONTOURS)]
OPTIONS = {"costing": "auto", "polygons": True, "reverse": True, "denoise": 0.2, "generalize": 100}


def doors(data_dir=PAGE_DATA):
    """{hospital id: (lon, lat)} for every emergency room the page draws."""
    out = {}
    for n in ("hospitals.geojson", "border_hospitals.geojson"):
        for f in json.loads((Path(data_dir) / n).read_text(encoding="utf-8"))["features"]:
            if f["properties"].get("er", True):
                out[f["properties"]["id"]] = tuple(f["geometry"]["coordinates"])
    return out


def stem(hid):
    s = hid.split(":", 1)[1]
    if not s.replace("-", "").replace("_", "").isalnum():
        raise ValueError(f"unsafe file name for {hid}")
    return s


def request_url(door, contours):
    lon, lat = door
    body = dict(OPTIONS, locations=[{"lat": round(lat, 6), "lon": round(lon, 6)}],
                contours=[{"time": t} for t in contours])
    return URL + "?json=" + urllib.parse.quote(json.dumps(body, sort_keys=True, separators=(",", ":")))


def saved_answers(manifest, raw_dir, door_pts):
    """{(hospital id, chunk): reply bytes} for every saved answer, each checked against its manifest entry (sha256 of
    the reply, the door it was asked for still the hospital's door, the URL rebuilt from door and contours). Raises
    ValueError on any mismatch or on a saved file the manifest does not describe."""
    raw_dir = Path(raw_dir)
    names = {p.name for p in raw_dir.glob("*.json.gz")}
    for extra in sorted(names - set(manifest)):
        raise ValueError(f"{extra} has no manifest entry")
    out = {}
    for name in sorted(manifest):
        e = manifest[name]
        body = gzip.decompress((raw_dir / name).read_bytes())
        if hashlib.sha256(body).hexdigest() != e["sha256"]:
            raise ValueError(f"{name} does not match its saved sha256")
        hid = e["id"]
        if hid not in door_pts or [round(x, 6) for x in door_pts[hid]] != [round(x, 6) for x in e["door"]]:
            raise ValueError(f"{name} was asked for a door at {e['door']}, the hospital's door is now {door_pts.get(hid)}")
        if request_url(e["door"], e["contours"]) != e["url"]:
            raise ValueError(f"{name}: its door and contours no longer rebuild its request")
        out[(hid, e["chunk"])] = body
    return out


def todo(door_pts, saved):
    return [(hid, i) for hid in sorted(door_pts) for i in range(len(CHUNKS)) if (hid, i) not in saved]


def main(argv):
    door_pts = doors()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    mpath = RAW_DIR / "manifest.json"
    manifest = json.loads(mpath.read_text(encoding="utf-8")) if mpath.exists() else {}
    try:
        saved = saved_answers(manifest, RAW_DIR, door_pts)
    except (OSError, ValueError) as e:
        print(f"STOP: {e}")
        return 1
    jobs = todo(door_pts, saved)
    if "--count" in argv:
        print(f"{len(door_pts)} doors x {len(CHUNKS)} requests; {len(saved)} saved; {len(jobs)} to ask")
        return 0
    asked = 0
    for hid, i in jobs:
        name = f"{stem(hid)}_{i}.json.gz"
        if (RAW_DIR / name).exists():
            print(f"STOP: {name} exists with no manifest entry")
            return 1
        url = request_url(door_pts[hid], CHUNKS[i])
        if asked:
            time.sleep(1.1)
        body = None
        for attempt in range(2):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=180) as r:
                    body = r.read()
                break
            except urllib.error.HTTPError as e:
                if e.code >= 500 and attempt == 0:  # a busy gateway (502 seen once): wait a minute, ask once more
                    print(f"  {name}: the server answered {e.code}; waiting 60 s, asking once more", flush=True)
                    time.sleep(60)
                    continue
                print(f"STOP: {name}: the server answered {e.code}: {e.read()[:200]!r}")
                return 1
            except urllib.error.URLError as e:
                print(f"  {name}: {e}; retrying once")
                time.sleep(10)
        asked += 1
        if body is None:
            print(f"STOP: no answer for {name}; saved answers are kept, rerun to resume")
            return 1
        data = json.loads(body)
        if sorted(f["properties"]["contour"] for f in data.get("features", [])) != sorted(float(t) for t in CHUNKS[i]):
            print(f"STOP: {name}: the reply does not hold the contours asked for: {body[:200]!r}")
            return 1
        (RAW_DIR / name).write_bytes(gzip.compress(body, mtime=0))
        manifest[name] = {"id": hid, "chunk": i, "contours": CHUNKS[i], "door": list(door_pts[hid]), "url": url,
                          "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(),
                          "pulled": date.today().isoformat()}
        mpath.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        if asked % 20 == 0:
            print(f"  {asked} of {len(jobs)} asked", flush=True)
    print(f"{len(manifest)} isochrone answers saved ({asked} asked now)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
