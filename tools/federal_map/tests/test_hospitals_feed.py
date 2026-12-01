"""Tests for the hospital files feed."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest
from shapely.geometry import box

FEEDS = Path(__file__).resolve().parents[1] / "feeds"
TOOLS = str(Path(__file__).resolve().parents[2])
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)


def load_feed():
    sys.path.insert(0, str(FEEDS))
    spec = importlib.util.spec_from_file_location("hospitals_feed", FEEDS / "hospitals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


H = load_feed()
POLYS = [(1, box(-82, 33, -81, 34))]


def row(ccn, name="TEST HOSPITAL", lon=-81.5, lat=33.5, **kw):
    r = {"ccn": ccn, "id": f"hospital:{ccn}", "name": name, "city": "COLUMBIA", "county": "Richland County",
         "county_fips": "45079", "facility_type": "Short-term acute care", "emergency_services": "Yes",
         "latitude": lat, "longitude": lon, "has_cost_report": True, "fy_end": "2024-09-30",
         "prior_fy_end": "2023-09-30", "negative_net_income_both_years": "no", "operating_margin": 0.1,
         "total_margin": 0.1, "medicare_days_share": 0.3, "medicaid_days_share": 0.1,
         "critical_access": "no", "sole_community_hospital": None,
         "medicare_dependent_hospital_fy2025": None, "rural_referral_center": None}
    r.update(kw)
    return r


def tract(pop, n1, m1, n2=None, m2=None):
    return {"geoid": "x", "pop": pop, "n1": n1, "m1": m1, "n2": n2, "m2": m2}


def build(rows, ers, tracts):
    return H.build_hospital_features(rows, ers, tracts, POLYS, set())


def props(feats):
    return {f["properties"]["ccn"]: f["properties"] for f in feats}


def test_rows_in_equal_er_plus_other_plus_not_drawn():
    rows = [row("420001"), row("420002"), row("420003", lat=None, lon=None)]
    feats, rep = build(rows, {"420001"}, [tract(10, "hospital:420001", 5)])
    p = props(feats)
    assert p["420001"]["er"] is True and p["420002"]["er"] is False
    assert len(feats) + len(rep["not_drawn"]) == 3


def test_relies_pop_sums_to_routed_people():
    rows = [row("420001"), row("420002")]
    tracts = [tract(100, "hospital:420001", 5, "hospital:420002", 12),
              tract(50, "hospital:420002", 3, "hospital:420001", 9),
              tract(20, "hospital:110001", 4)]  # border hospital
    feats, _ = build(rows, {"420001", "420002"}, tracts)
    sc = sum(p["relies_pop"] for p in props(feats).values())
    border = H.reliance(tracts, "hospital:110001")["people"]
    assert sc + border == sum(t["pop"] for t in tracts if t["n1"])


def test_money_one_year_only_and_no_report():
    one = row("420101", prior_fy_end=None, negative_net_income_both_years=None)
    none = row("420102", has_cost_report=False, negative_net_income_both_years=None, prior_fy_end=None)
    assert H.money_of(one) == "one_year_only"
    assert H.money_of(none) == "no_report"
    assert H.money_of(row("420103", negative_net_income_both_years="yes")) == "lost_two_years"
    assert H.money_of(row("420104")) == "not_lost_two_years"


def test_flag_blank_with_prior_year_stops_naming_ccn():
    bad = row("420199", negative_net_income_both_years=None, prior_fy_end="2023-09-30")
    with pytest.raises(H.StopError, match="420199"):
        build([bad], {"420199"}, [])


def test_two_hospitals_in_one_tract_tie_goes_to_lower_ccn():
    rows = [row("420004"), row("420087")]
    tracts = [tract(300, "hospital:420004", 4.0, "hospital:420087", 4.0)]
    feats, _ = build(rows, {"420004", "420087"}, tracts)
    p = props(feats)
    hi = p["420087"]
    assert hi["relies_pop"] == 0 and hi["closure_pushed_pop"] == 0 and hi["closure_no_other_pop"] == 0
    assert hi["closure_added_min"] is None and hi["closure_far_tract_min"] is None
    assert p["420004"]["closure_added_min"] == 0.0


def test_tract_with_no_second_hospital_counts_as_pushed_and_no_other():
    rows = [row("420001")]
    tracts = [tract(500, "hospital:420001", 12.0),
              tract(100, "hospital:420001", 5.0, "hospital:420002", 25.0)]
    feats, _ = build(rows, {"420001"}, tracts)
    p = props(feats)["420001"]
    assert p["relies_pop"] == 600
    assert p["closure_pushed_pop"] == 500          # the n2-null tract (m1 <= 30); the other stays under 30
    assert p["closure_no_other_pop"] == 500
    assert p["closure_added_min"] == 20.0          # only the tract with an n2
    assert p["closure_far_tract_min"] == 25.0


def test_non_er_hospital_has_null_reliance_fields():
    feats, _ = build([row("420002")], set(), [])
    p = props(feats)["420002"]
    assert p["relies_pop"] is None and p["closure_pushed_pop"] is None and p["closure_added_min"] is None


def test_override_naming_unknown_ccn_stops_with_it():
    with pytest.raises(H.StopError, match="429999"):
        H.er_set([row("420001")], [{"ccn": "429999", "include": True}])


def test_point_far_outside_every_district_stops_with_ccn():
    far = row("420077", lon=-90.0, lat=33.5)
    with pytest.raises(H.StopError, match="420077"):
        build([far], {"420077"}, [])


def test_point_just_outside_takes_nearest_district():
    near = row("420078", lon=-80.99, lat=33.5)
    feats, rep = build([near], {"420078"}, [])
    assert props(feats)["420078"]["cd"] == 1
    assert rep["district_notes"] and "420078" in rep["district_notes"][0]


def test_north_augusta_nearest_is_a_georgia_hospital():
    import json
    data = FEEDS.parent / "page" / "data"
    if not (data / "border_hospitals.geojson").exists():
        pytest.skip("border files not built")
    # North Augusta city hall (100 Georgia Ave) sits in tract 45003020802 (saved Census answer)
    fx = json.loads((FEEDS.parent / "tests" / "fixtures" / "geocoder_north_augusta.json").read_text(encoding="utf-8"))
    tract_id = fx["result"]["addressMatches"][0]["geographies"]["Census Tracts"][0]["GEOID"]
    assert tract_id == "45003020802"
    border = {f["properties"]["id"]: f["properties"]
              for f in json.loads((data / "border_hospitals.geojson").read_text(encoding="utf-8"))["features"]}
    assert "hospital:110028" in border  # Piedmont Augusta Hospital, 1350 Walton Way
    tr = {f["properties"]["geoid"]: f["properties"]
          for f in json.loads((data / "tracts.geojson").read_text(encoding="utf-8"))["features"]}
    n1 = tr[tract_id]["n1"]
    assert n1 in border and border[n1]["state"] == "GA"


def test_real_files_if_built():
    import json
    f = FEEDS.parent / "page" / "data" / "hospitals.geojson"
    if not f.exists():
        pytest.skip("hospitals.geojson not built")
    p = {x["properties"]["ccn"]: x["properties"] for x in json.loads(f.read_text(encoding="utf-8"))["features"]}
    assert p["421301"]["money"] == "lost_two_years" and "cah" in p["421301"]["designations"]
    assert p["420101"]["money"] == "one_year_only"
    # Roper shares a tract with MUSC Medical Center; routed to each door (2026-11-29) it is nearest for its own
    # neighbors, as the truth review's routers found (Charleston city hall: Roper 3.8, MUSC 4.2 minutes)
    assert p["420087"]["relies_pop"] > 0
    assert p["420071"]["money"] == "not_lost_two_years"


# ---- the research source table is optional; the state's own sources come from config/state_sources.json

TABLE = ("| # | Title | Publisher | URL | Data year | Fields taken |\n|---|---|---|---|---|---|\n"
         "| 2 | Hospital General Information | CMS | https://example.org/a (filter) | 2026 | name |\n"
         "| 3 | Not wanted | CMS | https://example.org/b | 2026 | x |\n"
         "| 99 | Row the page has no words for | CMS | https://example.org/c | 2026 | raw field names |\n")


def test_a_missing_research_table_is_skipped_with_a_note_and_the_rest_is_still_built(tmp_path, capsys):
    rows = H.read_sources(tmp_path / "SOURCES.md")  # the file does not exist
    assert "SKIP" in capsys.readouterr().out
    titles = [r["title"] for r in rows]
    assert "Hospital General Information" not in titles  # none of the table's rows
    import places
    assert H.WHATIF_SOURCES[0]["title"] in titles and places.SOURCE["title"] in titles  # still written


def test_a_present_research_table_adds_its_listed_rows_only(tmp_path, capsys):
    p = tmp_path / "SOURCES.md"
    p.write_text(TABLE, encoding="utf-8")
    rows = H.read_sources(p)
    assert "SKIP" not in capsys.readouterr().out
    titles = [r["title"] for r in rows]
    assert "Hospital General Information" in titles
    assert "Not wanted" not in titles  # row 3 is not one the page lists (negative)
    got = next(r for r in rows if r["title"] == "Hospital General Information")
    assert got["url"] == "https://example.org/a" and got["used_for"] == H.RESEARCH_USED_FOR["2"]


def test_the_states_own_source_names_come_from_the_config_file_not_the_code():
    cfg = json.loads((FEEDS.parent / "config" / "state_sources.json").read_text(encoding="utf-8"))
    assert H.DPH_SOURCE_NAME == cfg["licensed_list"]["name"] and H.DPH_SOURCE_URL == cfg["licensed_list"]["url"]
    assert H.WHATIF_SOURCES == cfg["whatif"] and len(cfg["whatif"]) == 4
    assert cfg["trauma_list"] in H.read_sources(Path("no-such-file.md"))
    code = (FEEDS / "hospitals.py").read_text(encoding="utf-8")
    for sc_only in ("dph.sc.gov", "scha.org", "markey.senate.gov", "SC Department of Public Health"):
        assert sc_only not in code  # negative: the old inline literals are gone


def test_an_empty_trauma_list_entry_leaves_that_row_out(monkeypatch):
    monkeypatch.setitem(H._SS, "trauma_list", {})
    rows = H.read_sources(Path("no-such-file.md"))
    assert not any("Trauma System" in r["title"] or "trauma center verification" in r["title"] for r in rows)


def test_a_state_trauma_list_keeps_both_trauma_rows():
    titles = [r["title"] for r in H.read_sources(Path("no-such-file.md"))]  # negative: South Carolina keeps them
    assert any("Trauma System" in t for t in titles) and any("trauma center verification" in t for t in titles)
