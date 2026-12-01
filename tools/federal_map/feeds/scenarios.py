"""Scenarios for the what-if view.

    PY tools/federal_map/feeds/scenarios.py [--src <scenarios_src.json>] [--out <scenarios.json>]

No network. Reads config/scenarios_src.json (hand-written: one entry per scenario, with its kind, stops and sources) and joins each entry to
- raw/sc-hospitals-2026-11-15/sc_hospitals_master.csv (net_income, fy_end, prior_fy_end, health system),
- hospital_amounts.csv in the funding raw folder (sc_data/paths.py FUNDING_RAW; S-10 line 5, the Medicaid supplemental
  and disproportionate-share payments each hospital reported outside its Medicaid net revenue, CMS hospital cost
  reports; no shipped feed makes it, inputs/README.md gives its columns; absent, the comparison is skipped),
- page/data/hospitals.geojson (id, name, city, er, money),
and writes page/data/scenarios.json (the scenarios of config/scenarios_src.json with each hospital's figures joined on),
and page/data/whatif_empty.geojson beside it (an empty FeatureCollection that three what-if layers load; no other feed
writes it). The South Carolina entries cite Public Law 119-21 section 71116 (money_steps) and
a June 2025 letter from senators on rural hospitals (named_list); your scenarios cite their own sources. The build stops, naming it, on a scenario with no
source address or a non-https one, a named hospital that is not an emergency room on the map, and a stop whose closed
set runs any neighborhood's ranked list out.
"""
import argparse
import csv
import datetime
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import whatif  # noqa: E402

FM = HERE.parent
ROOT = FM.parents[1]
PAGE_DATA = FM / "page" / "data"
SRC = FM / "config" / "scenarios_src.json"
OUT = PAGE_DATA / "scenarios.json"
if str(FM.parent) not in sys.path:
    sys.path.insert(0, str(FM.parent))
from sc_data import paths  # noqa: E402

MASTER = paths.MASTER_CSV
AMOUNTS = paths.FUNDING_RAW / "hospital_amounts.csv"
KINDS = ("money_steps", "named_list", "status_list")


class ScenarioError(ValueError):
    pass


def _int(v):
    v = (v or "").strip()
    return int(float(v)) if v else None


def read_master():
    with open(MASTER, newline="", encoding="utf-8-sig") as fh:
        return {r["ccn"]: r for r in csv.DictReader(fh)}


def read_amounts(path=None):
    """{ccn: row} of hospital_amounts.csv (columns and source: inputs/README.md). No feed makes the file: when it is
    absent this prints a message and returns {}, so no hospital is marked compared and the money-step scenarios show
    nothing to compare, while the named and status lists still build."""
    path = Path(path) if path else AMOUNTS
    if not path.is_file():
        print(f"SKIP: {path} is missing, so the Medicaid-payment comparison is skipped and no hospital is marked "
              f"compared (inputs/README.md says how to make the file)")
        return {}
    with open(path, newline="", encoding="utf-8") as fh:
        return {r["ccn"]: r for r in csv.DictReader(fh)}


def read_doors():
    """{door id: properties} of every emergency room on the map (hospitals.geojson, er true)."""
    data = json.loads((PAGE_DATA / "hospitals.geojson").read_text(encoding="utf-8"))
    return {f["properties"]["id"]: f["properties"] for f in data["features"] if f["properties"].get("er")}


def hospital_row(p, master, amounts, note=None):
    """One hospital's row of the `scenarios` contract. p: its hospitals.geojson properties."""
    ccn = p.get("ccn")
    row = {"id": p["id"], "name": p["name"], "city": p["city"], "system": None, "fy_end": None,
           "prior_fy_end": None, "net_income": None, "extra_medicaid": None, "compared": False, "why_not": None,
           "note": note}
    m = master.get(ccn) if ccn else None
    if m:
        row["system"] = (m.get("health_system_ahrq_2023") or "").strip() or None
    if p.get("money") == "shared_number" or not ccn:
        row["why_not"] = "it shares another hospital's report"
        return row
    if not m or _int(m.get("net_income")) is None:
        row["why_not"] = "it has no net income in its latest report"
        return row
    row["fy_end"] = m["fy_end"]
    row["prior_fy_end"] = (m.get("prior_fy_end") or "").strip() or None
    row["net_income"] = _int(m["net_income"])
    a = amounts.get(ccn)
    if not a or _int(a.get("medicaid_s10_line5")) is None:
        row["why_not"] = "it does not report these payments separately"
        return row
    if a["fy_end"] != m["fy_end"]:
        row["why_not"] = "its two reports are from different years"
        return row
    row["extra_medicaid"] = _int(a["medicaid_s10_line5"])
    row["compared"] = True
    return row


def falls_below(h, share):
    """A compared hospital that was at or above break-even and, with `share` of its extra Medicaid payments gone, is
    below it. A negative line 5 amount (Novant Health Hilton Head) is kept as reported and can only raise the figure."""
    return bool(h["compared"] and h["net_income"] >= 0 and h["net_income"] - share * h["extra_medicaid"] < 0)


def already_below(h):
    """A compared hospital that lost money in its last reported year."""
    return bool(h["compared"] and h["net_income"] < 0)


def closed_at(scenario, stop_key=None):
    """Door ids a scenario closes: for money_steps the hospitals that fall below break-even at the stop (the default
    stop when none is given); for the other kinds the listed hospitals."""
    if scenario["kind"] != "money_steps":
        return [h["id"] for h in scenario["hospitals"]]
    key = stop_key or scenario["default_stop"]
    share = next(s["share"] for s in scenario["stops"] if s["key"] == key)
    return [h["id"] for h in scenario["hospitals"] if falls_below(h, share)]


def check_entry(e, doors):
    sid = e.get("id") or "(no id)"
    if e.get("kind") not in KINDS:
        raise ScenarioError(f"scenario {sid}: kind {e.get('kind')!r} is not one of {', '.join(KINDS)}")
    for k in ("title", "what", "origin"):
        if not str(e.get(k) or "").strip():
            raise ScenarioError(f"scenario {sid}: has no {k}")
    if not e.get("sources"):
        raise ScenarioError(f"scenario {sid}: has no source address")
    for s in e["sources"]:
        url = str(s.get("url") or "")
        if not url:
            raise ScenarioError(f"scenario {sid}: source {s.get('label')!r} has no address")
        if not url.startswith("https://"):
            raise ScenarioError(f"scenario {sid}: source address {url} is not https")
        if not str(s.get("label") or "").strip():
            raise ScenarioError(f"scenario {sid}: source {url} has no label")
    if e["kind"] == "money_steps" and not (e.get("stops") and e.get("default_stop") in
                                           [s["key"] for s in e["stops"]]):
        raise ScenarioError(f"scenario {sid}: money_steps needs stops and a default_stop that is one of them")
    for h in e.get("hospitals") or []:
        if h["id"] not in doors:
            raise ScenarioError(f"scenario {sid}: {h['id']} is not an emergency room on the map")


def build(src_path=SRC):
    """(output dict, report). Raises ScenarioError."""
    src = json.loads(Path(src_path).read_text(encoding="utf-8"))
    doors = read_doors()
    master, amounts = read_master(), read_amounts()
    ranked, tracts = whatif.read_ranked(), whatif.read_tracts()
    out, report = [], []
    for e in src["scenarios"]:
        check_entry(e, doors)
        s = {k: v for k, v in e.items()}
        if e["kind"] == "named_list":
            s["hospitals"] = [hospital_row(doors[h["id"]], master, amounts, h.get("note")) for h in e["hospitals"]]
        elif e["kind"] == "status_list":
            s["hospitals"] = [hospital_row(p, master, amounts) for p in doors.values() if p.get("money") == e["status"]]
        else:
            s["hospitals"] = [hospital_row(p, master, amounts) for p in doors.values()]
        s["hospitals"].sort(key=lambda h: (h["name"], h["id"]))
        stops = [(st["key"], closed_at(s, st["key"])) for st in e["stops"]] if e["kind"] == "money_steps" \
            else [(None, closed_at(s))]
        sets = list(stops)
        if e["kind"] == "money_steps":  # the "also close the ones already losing money" button
            losing = [h["id"] for h in s["hospitals"] if already_below(h)]
            sets += [(f"{k} plus the ones already losing money", sorted(set(c) | set(losing))) for k, c in stops]
        for key, closed in sets:
            if not closed:
                continue
            res = whatif.what_if(ranked, tracts, closed)
            if res["out_tracts"]:
                raise ScenarioError(f"scenario {e['id']}, stop {key}: closing {len(closed)} emergency rooms runs the "
                                    f"list out for neighborhood {res['out_tracts'][0]} (and {len(res['out_tracts']) - 1} "
                                    f"more); raise CANDIDATES in pull_door_times.py and pull again")
        compared = sum(1 for h in s["hospitals"] if h["compared"])
        report.append({"id": e["id"], "kind": e["kind"], "hospitals": len(s["hospitals"]), "compared": compared,
                       "not_compared": len(s["hospitals"]) - compared})
        out.append(s)
    return {"built": datetime.date.today().isoformat(), "scenarios": out}, report


def closed_sets(src_path=SRC):
    """Every scenario's closed set at each of its stops, as lists of door ids (empty sets left out); for the tests."""
    data, _ = build(src_path)
    sets = []
    for s in data["scenarios"]:
        keys = [st["key"] for st in s["stops"]] if s["kind"] == "money_steps" else [None]
        sets += [c for c in (closed_at(s, k) for k in keys) if c]
    return sets


EMPTY_COLLECTION = '{"type":"FeatureCollection","features":[]}'


def write_empty_collection(folder):
    """whatif_empty.geojson beside scenarios.json: the empty FeatureCollection that config/layers.json (three what-if
    layers) and whatif.js load before a what-if fills them. No other feed makes it, and the page's data folder is not
    shipped, so a new state's build needs this one."""
    p = Path(folder) / "whatif_empty.geojson"
    p.write_bytes((EMPTY_COLLECTION + "\n").encode("utf-8"))
    return p


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(SRC))
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    try:
        data, report = build(a.src)
    except (OSError, ValueError, KeyError) as e:
        print(f"STOP: {e}")
        return 1
    Path(a.out).write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")
    write_empty_collection(Path(a.out).parent)
    steps = [f"{r['id']}: {r['compared']} hospitals compared, {r['not_compared']} not compared"
             for r in report if r["kind"] == "money_steps"]
    print(f"{len(report)} scenarios; " + "; ".join(steps) + "; no stop runs a list out")
    return 0


if __name__ == "__main__":
    sys.exit(main())
