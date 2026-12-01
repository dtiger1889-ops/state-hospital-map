"""Hospital files for the map.

    PY tools/federal_map/feeds/hospitals.py --er-set     which hospitals have a public emergency room
    PY tools/federal_map/feeds/hospitals.py              write the hospital files

No network. Reads the hospital loader, config/er_overrides.json, page/data/tracts.geojson,
page/data/districts.geojson, the Sankey's hospital ids and the saved pulls under
raw/sc-hospital-access-2026-11/.
"""
import json
import re
import sys
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from sc_data import hospitals as loader  # noqa: E402
from sc_data import paths, state  # noqa: E402

FM =Path(__file__).resolve().parents[1]
OVERRIDES = FM / "config" / "er_overrides.json"
PAGE_DATA = FM / "page" / "data"
# Medicare's facility-name field stops at 50 characters; config/display_names.json names the cut ones in full.
DISPLAY_NAMES = FM / "config" / "display_names.json"
RAW = paths.ACCESS_RAW
GENERAL = ("Short-term acute care", "Critical access")
MAX_KM_OUTSIDE = 5.0
SOURCE_NAME = "CMS Hospital Provider Cost Report"
SOURCE_URL = "https://data.cms.gov/provider-compliance/cost-reports/hospital-provider-cost-report"
STATE_NAME = state.NEIGHBOR_NAMES  # {postal code: name} of the neighbor states (config/state.json)


class StopError(ValueError):
    pass


# ---------------------------------------------------------------- which hospitals have an emergency room

def er_set(rows, overrides):
    """Return (set of CCNs with a public emergency room, report dict).

    Start: general or critical access rows with emergency_services "Yes". Then each override adds
    (include true) or removes (include false) its CCN. An override naming a CCN not in rows stops.
    """
    by = {r["ccn"]: r for r in rows}
    base = {r["ccn"] for r in rows
            if r.get("facility_type") in GENERAL and r.get("emergency_services") == "Yes"}
    ers = set(base)
    added = 0
    for o in overrides:
        if "ccn" not in o:  # a license row names a campus; feeds/er_campuses.py reads it
            continue
        if o["ccn"] not in by:
            raise StopError(f"override names CCN {o['ccn']}, which is not in the hospital loader")
        if o["include"]:
            if o["ccn"] not in ers:
                added += 1
            ers.add(o["ccn"])
        else:
            ers.discard(o["ccn"])
    va = sum(1 for r in rows if (r.get("facility_type") or "").startswith("Federal")
             and r.get("emergency_services") == "Yes")
    psy = sum(1 for r in rows if r.get("facility_type") == "Psychiatric"
              and r.get("emergency_services") == "Yes")
    return ers, {"cms": len(base), "overrides_added": added, "va": va, "psychiatric": psy}


def load_overrides(path=None):
    return json.loads(Path(path or OVERRIDES).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the money value of each hospital

def money_of(r):
    """money value for a loader row: no report, then the loss flag, then the net-income test; any other combination
    stops."""
    if not r.get("has_cost_report"):
        return "no_report"
    flag = r.get("negative_net_income_both_years")
    prior = r.get("prior_fy_end")
    if flag is None and not prior:
        return "one_year_only"
    if flag == "yes":
        return "lost_two_years"
    if flag == "no":
        return "not_lost_two_years"
    raise StopError(f"hospital {r['ccn']}: two-year flag {flag!r} with prior_fy_end {prior!r} is not a known combination")


def designations_of(r):
    out = []
    if (r.get("critical_access") or "").startswith("yes"):
        out.append("cah")
    if r.get("sole_community_hospital") == "yes":
        out.append("sch")
    if r.get("medicare_dependent_hospital_fy2025") == "yes":
        out.append("mdh")
    if r.get("rural_referral_center") == "yes":
        out.append("rrc")
    return out


def cd_of(ccn, lon, lat, polys):
    """District number for a point; nearest polygon when in none; stops when over 5 km away.

    Returns (cd, nearest_note) where nearest_note is None or a message for the report.
    """
    from shapely.geometry import Point
    pt = Point(lon, lat)
    for cd, geom in polys:
        if geom.contains(pt):
            return cd, None
    cd, geom = min(polys, key=lambda p: p[1].distance(pt))
    km = geom.distance(pt) * 111.0  # degrees to km; the 5 km rule needs no finer figure
    if km > MAX_KM_OUTSIDE:
        raise StopError(f"hospital {ccn}: point is {km:.1f} km outside every district")
    return cd, f"{ccn}: point in no district polygon, took nearest (district {cd}, {km:.2f} km)"


def reliance(tracts, hid):
    """Reliance and closure numbers for hospital id `hid` over the tract table (property dicts)."""
    mine = [t for t in tracts if t["n1"] == hid]
    people = sum(t["pop"] for t in mine)
    pushed = sum(t["pop"] for t in mine
                 if t["m1"] is not None and t["m1"] <= 30 and (t["m2"] is None or t["m2"] > 30))
    no_other = sum(t["pop"] for t in mine if t["n2"] is None)
    both = [t for t in mine if t["m2"] is not None]
    wpop = sum(t["pop"] for t in both)
    added = round(sum(t["pop"] * (t["m2"] - t["m1"]) for t in both) / wpop, 1) if wpop else None
    far = max((t["m2"] for t in both), default=None)
    return {"people": people, "pushed": pushed, "no_other": no_other, "added_min": added, "far_min": far}


def build_hospital_features(rows, ers, tracts, polys, sankey_ids, beds=None):
    """(features, report) for the loader rows. Rows without coordinates are listed, not drawn.
    beds: {ccn: (staffed_beds, occupancy_avg)} from feeds/beds.py; missing -> both null."""
    pretty = _pretty()
    shown = {o["ccn"]: o["name"] for o in json.loads(DISPLAY_NAMES.read_text(encoding="utf-8"))}
    beds = beds or {}
    feats, not_drawn, notes = [], [], []
    stats = {}
    for r in rows:
        if r.get("latitude") is None or r.get("longitude") is None:
            not_drawn.append({"ccn": r["ccn"], "name": r.get("name"),
                              "reason": "not drawn: no coordinates in the source file"})
            continue
        hid = r["id"]
        er = r["ccn"] in ers
        cd, note = cd_of(r["ccn"], r["longitude"], r["latitude"], polys)
        if note:
            notes.append(note)
        money = money_of(r)
        rel = reliance(tracts, hid) if er else None
        stats[hid] = rel
        county = (r.get("county") or "")
        county = re.sub(r"\s+County$", "", county) or None
        fy = r.get("fy_end")
        props = {
            "id": hid, "ccn": r["ccn"], "name": shown.get(r["ccn"]) or pretty(r["name"]), "city": (r.get("city") or "").title(),
            "county": county, "county_fips": r.get("county_fips"), "cd": cd,
            "facility_type": r.get("facility_type"), "er": er, "money": money,
            "fy_end": fy, "prior_fy_end": r.get("prior_fy_end"),
            "operating_margin": r.get("operating_margin"), "total_margin": r.get("total_margin"),
            "medicare_days_share": _round(r.get("medicare_days_share")),
            "medicaid_days_share": _round(r.get("medicaid_days_share")),
            "designations": designations_of(r),
            "relies_pop": rel["people"] if rel else None,
            "closure_pushed_pop": rel["pushed"] if rel else None,
            "closure_no_other_pop": rel["no_other"] if rel else None,
            "closure_added_min": rel["added_min"] if rel else None,
            "closure_far_tract_min": rel["far_min"] if rel else None,
            "in_sankey": hid in sankey_ids,
            "source_name": SOURCE_NAME, "source_url": SOURCE_URL,
            "data_year": int(fy[:4]) if fy else None,
            "staffed_beds": beds.get(r["ccn"], (None, None))[0],
            "occupancy_avg": beds.get(r["ccn"], (None, None))[1],
        }
        feats.append({"type": "Feature", "properties": props,
                      "geometry": {"type": "Point", "coordinates": [r["longitude"], r["latitude"]]}})
    return feats, {"not_drawn": not_drawn, "district_notes": notes, "stats": stats}


DPH_SOURCE_NAME = "SC Department of Public Health, licensed hospitals"
DPH_SOURCE_URL = "https://dph.sc.gov/public/data-maps-reports/find-health-facility"


def campus_features(campuses, tracts, polys, pretty=None):
    """One emergency room feature per campus that shares another hospital's Medicare number (feeds/er_campuses.py):
    the state's name and point, no money or beds (those sit in the other hospital's report)."""
    pretty = pretty or _pretty()
    feats, notes = [], []
    for c in campuses:
        if c["ccn"]:
            continue
        cd, note = cd_of(c["license"], c["lon"], c["lat"], polys)
        if note:
            notes.append(note)
        rel = reliance(tracts, c["id"])
        props = {
            "id": c["id"], "ccn": None, "license": c["license"], "name": pretty(c["name"]),
            "city": (c.get("city") or "").title(), "county": c.get("county"), "county_fips": c["tract"][:5], "cd": cd,
            "facility_type": "Hospital campus", "er": True, "money": "shared_number", "licensee": pretty(c["licensee"]),
            "fy_end": None, "prior_fy_end": None, "operating_margin": None, "total_margin": None,
            "medicare_days_share": None, "medicaid_days_share": None, "designations": [],
            "relies_pop": rel["people"], "closure_pushed_pop": rel["pushed"], "closure_no_other_pop": rel["no_other"],
            "closure_added_min": rel["added_min"], "closure_far_tract_min": rel["far_min"], "in_sankey": False,
            "source_name": DPH_SOURCE_NAME, "source_url": DPH_SOURCE_URL, "data_year": None,
            "staffed_beds": None, "occupancy_avg": None, "er_evidence": c["evidence"],
        }
        feats.append({"type": "Feature", "properties": props,
                      "geometry": {"type": "Point", "coordinates": [c["lon"], c["lat"]]}})
    return feats, notes


def add_trauma(feats, campuses, levels):
    """Each feature gets trauma_level and trauma_pediatric ("I".."IV" or None) from feeds/trauma.py levels
    ({license: {adult, pediatric}}): a Medicare row through its campus's license, a shared-number campus through its
    own. Only the state's published list counts (feeds/trauma.py docstring); a campus it does not name gets None."""
    lic_of = {c["ccn"]: c["license"] for c in campuses if c["ccn"]}
    for f in feats:
        p = f["properties"]
        lic = p.get("license") or lic_of.get(p.get("ccn"))
        v = levels.get(lic) if p.get("er") else None
        p["trauma_level"] = v["adult"] if v else None
        p["trauma_pediatric"] = v["pediatric"] if v else None
    return feats


def _round(v):
    return None if v is None else round(v, 4)


def _pretty():
    from sc_data.names import pretty
    return pretty


def border_features(tracts, border_info, listed=None):
    """One point per border hospital that is n1 or n2 of at least one tract, plus every border door in `listed` (the
    doors of the what-if lists, feeds/ranked.py). border_info: id -> dict. `drawn` is true for the n1 or n2 ones: the
    map layer shows only those. A listed door with no entry in border_info stops the build with its key."""
    used = set()
    for t in tracts:
        for k in ("n1", "n2"):
            if t[k] in border_info:
                used.add(t[k])
    keep = set(used)
    for hid in (listed or ()):
        if hid in border_info:
            keep.add(hid)
    feats = []
    for hid in sorted(keep):
        b = border_info[hid]
        feats.append({"type": "Feature",
                      "properties": {"id": hid, "name": b["name"], "city": b["city"], "state": b["state"],
                                     "drawn": hid in used},
                      "geometry": {"type": "Point", "coordinates": [b["lon"], b["lat"]]}})
    return feats


def read_border_info():
    """{hospital id: {name, city, state, lon, lat}} from the saved CMS NC/GA files and the geocoder answer."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import access
    pretty = _pretty()
    cms = {}
    for st in state.NEIGHBORS:
        data = json.loads((RAW / f"cms_hospital_general_information_{st}.json").read_text(encoding="utf-8"))
        for r in data["results"]:
            cms[r["facility_id"]] = r
    out = {}
    for m in access.read_border_matched(RAW / "border_er_geocoded.csv"):
        r = cms[m["ccn"]]
        out[f"hospital:{m['ccn']}"] = {"name": pretty(r["facility_name"]), "city": r["citytown"].title(),
                                       "state": r["state"], "lon": m["lon"], "lat": m["lat"]}
    return out


# The page's "Used for" words for the research source rows: the research file (SOURCES.md) lists its own column names
# there; the page says the same things in plain words.
RESEARCH_USED_FOR = {
    "1": "each hospital's report years, patient income, costs, profit or loss and margins, other income, the share of "
         "patient days paid by Medicare and by Medicaid, charity care, unpaid bills and bad debt, beds, rural or urban "
         "status, its share of low-income patients, and its hospital type when no other list gives one",
    "2": "each hospital's name, address, county, hospital type, owner, whether it has emergency services, and which "
         "hospitals are federal",
    "5": "the full list of hospitals, their type, street address, city, ZIP code, county, certified beds, rural or urban "
         "status, critical access status, and the list of hospitals whose Medicare record ended (some folded into "
         "another hospital's number)",
    "7": "sole community hospital and rural referral center status (Medicare provider types 16/17 and 7/17), Medicare-dependent hospital status (2025), the low-volume "
         "payment add-on (2025 and 2026), the extra Medicare pay for serving many low-income patients and the share "
         "it is based on (2026), rural or urban status for Medicare pay, and city hospitals Medicare treats as rural (section 401)",
    "10": "each hospital's location, license holder, licensed beds, state trauma level and license number, and a check "
          "that no licensed hospital is missing",
}


def read_sources():
    """Rows for sources.json, from the access pulls and rows 1, 2, 5, 7, 8 of the hospital research."""
    rows = [
        {"title": f"2020 Census tract centers of population, {state.NAME}", "publisher": "U.S. Census Bureau",
         "url": state.CENPOP_URL,
         "data_date": "2020 census", "used_for": "where people live (people counted at each neighborhood's center)"},
        {"title": "Hospital General Information, " + " and ".join(state.NEIGHBOR_NAMES.values()), "publisher": "CMS Care Compare",
         "url": "https://data.cms.gov/provider-data/dataset/xubh-q36u", "data_date": "pulled 2026-11-28",
         "used_for": "emergency rooms just across the state line"},
        {"title": "Census Geocoder, batch addresses", "publisher": "U.S. Census Bureau",
         "url": "https://geocoding.geo.census.gov/geocoder/", "data_date": "current benchmark, 2026-11-28",
         "used_for": "placing border hospitals and, in the page, your address"},
        {"title": "OpenTimes: car travel times between census tracts", "publisher": "OpenTimes (Dan Snow)",
         "url": "https://opentimes.org/about/", "data_date": "2024 road network (OpenStreetMap), calculated with OSRM",
         "used_for": "picking the 8 nearest emergency rooms to each neighborhood; the minutes shown come from the "
                     "door-to-door routes below"},
        {"title": f"TIGERweb census tracts, {state.NAME}", "publisher": "U.S. Census Bureau",
         "url": "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Tracts_Blocks/MapServer/0",
         "data_date": "2020 census tracts, pulled 2026-11-29",
         "used_for": "the neighborhood shapes of the what-if view, and the state's outline for the shading"},
        {"title": f"Main roads of {state.NAME} and its neighbors (OpenStreetMap highways, motorway to tertiary)",
         "publisher": "OpenStreetMap contributors, through the Overpass API", "url": "https://overpass-api.de/api/interpreter",
         "data_date": "pulled 2026-11-29",
         "used_for": "the shading: shortest paths along the main roads from every emergency room at OSRM's car speeds, the "
                     "drive to the nearest one in 3-minute steps, by car, without traffic"},
    ]
    rows.append({"title": "Hospitals tagged with an emergency room (emergency=yes)", "publisher": "OpenStreetMap contributors",
                 "url": "https://overpass-api.de/api/interpreter", "data_date": "Overpass API answer, 2026-11-29",
                 "used_for": "which hospital campuses that share another hospital's Medicare number run an emergency room"})
    rows.append({"title": "Drive times to the emergency room's door (OSRM car routes on OpenStreetMap)",
                 "publisher": "FOSSGIS e.V. (routing.openstreetmap.de)", "url": "https://routing.openstreetmap.de/about.html",
                 "data_date": "pulled 2026-11-29", "used_for": "drive times without traffic, to each emergency room's door"})
    rows.append({"title": "SC Trauma System: South Carolina trauma centers by level of designation",
                 "publisher": "SC Department of Public Health", "url": "https://dph.sc.gov/professionals/healthcare-quality/ems-and-trauma/sc-trauma-system",
                 "data_date": "page updated Oct. 29, 2026, pulled 2026-11-29",
                 "used_for": "each emergency room's trauma center level, and how a trauma center differs from an emergency room"})
    rows.append({"title": "Understanding ACS trauma center verification (Levels I-III); Level IV trauma center standards",
                 "publisher": "American College of Surgeons",
                 "url": "https://www.facs.org/quality-programs/trauma/quality/verification-review-and-consultation-program/about-vrc/",
                 "data_date": "pulled 2026-11-29",
                 "used_for": "what each trauma level means (the state's page points here for descriptions)"})
    text = (paths.HOSPITAL_RAW / "SOURCES.md").read_text(encoding="utf-8")
    want = {"1", "2", "5", "7", "8", "10"}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 6 and cells[0] in want:
            m = re.search(r"https?://[^\s)]+", cells[3])
            rows.append({"title": cells[1], "publisher": cells[2], "url": m.group(0) if m else cells[3],
                         "data_date": cells[4], "used_for": RESEARCH_USED_FOR.get(cells[0], cells[5])})
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import places  # the town / ZIP list the address search uses (feeds/places.py)
    rows.append(places.SOURCE)
    rows.extend(WHATIF_SOURCES)
    return rows


# "What if hospitals closed?": the law, the proposed rule, the senators' letter and
# the Hospital Association paper behind its scenarios; raw copies in raw/closure-scenarios-2026-11-29/
WHATIF_SOURCES = [
    {"title": "Public Law 119-21, section 71116 (state directed payments)", "publisher": "U.S. Congress, through govinfo.gov",
     "url": "https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm", "data_date": "signed July 4, 2025",
     "used_for": "the limit on extra Medicaid payments and its yearly cut, in the budget-law what-if"},
    {"title": "Medicaid managed care state directed payments, proposed rule CMS-2449-P",
     "publisher": "Centers for Medicare & Medicaid Services, Federal Register",
     "url": "https://www.federalregister.gov/documents/2026/05/22/2026-10292/medicaid-program-medicaid-managed-care-state-directed-payments-and-medicaid-fee-for-service-targeted",
     "data_date": "published May 22, 2026 (proposed, not final)",
     "used_for": "how the cut comes down 10 percentage points a year, in the budget-law what-if"},
    {"title": "Senators' letter on rural hospitals, with the University of North Carolina Sheps Center list",
     "publisher": "Senators Markey, Wyden, Merkley and Schumer", "url": "https://www.markey.senate.gov/imo/media/doc/letter_on_rural_hospitals.pdf",
     "data_date": "June 12, 2025", "used_for": "the five South Carolina hospitals named at risk, in that what-if"},
    {"title": "One-page position paper on the 2025 budget law", "publisher": "South Carolina Hospital Association",
     "url": "https://scha.org/wp-content/uploads/2026/01/OBBB_1pager.pdf", "data_date": "January 2026",
     "used_for": "the state's yearly step and full cut in dollars, in the budget-law what-if"},
]


def read_districts():
    from shapely.geometry import shape
    d = json.loads((PAGE_DATA / "districts.geojson").read_text(encoding="utf-8"))
    return [(f["properties"]["cd"], shape(f["geometry"])) for f in d["features"]]


def read_tract_props():
    d = json.loads((PAGE_DATA / "tracts.geojson").read_text(encoding="utf-8"))
    return [f["properties"] for f in d["features"]]


def read_sankey_ids():
    """The hospitals the funding chart shows (each card links to it). No funding chart built: none."""
    flows = FM.parent / "funding_sankey" / "page" / "data" / "hospital_flows.json"
    if not flows.is_file():
        return set()
    d = json.loads(flows.read_text(encoding="utf-8"))
    return {n["id"] for n in d["nodes"] if str(n["id"]).startswith("hospital:")}


def dump(path, obj):
    Path(path).write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    rows = loader.load()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import er_campuses
    try:
        cms_ers, rep = er_set(rows, load_overrides())
        campuses, crep = er_campuses.load(rows)
        ers = {c["ccn"] for c in campuses if c["ccn"]}
        if "--er-set" in argv:
            print(f"ER campuses: {crep['er']} of {crep['licensed']} licensed hospitals ({crep['general']} with general "
                  f"beds); {crep['shared_number']} share another hospital's Medicare number; named by: "
                  + ", ".join(f"{k} {v}" for k, v in crep["by_evidence"].items())
                  + f"; Medicare's own list (CMS {rep['cms']} + {rep['overrides_added']} overrides) = {len(cms_ers)}; "
                  f"excluded: {rep['va']} VA, {rep['psychiatric']} psychiatric")
            return 0
        tracts = read_tract_props()
        import beds as beds_feed
        bed_map = beds_feed.for_rows(rows)
        polys = read_districts()
        feats, hrep = build_hospital_features(rows, ers, tracts, polys, read_sankey_ids(), bed_map)
        ev = {c["ccn"]: c["evidence"] for c in campuses if c["ccn"]}
        for f in feats:
            f["properties"]["er_evidence"] = ev.get(f["properties"]["ccn"], [])
        cfeats, cnotes = campus_features(campuses, tracts, polys)
        feats += cfeats
        import trauma
        add_trauma(feats, campuses, trauma.load(campuses))
        hrep["district_notes"] += cnotes
        for f in cfeats:
            hrep["stats"][f["properties"]["id"]] = reliance(tracts, f["properties"]["id"])
        border_info = read_border_info()
        import access
        listed = {f"hospital:{k}" for d in access.read_door_times(access.DOOR_TIMES).values() for k in d}
        sc_doors = {f["properties"]["id"] for f in feats if f["properties"]["er"]}
        for d in sorted(listed):
            if d not in sc_doors and d not in border_info:
                raise StopError(f"door {d} is in the what-if lists but has no name in the hospital or border files")
        bfeats = border_features(tracts, border_info, listed)
    except (StopError, ValueError) as e:
        print(f"STOP: {e}")
        return 1
    fc = lambda f: {"type": "FeatureCollection", "features": f}  # noqa: E731
    dump(PAGE_DATA / "hospitals.geojson", fc(feats))
    dump(PAGE_DATA / "border_hospitals.geojson", fc(bfeats))
    dump(PAGE_DATA / "sources.json", read_sources())

    er_feats = [f["properties"] for f in feats if f["properties"]["er"]]
    n_er, n_other = len(er_feats), len(feats) - len(er_feats)
    money = {k: sum(1 for p in er_feats if p["money"] == k)
             for k in ("lost_two_years", "not_lost_two_years", "one_year_only", "no_report")}
    none_rely = sum(1 for p in er_feats if p["relies_pop"] == 0)
    sc_sum = sum(p["relies_pop"] for p in er_feats)
    border_sum = sum(reliance(tracts, hid)["people"] for hid in border_info)
    routed = sum(t["pop"] for t in tracts if t["n1"])
    border_used = sum(1 for f in bfeats if f["properties"]["drawn"])
    report = {"hospitals_in": len(rows), "er": n_er, "other": n_other,
              "not_drawn": hrep["not_drawn"], "district_notes": hrep["district_notes"],
              "border_er_shown": border_used, "er_money": money, "er_relied_on_by_no_one": none_rely,
              "relies_pop_sum_sc": sc_sum, "relies_pop_sum_border": border_sum, "routed_people": routed,
              "er_override_count": rep["overrides_added"]}
    (RAW / "hospitals_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"hospitals in {len(rows)}: ER {n_er}, other {n_other}, not drawn {len(hrep['not_drawn'])}; "
          f"border ER shown {border_used}; ER money: lost two years {money['lost_two_years']}, "
          f"not lost {money['not_lost_two_years']}, one year only {money['one_year_only']}, "
          f"no report {money['no_report']}; ER relied on by no one {none_rely}; "
          f"relies_pop sum {sc_sum:,} + border {border_sum:,} = {routed:,}")
    with_occ = [p for p in er_feats if p["occupancy_avg"] is not None]
    self_r = next((p for p in er_feats if p["ccn"] == "420071"), {})
    occ = self_r.get("occupancy_avg")
    print(f"beds: {len(with_occ)} of {n_er} ER hospitals with staffed_beds and occupancy; Self Regional occupancy "
          + (f"{occ * 100:.1f}%" if occ is not None else "none"))
    return 0 if sc_sum + border_sum == routed else 1


if __name__ == "__main__":
    sys.exit(main())
