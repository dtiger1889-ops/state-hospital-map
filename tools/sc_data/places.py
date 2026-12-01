"""Hospital placement file shared by the map and the funding chart.

data/hospital_places.json is written by the map's hospitals feed (federal_map/feeds/hospitals.py):
    {ccn: {cd, county, county_fips, lat, lon, coord_source, placed_by}}
or, for a hospital the feed could not place,
    {ccn: {unplaced: <reason>, cd: null, county: null, county_fips: null, lat: null, lon: null}}
load() returns {} when the file is absent.
"""
import json
import sys
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parent.parent)
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from sc_data import paths  # noqa: E402

PLACED_KEYS = ("cd", "county", "county_fips", "lat", "lon", "coord_source", "placed_by")
UNPLACED_NULLS = ("cd", "county", "county_fips", "lat", "lon")


def validate(places, ccns=None):
    """Problems as a list of strings; empty when the places dict is well formed.

    With ccns (the loader's CCN set), the file must hold exactly those CCNs.
    """
    problems = []
    for ccn, rec in places.items():
        if not isinstance(rec, dict):
            problems.append(f"{ccn}: record is not an object")
            continue
        if "unplaced" in rec:
            if not rec["unplaced"]:
                problems.append(f"{ccn}: unplaced with no reason")
            for k in UNPLACED_NULLS:
                if k not in rec or rec[k] is not None:
                    problems.append(f"{ccn}: unplaced record needs {k}: null")
        else:
            missing = [k for k in PLACED_KEYS if k not in rec]
            if missing:
                problems.append(f"{ccn}: placed record missing {', '.join(missing)}")
            elif any(rec[k] is None for k in ("cd", "county", "county_fips", "lat", "lon")):
                problems.append(f"{ccn}: placed record has a null place field")
    if ccns is not None:
        ccns = set(ccns)
        for c in sorted(ccns - set(places)):
            problems.append(f"{c}: missing from places")
        for c in sorted(set(places) - ccns):
            problems.append(f"{c}: not a CCN the loader knows")
    return problems


def write(places, path=None, ccns=None):
    problems = validate(places, ccns)
    if problems:
        raise ValueError("hospital places not written: " + "; ".join(problems))
    p = Path(path) if path else paths.PLACES_JSON
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".part")
    tmp.write_text(json.dumps({k: places[k] for k in sorted(places)}, indent=1) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def load(path=None):
    p = Path(path) if path else paths.PLACES_JSON
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))
