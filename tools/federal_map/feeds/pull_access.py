"""Every download the hospital map needs, saved once with a manifest.

    PY tools/federal_map/feeds/pull_access.py

Pulls, in order: a. Census 2020 tract centers of population for the state (config/state.json); b. CMS hospital
general information for each neighbor state listed there; c. Census batch geocoder for the border
emergency rooms; d. OpenTimes car travel times (Parquet, to the bulk folder); e. the cut the feeds
read; f. three geocoder answers saved as test fixtures. A file already saved with the manifest's
sha256 is read and never downloaded again.
"""
import csv
import hashlib
import io
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from sc_data import cache, paths, state  # noqa: E402
from sc_data import hospitals as loader  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hospitals as hosp_feed  # noqa: E402

RAW = paths.ACCESS_RAW
BULK_DIR = paths.OPENTIMES
FM = Path(__file__).resolve().parents[1]
FIXTURES = FM / "tests" / "fixtures"
VIEW = FM / "page" / "config" / "hospital_view.json"
UA = "sc-atlas-build/1.0"
CENTERS_URL = state.CENPOP_URL
CMS_URL = ("https://data.cms.gov/provider-data/api/1/datastore/query/xubh-q36u/0"
           "?conditions%5B0%5D%5Bproperty%5D=state&conditions%5B0%5D%5Bvalue%5D={st}&limit=500")
CMS_META = "https://data.cms.gov/provider-data/api/1/metastore/schemas/dataset/items/xubh-q36u"
BATCH_URL = "https://geocoding.geo.census.gov/geocoder/geographies/addressbatch"
GEO = "https://geocoding.geo.census.gov/geocoder/geographies/"
OT_BASE = "https://data.opentimes.org/times/version=0.0.1/mode=car/"
BORDER_TYPES = ("Acute Care Hospitals", "Critical Access Hospitals")
PER_ORIGIN = 8


def http(url, data=None, headers=None, timeout=300):
    h = {"User-Agent": UA}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def record(manifest, path, url, rows, filter_text):
    """Add a manifest entry for a file this script wrote itself."""
    b = Path(path).read_bytes()
    manifest[Path(path).name] = {
        "url": url, "filter": filter_text, "rows": rows, "bytes": len(b),
        "sha256": hashlib.sha256(b).hexdigest(), "source_last_modified": None,
        "national_bytes": None, "path": cache._stored_path(path)}


def save_once(path, body, manifest, url, rows, filter_text):
    """Write a derived file only if it is not already saved with the manifest's sha256."""
    path = Path(path)
    if cache._on_disk_matches(path, manifest):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    record(manifest, path, url, rows, filter_text)
    return True


def read_centers(path):
    """Rows of the tract centers file as dicts {geoid, pop, lat, lon}."""
    out = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            out.append({"geoid": r["STATEFP"] + r["COUNTYFP"] + r["TRACTCE"],
                        "county_fips": r["STATEFP"] + r["COUNTYFP"],
                        "pop": int(r["POPULATION"]), "lat": float(r["LATITUDE"]),
                        "lon": float(r["LONGITUDE"])})
    return out


def pull_cms_border(manifest):
    """b. CMS general information for NC and GA; returns the border emergency-room rows."""
    rows = []
    saved_ua = cache.USER_AGENT
    cache.USER_AGENT = "Python-urllib/3.14"  # data.cms.gov answers 403 to the build's own agent string
    for st in state.NEIGHBORS:
        dest = RAW / f"cms_hospital_general_information_{st}.json"
        url = CMS_URL.format(st=st)
        try:
            cache.fetch(url, dest, manifest, f"state={st}")
            data = json.loads(dest.read_text(encoding="utf-8"))
            res = data["results"]
            if not res or any(r.get("state") != st for r in res):
                raise ValueError("unexpected rows")
        except (urllib.error.URLError, KeyError, ValueError) as e:
            raise SystemExit(f"STOP: CMS pull for {st} failed ({e}). Fallback: download the Hospital General Information "
                             f"CSV from https://data.cms.gov/provider-data/dataset/xubh-q36u, keep the rows whose state is {st}, "
                             f"and save them as {dest} in the shape {{\"results\": [one object per row, the CSV's column names "
                             f"in lower case with underscores]}}; then run this again")
        manifest[dest.name]["rows"] = len(res)
        rows.extend(res)
    cache.USER_AGENT = saved_ua
    return [r for r in rows if r.get("emergency_services") == "Yes"
            and r.get("hospital_type") in BORDER_TYPES]


def multipart(fields, file_field, filename, content):
    boundary = "----scatlas" + uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n')
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
                 f'filename="{filename}"\r\nContent-Type: text/csv\r\n\r\n')
    body = "".join(parts).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def geocode_border(border_rows, manifest):
    """c. Batch-geocode border hospitals; returns (matched rows, unmatched rows)."""
    out = RAW / "border_er_geocoded.csv"
    unm = RAW / "border_er_unmatched.csv"
    inp = RAW / "border_er_input.csv"
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    for r in border_rows:
        w.writerow([r["facility_id"], r["address"], r["citytown"], r["state"], r["zip_code"]])
    save_once(inp, buf.getvalue().encode("utf-8"), manifest, "derived from the CMS NC and GA files",
              len(border_rows), "emergency_services Yes, acute care or critical access")
    if not cache._on_disk_matches(out, manifest):
        body, ctype = multipart({"benchmark": "Public_AR_Current", "vintage": "Current_Current"},
                                "addressFile", "border.csv", buf.getvalue().encode("utf-8"))
        reply = None
        for attempt in range(2):
            try:
                reply = http(BATCH_URL, data=body, headers={"Content-Type": ctype}, timeout=600)
                break
            except urllib.error.URLError:
                time.sleep(5)
        if reply is None:
            raise SystemExit("STOP: the Census batch geocoder did not answer twice")
        save_once(out, reply, manifest, BATCH_URL, len(border_rows), "POST addressbatch")
    matched, unmatched = [], []
    for rec in csv.reader(io.StringIO(out.read_text(encoding="utf-8"))):
        if len(rec) >= 12 and rec[2] == "Match" and rec[8] and rec[9] and rec[10]:
            lon, lat = rec[5].split(",")
            matched.append({"id": rec[0], "lon": float(lon), "lat": float(lat),
                            "tract": rec[8] + rec[9] + rec[10], "matched": rec[4]})
        else:
            unmatched.append(rec[0])
    matched, unmatched = retry_unmatched(border_rows, matched, unmatched, manifest)
    ub = ("\n".join(["facility_id"] + unmatched) + "\n").encode("utf-8")
    # derived list: rewritten after the retry, with its manifest row
    unm.write_bytes(ub)
    record(manifest, unm, "derived from border_er_geocoded.csv and the single-address retry",
           len(unmatched), "no match after retry")
    return matched, unmatched


OFFSETS = (1, 2, 5, 10, 25, 50, 100)


def neighbor_match(fid, r, manifest):
    """Second retry: the Census ranges lack some hospital house numbers. Try the same street with a
    nearby house number (same block, so the same tract in practice) and keep the first match.
    All replies are saved in one new raw file per hospital, border_retry2_<id>.json.
    """
    street = re.split(r"\s*(?:,|PO BOX|P\.?O\.? BOX|BOX)\s", r["address"].upper() + " ", maxsplit=1)[0].strip()
    m = re.match(r"^(\d+)\s+(.+)$", street)
    if not m:
        return []
    num, rest = int(m.group(1)), m.group(2)
    raw = RAW / f"border_retry2_{fid}.json"
    if raw.exists():
        saved = json.loads(raw.read_text(encoding="utf-8"))
    else:
        saved = {"attempts": []}
        for off in OFFSETS:
            for n in (num - off, num + off):
                if n < 1:
                    continue
                addr = f"{n} {rest}, {r['citytown']}, {r['state']}, {r['zip_code']}"
                try:
                    body = http(GEO.replace("geographies", "locations") + "onelineaddress?address="
                                + urllib.parse.quote(addr) + "&benchmark=Public_AR_Current&format=json", timeout=60)
                    reply = json.loads(body)
                except (urllib.error.URLError, ValueError):
                    continue
                saved["attempts"].append({"address": addr, "reply": reply})
                if reply.get("result", {}).get("addressMatches"):
                    break
            else:
                continue
            break
        raw.write_text(json.dumps(saved, indent=1), encoding="utf-8")
        record(manifest, raw, "geocoder/locations/onelineaddress, nearby house numbers", len(saved["attempts"]),
               f"{fid}: house number {num} not in the Census ranges")
    for a in saved["attempts"]:
        ms = a["reply"].get("result", {}).get("addressMatches")
        if ms:
            ms[0]["matchedAddress"] = ms[0].get("matchedAddress", "") + " (nearby number; CMS lists " + r["address"] + ")"
            return ms
    return []


def retry_unmatched(border_rows, matched, unmatched, manifest):
    """One retry per batch-unmatched address with the single-address endpoint.

    Raw replies are saved once as new files (never overwritten); recovered rows go to
    border_er_retry_matched.csv. Returns (matched + recovered, still unmatched).
    """
    by_id = {r["facility_id"]: r for r in border_rows}
    q = "benchmark=Public_AR_Current&format=json"
    recovered, still = [], []
    for fid in unmatched:
        r = by_id[fid]
        addr = f"{r['address']}, {r['citytown']}, {r['state']}, {r['zip_code']}"
        loc = RAW / f"border_retry_{fid}_locations.json"
        if not loc.exists():
            body = None
            for attempt in range(2):
                try:
                    body = http(GEO.replace("geographies", "locations") + "onelineaddress?address="
                                + urllib.parse.quote(addr) + "&" + q, timeout=60)
                    break
                except urllib.error.URLError:
                    time.sleep(3)
            if body is None:
                still.append(fid)
                continue
            loc.write_bytes(body)
            record(manifest, loc, "geocoder/locations/onelineaddress retry", 1, addr)
        try:
            ms = json.loads(loc.read_text(encoding="utf-8"))["result"]["addressMatches"]
        except (KeyError, ValueError):
            ms = []
        if not ms:
            ms = neighbor_match(fid, r, manifest)
        if not ms:
            still.append(fid)
            continue
        x, y = ms[0]["coordinates"]["x"], ms[0]["coordinates"]["y"]
        geo = RAW / f"border_retry_{fid}_geographies.json"
        if not geo.exists():
            try:
                body = http(GEO + f"coordinates?x={x}&y={y}&benchmark=Public_AR_Current&vintage=Current_Current"
                            "&layers=all&format=json", timeout=60)
            except urllib.error.URLError:
                still.append(fid)
                continue
            geo.write_bytes(body)
            record(manifest, geo, "geocoder/geographies/coordinates retry", 1, f"{x},{y}")
        try:
            tr = json.loads(geo.read_text(encoding="utf-8"))["result"]["geographies"]["Census Tracts"][0]["GEOID"]
        except (KeyError, IndexError, ValueError):
            still.append(fid)
            continue
        recovered.append({"id": fid, "lon": float(x), "lat": float(y), "tract": tr,
                          "matched": ms[0].get("matchedAddress", "")})
    out = RAW / "border_er_retry_matched.csv"
    if recovered or out.exists():
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["facility_id", "lon", "lat", "tract", "matched_address"])
        for m in recovered:
            w.writerow([m["id"], m["lon"], m["lat"], m["tract"], m["matched"]])
        out.write_bytes(buf.getvalue().encode("utf-8"))
        record(manifest, out, "derived from the single-address retry", len(recovered), "recovered rows")
    return matched + recovered, still


def newest_opentimes_year():
    try:
        years = sorted(set(re.findall(r'href="year=(\d{4})/"', http(OT_BASE, timeout=60).decode())))
        for y in reversed(years):
            if "times-0.0.1-car" in http(f"{OT_BASE}year={y}/geography=tract/state={state.FIPS}/", timeout=60).decode():
                return int(y)
    except (urllib.error.URLError, OSError):
        pass
    return 2024


def pull_opentimes(manifest):
    year = newest_opentimes_year()
    folder = f"{OT_BASE}year={year}/geography=tract/state={state.FIPS}/"
    names = sorted(set(re.findall(r'href="([^"]+\.parquet)"', http(folder, timeout=60).decode())))
    total = 0
    files = []
    for n in names:
        dest = BULK_DIR / n
        e = cache.fetch(folder + n, dest, manifest, f"year={year} tract state {state.FIPS}")
        total += e["bytes"]
        files.append(dest)
    return year, files, total


def build_cut(centers, parquet_files, hospital_tracts, manifest):
    """e. For each SC origin tract, the PER_ORIGIN smallest times to a tract holding an emergency room."""
    import pandas as pd
    import pyarrow.parquet as pq
    origins = {c["geoid"] for c in centers}
    frames = []
    for f in parquet_files:
        t = pq.read_table(f, columns=["origin_id", "destination_id", "duration_sec"],
                          filters=[("destination_id", "in", sorted(hospital_tracts))])
        frames.append(t.to_pandas())
    df = pd.concat(frames, ignore_index=True)
    df = df[df["origin_id"].isin(origins)]
    df["origin_id"] = df["origin_id"].astype(str)
    df["destination_id"] = df["destination_id"].astype(str)
    selfrows = df[df["origin_id"] == df["destination_id"]]["origin_id"]
    have_self = set(selfrows)
    extra = [{"origin_id": o, "destination_id": o, "duration_sec": 0.0}
             for o in sorted(origins & hospital_tracts) if o not in have_self]
    if extra:
        df = pd.concat([df, pd.DataFrame(extra)], ignore_index=True)
    df = df.dropna(subset=["duration_sec"])
    df = df.sort_values(["origin_id", "duration_sec", "destination_id"])
    cut = df.groupby("origin_id", sort=True).head(PER_ORIGIN)
    buf = io.StringIO()
    buf.write("origin_id,destination_id,duration_sec\n")
    for r in cut.itertuples(index=False):
        buf.write(f"{r.origin_id},{r.destination_id},{float(r.duration_sec):g}\n")
    dest = RAW / state.CUT_NAME
    # the cut is derived: always rewrite so it follows the hospital set; manifest row follows
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(buf.getvalue().encode("utf-8"))
    record(manifest, dest, "derived from the OpenTimes file", len(cut),
           f"{PER_ORIGIN} smallest duration_sec per SC origin tract to a tract holding an emergency room")
    return len(cut), cut["origin_id"].nunique()


def geocoder_fixtures(manifest):
    """f. Three geocoder answers saved as test fixtures; returns 'census' or 'nearest_center'."""
    q = "benchmark=Public_AR_Current&vintage=Current_Current&layers=all&format=json"
    calls = [
        ("geocoder_columbia.json", GEO + "onelineaddress?address=" + urllib.parse.quote("1100 Gervais St, Columbia, SC 29201") + "&" + q),
        ("geocoder_charlotte.json", GEO + "onelineaddress?address=" + urllib.parse.quote("600 E 4th St, Charlotte, NC 28202") + "&" + q),
        ("geocoder_coordinates.json", GEO + "coordinates?x=-81.0334&y=34.0012&" + q),
    ]
    FIXTURES.mkdir(parents=True, exist_ok=True)
    tap = "census"
    for name, url in calls:
        dest = FIXTURES / name
        if not dest.exists():
            body = None
            for attempt in range(2):
                try:
                    body = http(url, timeout=60)
                    break
                except urllib.error.URLError:
                    time.sleep(3)
            if body is None:
                if name == "geocoder_coordinates.json":
                    tap = "nearest_center"
                continue
            dest.write_bytes(body)
        if name == "geocoder_coordinates.json":
            try:
                g = json.loads(dest.read_text(encoding="utf-8"))["result"]["geographies"]
                if not g.get("Census Tracts"):
                    tap = "nearest_center"
            except (KeyError, ValueError):
                tap = "nearest_center"
    return tap


def update_view(**kv):
    VIEW.parent.mkdir(parents=True, exist_ok=True)
    cur = {}
    if VIEW.exists():
        cur = json.loads(VIEW.read_text(encoding="utf-8"))
    defaults = {"time_display": "bands", "closure_view": True, "tap_lookup": "nearest_center",
                "show_quote": False}
    for k, v in defaults.items():
        cur.setdefault(k, v)
    cur.update(kv)
    VIEW.write_text(json.dumps(cur, indent=2) + "\n", encoding="utf-8")


def old_pull_dates(text):
    """{file: (sha256, pulled date)} from an existing SOURCES.md table."""
    out = {}
    for row in text.splitlines():
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cells) == 6 and re.fullmatch(r"[0-9a-f]{64}", cells[4]):
            out[cells[0]] = (cells[4], cells[5])
    return out


def write_sources(manifest, raw=None):
    """A rerun keeps each unchanged file's first pulled date; only a new or changed file gets today's."""
    raw = Path(raw or RAW)
    src = raw / "SOURCES.md"
    old = old_pull_dates(src.read_text(encoding="utf-8")) if src.is_file() else {}
    today = date.today().isoformat()
    lines = ["# Sources: SC hospital access pulls", "",
             "Pulled by tools/federal_map/feeds/pull_access.py (date per file below). Raw files are read-only evidence.",
             "", "| file | URL | rows | bytes | sha256 | pulled |", "|---|---|---|---|---|---|"]
    for name, e in sorted(manifest.items()):
        sha, when = old.get(name, (None, None))
        pulled = when if sha == e["sha256"] else today
        lines.append(f"| {name} | {e['url']} | {e.get('rows')} | {e['bytes']} | {e['sha256']} | {pulled} |")
    src.write_text("\n".join(lines) + "\n", encoding="utf-8")


def er_tracts(matched):
    """Tracts holding an emergency room: the campuses of feeds/er_campuses.py and the matched border hospitals."""
    import er_campuses
    return {c["tract"] for c in er_campuses.load()[0]} | {m["tract"] for m in matched}


def cut_only():
    """--cut: rewrite only e., the cut, from the OpenTimes files already in the bulk folder (no network), so the cut
    follows the emergency room list."""
    mpath = RAW / "manifest.json"
    manifest = cache.load_manifest(mpath)
    centers = read_centers(RAW / state.CENPOP_NAME)
    files = sorted(BULK_DIR.glob(f"times-*-car-*-tract-{state.FIPS}-*.parquet"))
    if not files:
        print(f"STOP: no OpenTimes files in {BULK_DIR}")
        return 1
    import access
    matched = access.read_border_matched(RAW / "border_er_geocoded.csv")
    ncut, norig = build_cut(centers, files, er_tracts(matched), manifest)
    cache.save_manifest(manifest, mpath)
    print(f"cut {ncut:,} rows for {norig:,} origins from {len(files)} OpenTimes file(s)")
    return 0


def main():
    if "--cut" in sys.argv:
        return cut_only()
    RAW.mkdir(parents=True, exist_ok=True)
    mpath = RAW / "manifest.json"
    manifest = cache.load_manifest(mpath)
    # a
    cdest = RAW / state.CENPOP_NAME
    cache.fetch(CENTERS_URL, cdest, manifest, f"state {state.FIPS} tract centers")
    centers = read_centers(cdest)
    manifest[cdest.name]["rows"] = len(centers)
    # b, c
    border = pull_cms_border(manifest)
    matched, unmatched = geocode_border(border, manifest)
    # d
    year, files, total = pull_opentimes(manifest)
    # e
    ncut, norig = build_cut(centers, files, er_tracts(matched), manifest)
    # f
    tap = geocoder_fixtures(manifest)
    update_view(tap_lookup=tap)
    cache.save_manifest(manifest, mpath)
    write_sources(manifest)
    print(f"tract centers {len(centers):,} rows; border ER hospitals {len(matched)} (unmatched {len(unmatched)}); "
          f"opentimes year {year}, {len(files)} file(s), {total:,} bytes; cut {ncut:,} rows for {norig:,} origins")
    return 0


if __name__ == "__main__":
    sys.exit(main())
