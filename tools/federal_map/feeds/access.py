"""Tract table: nearest and second-nearest emergency room for each census tract.

    PY tools/federal_map/feeds/access.py

No network. Reads raw/sc-hospital-access-2026-11/ and the drive-to-the-door times in
raw/shading-split-2026-11-29/door_times/door_times.csv (pull_door_times.py). Writes
page/data/tracts.geojson and RAW/access_report.json.
"""
import csv
import io
import json
import sys
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from sc_data import hospitals as loader  # noqa: E402
from sc_data import paths  # noqa: E402
from sc_data import state  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hospitals as hosp_feed  # noqa: E402
import er_campuses  # noqa: E402

RAW = paths.ACCESS_RAW
DOOR_TIMES = paths.RAW_ROOT / "shading-split-2026-11-29" / "door_times" / "door_times.csv"
OUT = Path(__file__).resolve().parents[1] / "page" / "data"
STATE_POP = state.POPULATION
USC_OVER_30 = state.PUBLISHED_OVER_30  # the state's published comparison figure; None when there is none
BANDS = (("under 10", 0, 10), ("10-20", 10, 20), ("20-30", 20, 30), ("30-45", 30, 45.0000001), ("over 45", 45.0000001, 1e18))


class AccessError(ValueError):
    pass


def read_centers(path):
    out = []
    seen = set()
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            geoid = r["STATEFP"] + r["COUNTYFP"] + r["TRACTCE"]
            if geoid in seen:
                raise AccessError(f"tract {geoid} appears twice in the centers file")
            seen.add(geoid)
            out.append({"geoid": geoid, "county_fips": r["STATEFP"] + r["COUNTYFP"],
                        "pop": int(r["POPULATION"]), "lat": float(r["LATITUDE"]),
                        "lon": float(r["LONGITUDE"])})
    return out


def read_cut(path):
    """{origin tract: [(destination tract, seconds)]}"""
    out = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            out.setdefault(r["origin_id"], []).append((r["destination_id"], float(r["duration_sec"])))
    return out


def read_border_matched(path):
    """Matched rows of the batch geocoder answer: [{ccn, lon, lat, tract, matched}]."""
    out = []
    for rec in csv.reader(io.StringIO(Path(path).read_text(encoding="utf-8"))):
        if len(rec) >= 12 and rec[2] == "Match" and rec[8] and rec[9] and rec[10]:
            lon, lat = rec[5].split(",")
            out.append({"ccn": rec[0], "lon": float(lon), "lat": float(lat),
                        "tract": rec[8] + rec[9] + rec[10], "matched": rec[4]})
    retry = Path(path).with_name("border_er_retry_matched.csv")  # single-address retry, if any
    if retry.exists():
        with open(retry, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                out.append({"ccn": r["facility_id"], "lon": float(r["lon"]), "lat": float(r["lat"]),
                            "tract": r["tract"], "matched": r["matched_address"]})
    return out


def tract_hospitals(rows, ers, border):
    """{tract id: [CCN, ...]} for the state's emergency rooms and matched border emergency rooms."""
    out = {}
    for r in rows:
        if r["ccn"] in ers and r.get("ruca_2020_tract"):
            out.setdefault(r["ruca_2020_tract"], []).append(r["ccn"])
    for b in border:
        out.setdefault(b["tract"], []).append(b["ccn"])
    return out


def tract_ers(campuses, border):
    """{tract id: [key, ...]} for the emergency room campuses of feeds/er_campuses.py (key: the Medicare number, or the
    state license of a campus that shares one) and matched border emergency rooms. tract_hospitals above lists
    Medicare numbers only, which miss campuses that share a number; it is kept for the tests that prove that."""
    out = {}
    for c in campuses:
        out.setdefault(c["tract"], []).append(c["key"])
    for b in border:
        out.setdefault(b["tract"], []).append(b["ccn"])
    return out


def read_door_times(path):
    """{origin tract: {ccn: seconds}} from door_times.csv (pull_door_times.py). Every origin the router was asked about
    has an entry; a pair with no road route is left out of it, so an origin with no route at all maps to {}. A missing
    file raises: the build never falls back to the centroid method."""
    out = {}
    with open(Path(path), newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            times = out.setdefault(r["origin_id"], {})
            if r["duration_sec"] != "":
                times[r["ccn"]] = float(r["duration_sec"])
    return out


def build(centers, cut, hosp_by_tract, door=None):
    """One dict per tract: geoid, county_fips, pop, n1, m1, n2, m2, closer_than_pct, lon, lat.

    door: {origin tract: {ccn: seconds}} drives to the emergency room's own door. Given, only those hospitals are
    ranked, by those times; OpenTimes alone measures to the center of the hospital's tract, which can be kilometres
    from the building. A tract OpenTimes reaches but the door
    times never asked about raises ValueError instead of quietly using OpenTimes. door=None is the old method, kept
    for the tests that prove it fails the truth panel."""
    out = []
    for c in centers:
        cands = {}
        for dest, sec in cut.get(c["geoid"], []):
            for ccn in hosp_by_tract.get(dest, []):
                if ccn not in cands or sec < cands[ccn]:
                    cands[ccn] = sec
        if door is not None:
            if c["geoid"] in door:
                cands = dict(door[c["geoid"]])
            elif cands:
                raise ValueError(f"no door times for tract {c['geoid']}; run feeds/pull_door_times.py")
        ranked = sorted(cands.items(), key=lambda kv: (kv[1], kv[0]))
        n1 = m1 = n2 = m2 = None
        if ranked:
            n1, m1 = f"hospital:{ranked[0][0]}", round(ranked[0][1] / 60, 1)
        if len(ranked) > 1:
            n2, m2 = f"hospital:{ranked[1][0]}", round(ranked[1][1] / 60, 1)
        out.append({"geoid": c["geoid"], "county_fips": c["county_fips"], "pop": c["pop"],
                    "n1": n1, "m1": m1, "n2": n2, "m2": m2, "closer_than_pct": None,
                    "lon": c["lon"], "lat": c["lat"]})
    total = sum(t["pop"] for t in out)
    for t in out:
        if t["m1"] is not None and total:
            farther = sum(u["pop"] for u in out if u["m1"] is not None and u["m1"] > t["m1"])
            t["closer_than_pct"] = int(round(100 * farther / total))
    return out


def band_counts(tracts):
    counts = {name: 0 for name, _, _ in BANDS}
    counts["no road route"] = 0
    for t in tracts:
        if t["m1"] is None:
            counts["no road route"] += t["pop"]
            continue
        for name, lo, hi in BANDS:
            if lo <= t["m1"] < hi:
                counts[name] += t["pop"]
                break
    return counts


def to_geojson(tracts):
    feats = []
    for t in tracts:
        props = {k: t[k] for k in ("geoid", "county_fips", "pop", "n1", "m1", "n2", "m2", "closer_than_pct")}
        feats.append({"type": "Feature", "properties": props,
                      "geometry": {"type": "Point", "coordinates": [t["lon"], t["lat"]]}})
    return {"type": "FeatureCollection", "features": feats}


def main():
    centers = read_centers(RAW / state.CENPOP_NAME)
    cut = read_cut(RAW / state.CUT_NAME)
    border = read_border_matched(RAW / "border_er_geocoded.csv")
    try:
        campuses, _ = er_campuses.load()
        tracts = build(centers, cut, tract_ers(campuses, border), read_door_times(DOOR_TIMES))
    except (OSError, ValueError) as e:
        print(f"STOP: {e}")
        return 1
    total = sum(t["pop"] for t in tracts)
    if total != STATE_POP:
        print(f"STOP: population sums to {total:,}, not {STATE_POP:,} (difference {total - STATE_POP:+,})")
        return 1
    bands = band_counts(tracts)
    one_reach = sum(1 for t in tracts if t["n1"] and not t["n2"])
    over30 = sum(t["pop"] for t in tracts if t["m1"] is not None and t["m1"] > 30)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "tracts.geojson").write_text(json.dumps(to_geojson(tracts), separators=(",", ":")), encoding="utf-8")
    report = {"tracts": len(tracts), "state_population": total, "people_by_band_of_m1": bands,
              "one_emergency_room_reachable_tracts": one_reach,
              "people_over_30_minutes": over30,
              "published_over_30_minutes": USC_OVER_30,
              "comparison_note": "The published figure uses a different method and hospital list; recorded for comparison, never forced to match."}
    (RAW / "access_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    five = [bands[n] for n, _, _ in BANDS]
    print(f"tracts {len(tracts):,}; people {total:,}; by band {' / '.join(f'{v:,}' for v in five)} "
          f"+ no road route {bands['no road route']:,} = {sum(five) + bands['no road route']:,}; "
          f"one emergency room reachable {one_reach} tracts; over 30 minutes {over30:,}"
          + (f" (published figure {USC_OVER_30:,})" if USC_OVER_30 else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
