"""The emergency room list is the state's licensed campuses (feeds/er_campuses.py), held to an outside answer key: the
map truth review's 10 missing hospital emergency rooms (each confirmed
on the hospital system's own page, raw/map-truth-review-2026-11-29/SOURCES.md), and its router's
nearest emergency room for Orangeburg city hall."""
import json
import sys
from pathlib import Path

import pytest

FM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FM / "feeds"))
sys.path.insert(0, str(FM.parents[0]))
import er_campuses as E  # noqa: E402
import hospitals as H  # noqa: E402
from sc_data import hospitals as loader  # noqa: E402

ROOT = FM.parents[1]
REVIEW = ROOT / "audits" / "map-truth-review-2026-11-29.md"
REVIEW_RAW = E.paths.RAW_ROOT / "map-truth-review-2026-11-29"
DATA = FM / "page" / "data"

# The review's 10 (name as the review writes it, the state license, the town, the county's FIPS code).
MISSING_10 = [
    ("MUSC Health Orangeburg", "HTL-0971", "Orangeburg", "45075"),
    ("Summerville Medical Center", "HTL-0780", "Summerville", "45035"),
    ("McLeod Health Seacoast", "HTL-0910", "Little River", "45051"),
    ("McLeod Health Carolina Forest", "HTL-0976", "Myrtle Beach", "45051"),
    ("Piedmont Medical Center Fort Mill", "HTL-0957", "Fort Mill", "45091"),
    ("MUSC Health Columbia Medical Center Northeast", "HTL-0965", "Columbia", "45079"),
    ("Spartanburg Medical Center Mary Black Campus", "HTL-0946", "Spartanburg", "45083"),
    ("Bon Secours St. Francis Eastside", "HTL-0793", "Greenville", "45045"),
    ("Prisma Health Baptist Parkridge", "HTL-0913", "Columbia", "45079"),
    ("Prisma Health Baptist Easley", "HTL-0945", "Easley", "45077"),
]

# Licensed hospitals with no emergency department of their own: rehabilitation, psychiatric, a long-term hospital
# inside a big hospital's grounds, a women's pavilion beside its main hospital, a prison infirmary.
NOT_ER = {
    "HTL-0504": "Encompass Health Rehabilitation Hospital of Columbia (rehabilitation beds only)",
    "HTL-0515": "G. Werber Bryan Psychiatric Hospital (psychiatric beds only)",
    "HTL-0972": "Live Oak Mental Health, a Trident campus sharing its Medicare number (psychiatric)",
    "HTL-0882": "Regency Hospital Upstate, long-term care, nearer to AnMed's OpenStreetMap point than AnMed is",
    "HTL-0824": "Regency Hospital of Florence, long-term care inside MUSC Florence's grounds",
    "HTL-0950": "MUSC Health Florence Women's Pavilion, beside MUSC Florence's emergency room",
    "HTL-0385": "Kirkland Correctional Institution infirmary",
}


@pytest.fixture(scope="module")
def page_hospitals():
    return {f["properties"]["id"]: f for f in json.loads((DATA / "hospitals.geojson").read_text(encoding="utf-8"))["features"]}


@pytest.mark.skipif(not REVIEW.exists(), reason="the review's write-up is not shipped; the answer key below is its list")
def test_answer_key_is_the_reviews():
    text = REVIEW.read_text(encoding="utf-8")
    for short in ("Orangeburg", "Summerville", "Seacoast", "Carolina Forest", "Fort Mill", "Northeast", "Mary Black",
                  "Eastside", "Parkridge", "Easley"):
        assert short in text, short


@pytest.mark.parametrize("name,lic,town,county", MISSING_10)
def test_review_missing_er_is_on_the_map_in_its_town(page_hospitals, name, lic, town, county):
    f = page_hospitals.get(f"hospital:{lic}")
    assert f is not None, f"{name} has no dot"
    p = f["properties"]
    assert p["er"] is True and p["city"] == town and p["county_fips"] == county, (name, p["city"], p["county_fips"])


@pytest.mark.parametrize("lic", sorted(NOT_ER))
def test_licensed_hospital_without_an_emergency_room_is_left_out(page_hospitals, lic):
    ers, _ = E.load()
    assert lic not in {e["license"] for e in ers}, NOT_ER[lic]
    assert f"hospital:{lic}" not in page_hospitals


def test_negative_medicare_numbers_alone_miss_orangeburg():
    """The old list (one emergency room per Medicare number) has no Orangeburg campus: the case these tests guard."""
    rows = loader.load()
    old, _ = H.er_set(rows, H.load_overrides())
    old_lics = {r.get("dph_license_number") for r in rows if r["ccn"] in old}
    assert "HTL-0971" not in old_lics
    assert len([1 for _, lic, _, _ in MISSING_10 if lic in old_lics]) == 0


def test_orangeburg_city_hall_nearest_is_musc_orangeburg():
    """The review routed Orangeburg city hall (its tract 45075011300) to MUSC Health Orangeburg, 7.8 minutes; the map
    said Lexington Medical Center, about 50."""
    key = next(r for r in json.loads((REVIEW_RAW / "derived_compare.json").read_text(encoding="utf-8"))
               if r["id"] == "test:orangeburg_cityhall")
    assert key["all_n1"] == "campus:musc_orangeburg" and key["all_m1"] < 10
    t = next(f["properties"] for f in json.loads((DATA / "tracts.geojson").read_text(encoding="utf-8"))["features"]
             if f["properties"]["geoid"] == key["tract"])
    assert t["n1"] == "hospital:HTL-0971" and t["m1"] < 10, t


def test_every_review_campus_with_a_nearer_campus_is_named_nearest():
    """Every review row whose router nearest is one of the 10 campuses (25 rows, places and tracts) gets that campus
    as its nearest in the tract table, or one the review's router puts within 2 minutes of it."""
    rows = json.loads((REVIEW_RAW / "derived_compare.json").read_text(encoding="utf-8"))
    tracts = {f["properties"]["geoid"]: f["properties"]
              for f in json.loads((DATA / "tracts.geojson").read_text(encoding="utf-8"))["features"]}
    dests = {d["id"]: d for d in json.loads((REVIEW_RAW / "osrm_inputs.json").read_text(encoding="utf-8"))["destinations"]}
    ers, _ = E.load()
    to_map = {}
    for cid, d in dests.items():
        if cid.startswith("campus:"):
            to_map[cid] = next(e["id"] for e in ers if E.metres(e["lon"], e["lat"], d["lon"], d["lat"]) <= 500)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_shading import ROUTER  # the review router's minutes from each panel tract to its 81 doors, campus ids mapped
    hits = [r for r in rows if r["all_n1"].startswith("campus:") and r["id"].startswith("tract:")]
    assert len(hits) == 23
    wrong = [(r["id"], r["all_n1"], tracts[r["tract"]]["n1"]) for r in hits
             if tracts[r["tract"]]["n1"] != to_map[r["all_n1"]]
             and ROUTER[r["tract"]].get(tracts[r["tract"]]["n1"], 1e9) - r["all_m1"] > 2.0]
    assert wrong == []


def test_negative_old_tract_table_misses_the_campuses():
    """The same check on the tract table the map shipped before this rebuild (git HEAD~ of tracts.geojson is not read:
    the review's own map_n1 column is that table) fails for every campus row."""
    rows = json.loads((REVIEW_RAW / "derived_compare.json").read_text(encoding="utf-8"))
    hits = [r for r in rows if r["all_n1"].startswith("campus:") and r["id"].startswith("tract:")]
    assert all(r["map_n1"] and not r["map_n1"].startswith("campus:") for r in hits)


# ---- the rules, on made-up campuses ----
def campus(lic, lon=-81.0, lat=34.0, beds=50, trauma=False, name="TEST HOSPITAL"):
    return {"license": lic, "name": name, "street": "", "city": "TOWN", "county": "Richland", "lon": lon, "lat": lat,
            "general_beds": beds, "trauma": trauma, "licensee": "OWNER"}


def osm(lon, lat, name, emergency="yes"):
    return {"lon": lon, "lat": lat, "emergency": emergency, "name": name, "osm": "node/1"}


def test_rule_osm_tag_counts_only_under_the_campus_name():
    dph = [campus("HTL-1", name="RIVERSIDE GENERAL"), campus("HTL-2", lon=-81.001, name="REGENCY LONG TERM")]
    marks = E.osm_marks(dph, [osm(-81.001, 34.0, "Riverside General Hospital")])
    assert marks == {} or "HTL-2" not in marks  # nearest is HTL-2, but the name is HTL-1's
    ers, _ = E.campuses(dph, [], set(), [], [osm(-81.0, 34.0, "Riverside General Hospital")])
    assert [e["license"] for e in ers] == ["HTL-1"]


def test_rule_trauma_center_counts_and_no_beds_does_not():
    ers, _ = E.campuses([campus("HTL-1", trauma=True), campus("HTL-2", beds=0, trauma=True)], [], set(), [], [])
    assert [e["license"] for e in ers] == ["HTL-1"]


def test_rule_override_out_wins_and_unknown_license_stops():
    ov = [{"license": "HTL-1", "include": False}]
    ers, rep = E.campuses([campus("HTL-1", trauma=True)], [], set(), ov, [])
    assert ers == [] and rep["taken_out_by_override"] == ["HTL-1"]
    with pytest.raises(E.CampusError):
        E.campuses([campus("HTL-1")], [], set(), [{"license": "HTL-9", "include": True}], [])


def test_negative_without_its_own_page_carolina_forest_drops():
    """Carolina Forest is on the map only through McLeod's own page (saved raw): no state field or OpenStreetMap tag
    names its emergency room. Taking that override row away takes it off, so the row is load-bearing, not decoration."""
    rows = loader.load()
    ov = [o for o in H.load_overrides() if o.get("license") != "HTL-0976"]
    cms, _ = H.er_set(rows, ov)
    ers, _ = E.campuses(E.read_dph(), rows, cms, ov, E.read_osm())
    assert "HTL-0976" not in {e["license"] for e in ers}
    raw = ROOT / next(o["raw"] for o in H.load_overrides() if o.get("license") == "HTL-0976")
    assert "24 hours a day, 7 days a week" in raw.read_text(encoding="utf-8")
