"""Spot check of the OpenTimes drive times against a second router.

    PY tools/federal_map/feeds/check_times.py

Picks 10 tracts with random.Random(20261128), asks the public OSRM server once each (1.1 seconds
apart), saves each answer under RAW/router_check/, prints the differences, and writes
time_display ("minutes" or "bands") into page/config/hospital_view.json.
"""
import json
import random
import statistics
import sys
import time
import urllib.request
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from sc_data import hospitals as loader  # noqa: E402
from sc_data import paths  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import access  # noqa: E402

RAW = paths.ACCESS_RAW
FM = Path(__file__).resolve().parents[1]
TRACTS = FM / "page" / "data" / "tracts.geojson"
VIEW = FM / "page" / "config" / "hospital_view.json"
UA = "sc-atlas-build/1.0"
URL = "https://routing.openstreetmap.de/routed-car/route/v1/driving/{a},{b};{c},{d}?overview=false"


def hospital_points():
    pts = {f"hospital:{r['ccn']}": (r["longitude"], r["latitude"]) for r in loader.load()
           if r.get("longitude") is not None}
    import er_campuses  # every emergency room campus at its licensed point, including those sharing a number
    pts.update({f"hospital:{k}": v for k, v in er_campuses.doors(er_campuses.load()[0]).items()})
    for b in access.read_border_matched(RAW / "border_er_geocoded.csv"):
        pts[f"hospital:{b['ccn']}"] = (b["lon"], b["lat"])
    return pts


def decide(diffs):
    """'minutes' only when the median absolute difference is 5 or less and none is over 10."""
    if len(diffs) != 10 or any(d is None for d in diffs):
        return "bands"
    a = [abs(d) for d in diffs]
    return "minutes" if statistics.median(a) <= 5 and max(a) <= 10 else "bands"


def route_minutes(body):
    try:
        return json.loads(body)["routes"][0]["duration"] / 60
    except (KeyError, IndexError, ValueError):
        return None


def update_view(value):
    cur = json.loads(VIEW.read_text(encoding="utf-8")) if VIEW.exists() else {}
    cur["time_display"] = value
    VIEW.write_text(json.dumps(cur, indent=2) + "\n", encoding="utf-8")


def main():
    feats = json.loads(TRACTS.read_text(encoding="utf-8"))["features"]
    usable = sorted((f for f in feats if f["properties"]["n1"]), key=lambda f: f["properties"]["geoid"])
    picks = random.Random(20261128).sample(usable, 10)
    pts = hospital_points()
    out_dir = RAW / "router_check"
    out_dir.mkdir(parents=True, exist_ok=True)
    diffs = []
    for f in picks:
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"]
        hx, hy = pts[p["n1"]]
        dest = out_dir / f"{p['geoid']}.json"
        body = None
        if dest.exists():
            body = dest.read_text(encoding="utf-8")
        else:
            try:
                req = urllib.request.Request(URL.format(a=lon, b=lat, c=hx, d=hy), headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=60) as r:
                    body = r.read().decode("utf-8")
                dest.write_text(body, encoding="utf-8")
            except Exception as e:  # any failure means the check cannot clear "minutes"
                print(f"request for {p['geoid']} failed: {e}")
            time.sleep(1.1)
        rm = route_minutes(body) if body else None
        diffs.append(None if rm is None else p["m1"] - rm)
    mode = decide(diffs)
    good = [abs(d) for d in diffs if d is not None]
    med = statistics.median(good) if good else float("nan")
    mx = max(good) if good else float("nan")
    update_view(mode)
    print("differences m1 - router minutes: " + ", ".join("n/a" if d is None else f"{d:+.1f}" for d in diffs))
    print(f"router check: 10 pairs, median abs diff {med:.1f} min, max {mx:.1f} min -> time_display {mode}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
