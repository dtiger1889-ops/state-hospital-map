"""Which licensed hospital campuses run an emergency room.

    PY tools/federal_map/feeds/er_campuses.py            print the emergency room campuses and how each was found

No network. The places are the SC Department of Public Health's licensed hospitals, read as saved
(raw/sc-hospitals-2026-11-15/scdph_licensed_hospitals_arcgis.json, from
https://services5.arcgis.com/G4BLIH7rTQoIjCFv/arcgis/rest/services/Health_Facilities/FeatureServer/0): one campus per
license, at the state's own point. Medicare numbers (CCNs) are joined only to carry what Medicare alone has (beds,
money); a campus that shares another hospital's number is still its own emergency room.

The state list has no emergency department field, so a campus counts when it has general (not only psychiatric or
rehabilitation) beds in the state list and at least one public source says it runs an emergency department there:
  - state: the state list names it a trauma center (a trauma center has an emergency department);
  - medicare: it is the campus of a Medicare hospital that Care Compare says has emergency services
    (feeds/hospitals.py er_set, with its CCN rows in config/er_overrides.json);
  - osm: OpenStreetMap marks a hospital tagged emergency=yes within OSM_MAX_M metres, and this is the general campus
    nearest to it (raw/er-campuses-2026-11-29/osm_overpass_sc_hospitals_emergency.json, from
    https://overpass-api.de/api/interpreter);
  - own site: a license row in config/er_overrides.json with the hospital's own page, saved raw.
An override row with include false takes a campus out whatever the sources say. Freestanding emergency rooms are not
in the state's hospital list (it licenses them under the hospital; dph_permit_types_distinct.json in the same pull
folder lists every permit type) and are not shown.
"""
import json
import math
import re
import sys
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
from sc_data import paths  # noqa: E402

DPH = paths.HOSPITAL_RAW / "scdph_licensed_hospitals_arcgis.json"
DPH_URL = "https://services5.arcgis.com/G4BLIH7rTQoIjCFv/arcgis/rest/services/Health_Facilities/FeatureServer/0"
OSM = paths.RAW_ROOT / "er-campuses-2026-11-29" / "osm_overpass_sc_hospitals_emergency.json"
OSM_URL = "https://overpass-api.de/api/interpreter"
OSM_MAX_M = 300


class CampusError(ValueError):
    pass


def read_dph(path=DPH):
    """[{license, name, street, city, county, lon, lat, general_beds, trauma, licensee}] from the saved state layer."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    sr = data.get("spatialReference") or {}
    if 4326 not in (sr.get("wkid"), sr.get("latestWkid")):
        raise CampusError(f"the state list's points are not longitude/latitude (spatial reference {sr})")
    out, seen = [], set()
    for f in data["features"]:
        a = f["attributes"]
        lic = a["LICENSE_NBR"]
        if lic in seen:
            raise CampusError(f"license {lic} appears twice in the state list")
        seen.add(lic)
        g = f.get("geometry") or {}
        if g.get("x") is None or g.get("y") is None:
            raise CampusError(f"license {lic} has no point in the state list")
        # the point is the feature's geometry: the X and Y attributes are typed in and one (HTL-0739) is in state plane
        # feet, not degrees; the master CSV's coordinates were taken from the geometry too
        out.append({"license": lic, "name": a["LF_NAME"], "street": a.get("LF_STREET_ADDR1"),
                    "city": a.get("LF_STREET_CITY"), "county": a.get("LF_STREET_COUNTY"),
                    "lon": float(g["x"]), "lat": float(g["y"]),"general_beds": a.get("HSP_NBR_GENERAL_BEDS") or 0,
                    "trauma": a.get("HSP_TRAUMA_CENTER_IND") == "Y", "licensee": a.get("LE_NAME")})
    return out


def read_osm(path=OSM):
    """[{lon, lat, emergency, name, osm}] for each OSM hospital in the saved Overpass answer (ways and relations at
    their center)."""
    out = []
    for e in json.loads(Path(path).read_text(encoding="utf-8"))["elements"]:
        t = e.get("tags", {})
        if "hospital" not in (t.get("amenity"), t.get("healthcare")):
            continue
        lat = e.get("lat", e.get("center", {}).get("lat"))
        lon = e.get("lon", e.get("center", {}).get("lon"))
        if lat is None or lon is None:
            continue
        out.append({"lon": float(lon), "lat": float(lat), "emergency": t.get("emergency"), "name": t.get("name"),
                    "osm": f"{e['type']}/{e['id']}"})
    return out


def metres(a_lon, a_lat, b_lon, b_lat):
    x = math.radians(b_lon - a_lon) * math.cos(math.radians((a_lat + b_lat) / 2))
    y = math.radians(b_lat - a_lat)
    return 6_371_000 * math.hypot(x, y)


GENERIC = frozenset("""a an and at of the for in hospital hospitals health healthcare medical center centre centers
regional campus system network part affiliate saint st inc llc dba d b""".split())


def name_words(name):
    return {w for w in re.findall(r"[a-z0-9]+", (name or "").lower()) if len(w) >= 3 and w not in GENERIC}


def same_name(osm_name, dph_name):
    """True when the OSM name and the state's name share a word beyond the generic ones (hospital, medical, center...):
    an OSM point of one hospital that happens to sit nearer another licensed building names the wrong place."""
    return bool(name_words(osm_name) & name_words(dph_name))


def osm_marks(general, osm, explained=frozenset(), max_m=OSM_MAX_M):
    """{license: [osm feature]} for OSM hospitals tagged emergency=yes: each goes to the one general campus nearest
    to it, when that campus is within max_m metres. A feature within max_m of a campus in `explained` (licenses the
    state or Medicare already name) is that emergency room and marks no other campus: a long-term or specialty
    hospital inside a big hospital's grounds sits nearer to the big hospital's OSM point than the big hospital's own
    licensed point can."""
    out = {}
    known = [c for c in general if c["license"] in explained]
    for o in osm:
        if o["emergency"] != "yes" or not general:
            continue
        if any(metres(c["lon"], c["lat"], o["lon"], o["lat"]) <= max_m for c in known):
            continue
        d, c = min(((metres(c["lon"], c["lat"], o["lon"], o["lat"]), c) for c in general),
                   key=lambda t: (t[0], t[1]["license"]))
        if d <= max_m and same_name(o["name"], c["name"]):
            out.setdefault(c["license"], []).append(dict(o, metres=round(d)))
    return out


def campuses(dph, rows, cms_ers, overrides, osm):
    """(ER campuses, report). rows: the hospital loader rows (Medicare); cms_ers: feeds/hospitals.py er_set's CCNs.

    Each ER campus: the state row plus ccn (its own Medicare number, or None), id ("hospital:<ccn>" or
    "hospital:<license>") and evidence (the sources above that name it). Stops on a Medicare emergency room with no
    campus in the state list, on two Medicare rows naming one license, and on an override naming a license the state
    list does not hold."""
    by_lic = {}
    for r in rows:
        lic = r.get("dph_license_number")
        if lic:
            if lic in by_lic:
                raise CampusError(f"license {lic} is joined to two Medicare rows ({by_lic[lic]['ccn']}, {r['ccn']})")
            by_lic[lic] = r
    lics = {c["license"] for c in dph}
    for r in rows:
        if r["ccn"] in cms_ers and r.get("dph_license_number") not in lics:
            raise CampusError(f"Medicare emergency room {r['ccn']} has no campus in the state list")
    ov_in, ov_out = {}, set()
    for o in overrides:
        if "license" not in o:
            continue
        if o["license"] not in lics:
            raise CampusError(f"override names license {o['license']}, which is not in the state list")
        if o["include"]:
            ov_in[o["license"]] = o
        else:
            ov_out.add(o["license"])
    out_by_ccn = {o["ccn"] for o in overrides if "ccn" in o and not o["include"]}
    general = [c for c in dph if c["general_beds"] > 0]
    explained = {c["license"] for c in general
                 if c["trauma"] or (by_lic.get(c["license"]) or {}).get("ccn") in cms_ers}
    marks = osm_marks(general, osm, explained)
    ers, dropped = [], []
    for c in general:
        r = by_lic.get(c["license"])
        ccn = r["ccn"] if r else None
        ev = []
        if c["trauma"]:
            ev.append("state")
        if ccn in cms_ers:
            ev.append("medicare")
        if c["license"] in marks:
            ev.append("osm")
        if c["license"] in ov_in:
            ev.append("own site")
        if not ev:
            continue
        if c["license"] in ov_out or ccn in out_by_ccn:
            dropped.append(c["license"])
            continue
        ers.append(dict(c, ccn=ccn, id=f"hospital:{ccn or c['license']}", evidence=ev,
                        osm=[m["osm"] for m in marks.get(c["license"], [])]))
    lost = [r["ccn"] for r in rows if r["ccn"] in cms_ers and r["ccn"] not in {e["ccn"] for e in ers}]
    if lost:
        raise CampusError(f"Medicare emergency rooms whose campus has no general beds in the state list: {lost}")
    report = {"licensed": len(dph), "general": len(general), "er": len(ers),
              "shared_number": sum(1 for e in ers if e["ccn"] is None), "taken_out_by_override": dropped,
              "by_evidence": {k: sum(1 for e in ers if k in e["evidence"]) for k in ("state", "medicare", "osm", "own site")}}
    return ers, report


TRACT_LOOKUP = paths.HOSPITAL_RAW / "census_tract_lookup_scdph_points.json"


def read_tracts(path=TRACT_LOOKUP):
    """{license: 2020 census tract} from the saved Census geocoder answers for each state point."""
    out = {}
    for lic, ans in json.loads(Path(path).read_text(encoding="utf-8")).items():
        t = ((ans.get("result") or {}).get("geographies") or {}).get("Census Tracts") or []
        if len(t) == 1:
            out[lic] = t[0]["GEOID"]
    return out


def add_tracts(ers, tracts):
    """Each campus gets key (its Medicare number, or its license when it shares one: the door-time and tract-table
    key) and tract (the census tract its state point lies in). Stops on a campus with no tract."""
    for e in ers:
        if e["license"] not in tracts:
            raise CampusError(f"campus {e['license']} has no census tract in {TRACT_LOOKUP.name}")
        e["tract"] = tracts[e["license"]]
        e["key"] = e["ccn"] or e["license"]
    return ers


def doors(ers):
    """{key: (lon, lat)} the drive-time destination of each emergency room: its licensed point."""
    return {e["key"]: (e["lon"], e["lat"]) for e in ers}


def load(rows=None):
    """(ER campuses with key and tract, report) from the saved files and config/er_overrides.json."""
    from sc_data import hospitals as loader
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import hospitals as hosp_feed
    rows = loader.load() if rows is None else rows
    ov = hosp_feed.load_overrides()
    cms, _ = hosp_feed.er_set(rows, ov)
    ers, rep = campuses(read_dph(), rows, cms, ov, read_osm())
    return add_tracts(ers, read_tracts()), rep


def main():
    ers, rep = load()
    for e in sorted(ers, key=lambda e: (e["city"], e["name"])):
        print(f"{e['id']:<20} {e['name'][:48]:<48} {e['city']:<20} {', '.join(e['evidence'])}")
    print(json.dumps(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
