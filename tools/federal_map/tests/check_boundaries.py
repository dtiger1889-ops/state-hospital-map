"""Print feature counts, property check and byte sizes for the boundary files."""
import json
from pathlib import Path

D = Path(__file__).resolve().parents[1] / "page" / "data"
for name, n, keys in (("counties.geojson", 46, {"county_fips", "county"}), ("districts.geojson", 7, {"cd"})):
    p = D / name
    fc = json.loads(p.read_text(encoding="utf-8"))
    feats = fc["features"]
    ok = len(feats) == n and all(set(f["properties"]) == keys for f in feats)
    print(name, "features", len(feats), "bytes", p.stat().st_size, "props_ok", ok)
    print("  sample", feats[0]["properties"], feats[-1]["properties"])
    assert ok
