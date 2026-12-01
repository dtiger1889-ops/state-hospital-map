"""Drive times from each tract's center of population to the emergency room's own door, not to the center of the
tract the hospital stands in (a tract's center can be kilometres from the building).

    PY tools/federal_map/feeds/pull_door_times.py

OpenTimes measures tract center to tract center, so a hospital's drive time is really the drive to the middle of
its tract, which can be 5 km from the building. For each South Carolina tract this asks the public OSRM server
(routing.openstreetmap.de, the router check's server) for the drive from the tract center to the doors of its
CANDIDATES nearest emergency rooms by OpenTimes. One table request per hospital per SOURCES_PER_CALL tracts,
1.1 seconds apart (its usage policy: at most one request a second). Every answer is saved first, once, under
RAW_DIR/<ccn>_<n>.json, and never asked again. Writes RAW_DIR/door_times.csv: origin_id, ccn, duration_sec.

A saved answer is read against the origins its manifest entry recorded, after its hash, door and request URL are
checked; only tract-hospital pairs no saved answer covers are asked, in new files numbered after the saved ones
(drive-time fix audit finding 4). CANDIDATES is 8, not 4: the truth review's router found a second-nearest
emergency room as far down as sixth by OpenTimes (finding 2; tests/test_door_times.py holds the panel to it).
"""
import csv
import hashlib
import io
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
from sc_data import hospitals as loader  # noqa: E402
from sc_data import paths  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import access  # noqa: E402
import check_times  # noqa: E402
import er_campuses  # noqa: E402

RAW = paths.ACCESS_RAW
RAW_DIR = paths.RAW_ROOT / "shading-split-2026-11-29" / "door_times"
URL = "https://routing.openstreetmap.de/routed-car/table/v1/driving/"
UA = "sc-atlas-build/1.0"
CANDIDATES = 8
SOURCES_PER_CALL = 60


def candidates(centers, cut, hosp_by_tract, k=CANDIDATES):
    """{origin tract: [ccn, ...]} the k emergency rooms with the smallest OpenTimes times (ties by ccn)."""
    out = {}
    for c in centers:
        best = {}
        for dest, sec in cut.get(c["geoid"], []):
            for ccn in hosp_by_tract.get(dest, []):
                if ccn not in best or sec < best[ccn]:
                    best[ccn] = sec
        out[c["geoid"]] = [ccn for ccn, _ in sorted(best.items(), key=lambda kv: (kv[1], kv[0]))[:k]]
    return out


def jobs(cands, centers, covered=frozenset(), next_n=None):
    """[(ccn, batch number, [origin ids])] for the pairs no saved answer covers, grouped by hospital,
    SOURCES_PER_CALL origins at a time. covered: {(origin, ccn)} already answered; next_n: {ccn: first free batch
    number}, so a new batch never reuses a saved file's name."""
    next_n = next_n or {}
    by_h = {}
    for c in centers:
        for ccn in cands[c["geoid"]]:
            if (c["geoid"], ccn) not in covered:
                by_h.setdefault(ccn, []).append(c["geoid"])
    out = []
    for ccn in sorted(by_h):
        o = sorted(by_h[ccn])
        first = next_n.get(ccn, 0)
        for i in range(0, len(o), SOURCES_PER_CALL):
            out.append((ccn, first + i // SOURCES_PER_CALL, o[i:i + SOURCES_PER_CALL]))
    return out


def saved_answers(manifest, raw_dir, doors, at):
    """[(file name, ccn, [origin ids])] for every saved answer, each checked against its manifest entry: the file's
    sha256, the door it was asked for (still the hospital's door) and the URL (rebuilt from the recorded origins'
    centers). Raises ValueError on any mismatch or on a saved file the manifest does not describe."""
    out = []
    names = {p.name for p in Path(raw_dir).glob("*_*.json") if p.name != "manifest.json"}
    for extra in sorted(names - set(manifest)):
        raise ValueError(f"{extra} has no manifest entry")
    for name in sorted(manifest):
        e = manifest[name]
        ccn = name.rsplit("_", 1)[0]
        body = (Path(raw_dir) / name).read_bytes()
        if hashlib.sha256(body).hexdigest() != e["sha256"]:
            raise ValueError(f"{name} does not match its saved sha256")
        if ccn not in doors or [round(x, 6) for x in doors[ccn]] != [round(x, 6) for x in e["door"]]:
            raise ValueError(f"{name} was asked for a door at {e['door']}, the hospital's door is now {doors.get(ccn)}")
        if any(o not in at for o in e["origins"]) or table_url([at[o] for o in e["origins"]], e["door"]) != e["url"]:
            raise ValueError(f"{name}: its recorded origins no longer rebuild its request")
        out.append((name, ccn, list(e["origins"])))
    return out


def next_numbers(saved):
    """{ccn: first unused batch number} from the saved answers."""
    out = {}
    for name, ccn, _ in saved:
        n = int(name.rsplit("_", 1)[1].split(".")[0])
        out[ccn] = max(out.get(ccn, 0), n + 1)
    return out


def table_url(src_pts, door):
    coords = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in list(src_pts) + [door])
    n = len(src_pts)
    return (URL + coords + "?sources=" + ";".join(str(i) for i in range(n)) + f"&destinations={n}"
            + "&annotations=duration")


def parse(body, origins):
    """[(origin, seconds or None)] from one table answer."""
    data = json.loads(body)
    if data.get("code") != "Ok":
        raise ValueError(f"router answered {data.get('code')}: {data.get('message')}")
    rows = data["durations"]
    if len(rows) != len(origins):
        raise ValueError(f"router gave {len(rows)} rows for {len(origins)} origins")
    return [(o, r[0]) for o, r in zip(origins, rows)]


def main():
    centers = access.read_centers(RAW / "CenPop2020_Mean_TR45.txt")
    cut = access.read_cut(RAW / "opentimes_cut_sc_tract_to_er_tract.csv")
    border = access.read_border_matched(RAW / "border_er_geocoded.csv")
    cands = candidates(centers, cut, access.tract_ers(er_campuses.load()[0], border))
    doors = {k.split(":", 1)[1]: v for k, v in check_times.hospital_points().items()}
    at = {c["geoid"]: (c["lon"], c["lat"]) for c in centers}
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    manifest_path = RAW_DIR / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    try:
        saved = saved_answers(manifest, RAW_DIR, doors, at)
    except (OSError, ValueError) as e:
        print(f"STOP: {e}")
        return 1
    covered = {(o, ccn) for _, ccn, origins in saved for o in origins}
    todo = jobs(cands, centers, covered, next_numbers(saved))
    asked = 0
    for ccn, n, origins in todo:
        if ccn not in doors:
            print(f"STOP: no door location for {ccn}")
            return 1
        raw = RAW_DIR / f"{ccn}_{n}.json"
        if raw.exists():
            print(f"STOP: {raw.name} exists with no manifest entry")
            return 1
        else:
            url = table_url([at[o] for o in origins], doors[ccn])
            if asked:
                time.sleep(1.1)
            body = None
            for attempt in range(2):
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": UA})
                    with urllib.request.urlopen(req, timeout=120) as r:
                        body = r.read()
                    break
                except urllib.error.URLError as e:
                    print(f"  {ccn}_{n}: {e}; retrying once")
                    time.sleep(5)
            asked += 1
            if body is None:
                print(f"STOP: the router did not answer for {ccn}_{n}; saved answers are kept, rerun to resume")
                return 1
            raw.write_bytes(body)
            manifest[raw.name] = {"url": url, "origins": origins, "door": doors[ccn], "bytes": len(body),
                                  "sha256": hashlib.sha256(body).hexdigest(), "pulled": date.today().isoformat()}
            manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    out = {}
    for name in sorted(manifest):
        ccn, origins = name.rsplit("_", 1)[0], manifest[name]["origins"]
        for o, sec in parse((RAW_DIR / name).read_bytes(), origins):
            out.setdefault((o, ccn), sec)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["origin_id", "ccn", "duration_sec"])
    for (o, ccn), sec in sorted(out.items()):
        w.writerow([o, ccn, "" if sec is None else f"{sec:g}"])
    (RAW_DIR / "door_times.csv").write_text(buf.getvalue(), encoding="utf-8")
    none = sum(1 for sec in out.values() if sec is None)
    print(f"{len(manifest)} table answers ({asked} asked now); {len(out):,} tract-to-door times, {none} with no route")
    return 0


if __name__ == "__main__":
    if "--count" in sys.argv:
        c = access.read_centers(RAW / "CenPop2020_Mean_TR45.txt")
        cd = candidates(c, access.read_cut(RAW / "opentimes_cut_sc_tract_to_er_tract.csv"),
                        access.tract_ers(er_campuses.load()[0], access.read_border_matched(RAW / "border_er_geocoded.csv")))
        mf = json.loads((RAW_DIR / "manifest.json").read_text(encoding="utf-8")) if (RAW_DIR / "manifest.json").exists() else {}
        cov = {(o, k.rsplit("_", 1)[0]) for k, v in mf.items() for o in v["origins"]}
        j = jobs(cd, c, cov)
        print(f"{len(j)} new requests, {sum(len(x[2]) for x in j):,} new pairs, {len({x[0] for x in j})} hospitals "
              f"({len(mf)} saved answers)")
        sys.exit(0)
    sys.exit(main())
