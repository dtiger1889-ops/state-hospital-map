"""Build page/data/places.json: the state's towns, counties and ZIP codes with a point inside each.

The address search uses it for a town name or ZIP code typed alone, which the Census Geocoder cannot place.
Input: the Census Bureau's 2026 Gazetteer files (places, counties, ZIP Code Tabulation Areas), kept with the
bulk data; a manifest of the downloads (URL, size, sha256) is written next to the address-search research pulls.
Run: python -I tools/federal_map/feeds/places.py
"""
import hashlib
import json
import re
import urllib.request
import sys
import zipfile
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
from sc_data import paths, state  # noqa: E402

ROOT = paths.ROOT
BULK = paths.BULK / "gazetteer_2026"
RAW = paths.RAW_ROOT / "address-search-usability-2026-11-29"
OUT = ROOT / "tools" / "federal_map" / "page" / "data" / "places.json"
URL = "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2026_Gazetteer/2026_Gaz_{}_national.zip"
KINDS = ("place", "counties", "zcta")
SOURCE = {"title": "2026 Gazetteer files: places, counties and ZIP Code Tabulation Areas", "publisher": "U.S. Census Bureau",
          "url": "https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html",
          "data_date": "2026 Gazetteer", "used_for": "the middle of a town, county or ZIP code typed without a street"}
SUFFIX = re.compile(r"\s+(city|town|CDP|village)$")


def rows(kind):
    """The Gazetteer file's rows as dicts. A zip already on disk is evidence: read it, never re-download over it."""
    z = BULK / f"2026_Gaz_{kind}_national.zip"
    if not z.exists():
        BULK.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(URL.format(kind), timeout=120) as r:
            z.write_bytes(r.read())
    with zipfile.ZipFile(z) as zf:
        text = zf.read(zf.namelist()[0]).decode("utf-8")
    lines = text.splitlines()
    head = [h.strip() for h in lines[0].split("|")]
    return [dict(zip(head, (c.strip() for c in l.split("|")))) for l in lines[1:] if l.strip()]


def pt(r):
    return [round(float(r["INTPTLAT"]), 5), round(float(r["INTPTLONG"]), 5)]


def build():
    places = sorted({(SUFFIX.sub("", r["NAME"]), *pt(r)) for r in rows("place") if r["USPS"] == state.POSTAL})
    counties = sorted((r["NAME"].replace(" County", ""), *pt(r)) for r in rows("counties") if r["USPS"] == state.POSTAL)
    zips = {r["GEOID"]: pt(r) for r in rows("zcta") if r["GEOID"].startswith(state.ZIP_PREFIXES)}
    return {"places": [list(p) for p in places], "counties": [list(c) for c in counties], "zips": zips}


def manifest(raw=None, bulk=None):
    """Write gazetteer_manifest.json (the raw folder is made when absent). raw and bulk default to the project's."""
    raw, bulk = Path(raw or RAW), Path(bulk or BULK)
    m = raw / "gazetteer_manifest.json"
    if m.exists():
        return
    raw.mkdir(parents=True, exist_ok=True)
    out = []
    for k in KINDS:
        z = bulk / f"2026_Gaz_{k}_national.zip"
        out.append({"url": URL.format(k), "file": str(z), "bytes": z.stat().st_size,
                    "sha256": hashlib.sha256(z.read_bytes()).hexdigest()})
    m.write_text(json.dumps(out, indent=1), encoding="utf-8")


def add_source():
    p = OUT.parent / "sources.json"
    src = json.loads(p.read_text(encoding="utf-8"))
    src = [s for s in src if s["title"] != SOURCE["title"]] + [SOURCE]
    p.write_text(json.dumps(src, separators=(",", ":")), encoding="utf-8")


def main():
    d = build()
    OUT.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
    manifest()
    add_source()
    print(f"places.json: {len(d['places'])} places, {len(d['counties'])} counties, {len(d['zips'])} ZIP codes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
