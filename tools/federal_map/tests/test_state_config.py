"""The state's values live in config/state.json and the feeds read them (tools/sc_data/state.py), and the inputs no script
fetches are documented: the master CSV template, the Overpass query, the beds and scenario-amount fallbacks."""
import csv
import json
import math
import sys
from pathlib import Path

import pytest

FM = Path(__file__).resolve().parents[1]
TOOLS = FM.parent
REPO = TOOLS.parent
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(FM / "feeds"))
from sc_data import hospitals as loader  # noqa: E402
from sc_data import paths, state  # noqa: E402

CFG = json.loads((FM / "config" / "state.json").read_text(encoding="utf-8"))
INPUTS = REPO / "inputs" if (REPO / "inputs").is_dir() else REPO / "public" / "inputs"


def test_state_module_matches_the_config_file():
    assert state.FIPS == CFG["fips"] and state.POSTAL == CFG["postal"] and state.NAME == CFG["name"]
    assert state.NEIGHBORS == tuple(n["postal"] for n in CFG["neighbors"])
    assert state.POPULATION == CFG["population"] and state.CCN_PREFIX == CFG["ccn_prefix"]
    assert state.CENPOP_NAME == f"CenPop2020_Mean_TR{CFG['fips']}.txt"
    assert state.CUT_NAME == f"opentimes_cut_{CFG['postal'].lower()}_tract_to_er_tract.csv"


def test_the_people_word_is_in_the_config_and_the_page_block():
    assert state.DEMONYM == CFG["demonym"] and CFG["demonym"].endswith("s")  # plural: "in 10 South Carolinians"
    logic = (FM / "page" / "logic.js").read_text(encoding="utf-8")
    assert f"demonym: '{CFG['demonym']}'" in logic
    # negative: the card text takes it from the STATE block, with no state's people written into the sentences
    assert "South Carolinians" not in logic.replace(f"demonym: '{CFG['demonym']}'", "")


def test_latitude_constants_come_from_the_bounds():
    mid = (CFG["bounds"]["south"] + CFG["bounds"]["north"]) / 2
    assert state.MID_LAT == mid
    assert state.KM_PER_DEG_LON == pytest.approx(111.32 * math.cos(math.radians(mid)))
    assert state.KM2_PER_DEG2 == pytest.approx(111.32 * state.KM_PER_DEG_LON)
    import roads
    import zones
    assert roads.KX == state.KM_PER_DEG_LON and zones.KM2_PER_DEG2 == state.KM2_PER_DEG2


def test_the_state_box_is_inside_the_road_box():
    b, r = CFG["bounds"], CFG["road_bbox"]
    assert r["south"] <= b["south"] and r["west"] <= b["west"] and r["north"] >= b["north"] and r["east"] >= b["east"]


def test_feeds_read_the_state_not_a_literal():
    import areas
    import boundaries
    import pull_roads
    assert f"STATE='{state.FIPS}'" in areas.query_url("001") or f"STATE%3D%27{state.FIPS}%27" in areas.query_url("001")
    assert all(f"STATE='{state.FIPS}'" == s[2] for s in boundaries.SOURCES)
    assert pull_roads.BBOX == state.ROAD_BBOX
    assert f'"{state.OVERPASS_AREA}"' in pull_roads.sample_query()


def test_overpass_query_holds_the_hospital_tags_and_the_state_box():
    import er_campuses
    q = er_campuses.osm_query()
    for tag in ('nwr["amenity"="hospital"]', 'nwr["healthcare"="hospital"]', 'nwr["emergency"="yes"]["healthcare"]',
                'nwr["healthcare"="emergency"]'):
        assert tag in q
    b = CFG["bounds"]
    assert f"[bbox:{b['south']},{b['west']},{b['north']},{b['east']}]" in q and q.endswith("out center tags;")


def test_master_template_is_a_header_row_the_loader_accepts():
    path = INPUTS / "hospital_master_template.csv"
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1, "the template is the header row only"
    header = lines[0].split(",")
    assert len(header) == len(set(header))
    for col in ("ccn", "name", "latitude", "longitude", "facility_type", "emergency_services", "fy_end", "net_income"):
        assert col in header
    assert loader.load(path) == []
    doc = (INPUTS / "README.md").read_text(encoding="utf-8")
    assert [c for c in header if c not in doc] == [], "every template column is described in inputs/README.md"


def test_missing_master_csv_says_where_the_columns_are(tmp_path):
    with pytest.raises(FileNotFoundError, match="inputs/README.md"):
        loader.load(tmp_path / "none.csv")


def test_beds_with_no_files_says_so_and_returns_nothing(tmp_path, capsys, monkeypatch):
    import beds
    monkeypatch.setattr(beds.paths, "HOSPITAL_RAW", tmp_path)
    assert beds.for_rows([{"ccn": "420001", "fy_end": "2024-06-30"}]) == {}
    out = capsys.readouterr().out
    assert "no file matches" in out and f"_{state.POSTAL}.json" in out


def test_scenarios_without_hospital_amounts_skips_with_a_message(tmp_path, capsys):
    import scenarios
    assert scenarios.read_amounts(tmp_path / "hospital_amounts.csv") == {}
    assert "SKIP" in capsys.readouterr().out
    p = tmp_path / "hospital_amounts.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["ccn", "fy_end", "medicaid_s10_line5"])
        w.writerow(["420001", "2024-06-30", "100"])
    assert scenarios.read_amounts(p)["420001"]["medicaid_s10_line5"] == "100"


def test_site_dir_default_is_none_without_local_paths(monkeypatch):
    # paths.SITE_DIR is only set by MAP_SITE_DIR or local_paths.json
    monkeypatch.setenv("MAP_SITE_DIR", "")
    assert paths._root("MAP_SITE_DIR", "no_such_key", None) is None
