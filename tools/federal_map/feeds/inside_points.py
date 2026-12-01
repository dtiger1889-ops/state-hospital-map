"""One point inside each neighborhood's outline, for where the what-if's dashed lines start.

    python -I tools/federal_map/feeds/inside_points.py

Reads page/data/tract_areas.geojson (the outlines the what-if draws) and writes page/data/tract_inside.json:
{"<geoid>": [lon, lat], ...}, each point shapely's representative_point() of the tract's largest part, so it always lies
inside that outline. The Census population center in tracts.geojson does not: 17 of 1,323 fall outside their own tract
(checked 2026-11-30). Exits 1 when a point is not inside its outline or a tract is missing.
"""
import json
import sys
from pathlib import Path

from shapely.geometry import Point, shape

DATA = Path(__file__).resolve().parents[1] / "page" / "data"


def inside_points(areas):
    parts = {}
    for f in areas["features"]:
        g = shape(f["geometry"]).buffer(0)
        geoms = list(g.geoms) if hasattr(g, "geoms") else [g]
        parts.setdefault(f["properties"]["geoid"], []).extend(geoms)
    out = {}
    for geoid, gs in parts.items():
        big = max(gs, key=lambda p: p.area)
        p = big.representative_point()
        out[geoid] = [round(p.x, 5), round(p.y, 5)]
    return out, parts


def main():
    areas = json.loads((DATA / "tract_areas.geojson").read_text(encoding="utf-8"))
    tracts = json.loads((DATA / "tracts.geojson").read_text(encoding="utf-8"))
    pts, parts = inside_points(areas)
    want = {f["properties"]["geoid"] for f in tracts["features"]}
    missing = sorted(want - set(pts))
    outside = [g for g, (x, y) in pts.items() if not any(p.contains(Point(x, y)) for p in parts[g])]
    if missing or outside:
        print(f"STOP: {len(missing)} tracts without an outline {missing[:5]}; {len(outside)} points outside {outside[:5]}")
        return 1
    (DATA / "tract_inside.json").write_text(json.dumps(pts, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    print(f"wrote tract_inside.json: {len(pts)} tracts, every point inside its outline")
    return 0


if __name__ == "__main__":
    sys.exit(main())
