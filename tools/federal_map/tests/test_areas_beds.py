"""Tract shapes, closure route lines and beds."""
import json
import sys
from pathlib import Path

import pytest

FM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FM / "feeds"))
import areas  # noqa: E402
import beds  # noqa: E402

DATA = FM / "page" / "data"


def square(x, y, d=0.01):
    return {"type": "Polygon", "coordinates": [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]]}


def tract(geoid, n1, m1, n2, m2, pop=100, lon=0.0, lat=0.0):
    return {"geoid": geoid, "county_fips": geoid[:5], "pop": pop, "n1": n1, "m1": m1, "n2": n2, "m2": m2,
            "lon": lon, "lat": lat}


# ---- tract shapes ----

def test_saved_county_is_not_refetched(tmp_path):
    (tmp_path / "tigerweb_tracts_45001.geojson").write_text('{"features": []}', encoding="utf-8")

    def boom(url):
        raise AssertionError("fetched over a saved file")
    assert areas.load_county("001", {}, fetcher=boom, bulk=tmp_path) == b'{"features": []}'


def test_new_county_is_saved_with_a_manifest_row(tmp_path):
    man = {}
    body = json.dumps({"features": [{"properties": {"GEOID": "45001950100"}, "geometry": square(0, 0)}]}).encode()
    areas.load_county("001", man, fetcher=lambda url: body, bulk=tmp_path)
    row = man["tigerweb_tracts_45001.geojson"]
    assert row["rows"] == 1 and row["bytes"] == len(body) and "COUNTY%3D%27001%27" in row["url"]


def test_refused_answer_stops_and_saves_nothing(tmp_path):
    with pytest.raises(areas.StopError, match="45001"):
        areas.load_county("001", {}, fetcher=lambda url: b'{"error": "Request Rejected"}', bulk=tmp_path)
    assert not list(tmp_path.iterdir())


def test_join_carries_drive_fields():
    out = areas.join({"45001000100": square(0, 0)}, [tract("45001000100", "hospital:421301", 5.0, "hospital:420071", 20.0)])
    props, geom = out[0]
    assert props == {"geoid": "45001000100", "n1": "hospital:421301", "m1": 5.0, "n2": "hospital:420071", "m2": 20.0}
    assert geom.area > 0


def test_join_negative_tract_without_shape_stops_naming_it():
    with pytest.raises(areas.StopError, match="45001000200"):
        areas.join({"45001000100": square(0, 0)},
                   [tract("45001000100", None, None, None, None), tract("45001000200", None, None, None, None)])


def test_join_negative_shape_without_tract_stops_naming_it():
    with pytest.raises(areas.StopError, match="45001000900"):
        areas.join({"45001000100": square(0, 0), "45001000900": square(1, 1)}, [tract("45001000100", None, None, None, None)])


def test_simplify_keeps_shared_edges():
    a, b = areas.simplify([__import__("shapely.geometry", fromlist=["shape"]).shape(square(0, 0)),
                           __import__("shapely.geometry", fromlist=["shape"]).shape(square(0.01, 0))])
    assert a.intersection(b).length > 0.009


# ---- closure route lines ----

HOSP = {"hospital:421301": {"name": "A", "city": "Abbeville", "lon": 0.0, "lat": 0.0},
        "hospital:420071": {"name": "B", "city": "Greenwood", "lon": 1.0, "lat": 0.0},
        "hospital:420010": {"name": "C", "city": "Elsewhere", "lon": 0.0, "lat": 1.0}}


def test_routes_one_line_per_next_hospital_people_weighted():
    ts = [tract("45001000100", "hospital:421301", 5.0, "hospital:420071", 15.0, pop=300, lon=0.0, lat=0.0),
          tract("45001000200", "hospital:421301", 10.0, "hospital:420071", 30.0, pop=100, lon=0.4, lat=0.0),
          tract("45001000300", "hospital:421301", 8.0, "hospital:420010", 18.0, pop=100, lon=0.0, lat=0.2)]
    f = areas.routes(ts, HOSP)
    lines = [x for x in f if x["geometry"]["type"] == "LineString"]
    assert [(x["properties"]["to_id"], x["properties"]["people"]) for x in lines] == [("hospital:420071", 400),
                                                                                    ("hospital:420010", 100)]
    first = lines[0]
    assert first["properties"]["added_min"] == 12.5          # (300*10 + 100*20) / 400
    assert first["geometry"]["coordinates"][0] == [0.1, 0.0]  # (300*0 + 100*0.4) / 400
    assert first["geometry"]["coordinates"][1] == [1.0, 0.0]
    assert sum(1 for x in f if x["geometry"]["type"] == "Point") == 2


def test_routes_negative_small_group_and_no_second_hospital_get_no_line():
    ts = [tract("45001000100", "hospital:421301", 5.0, "hospital:420071", 15.0, pop=1000),
          tract("45001000200", "hospital:421301", 5.0, "hospital:420010", 15.0, pop=10),   # under 5% of the people
          tract("45001000300", "hospital:421301", 5.0, None, None, pop=500)]               # no other ER
    lines = [x for x in areas.routes(ts, HOSP) if x["geometry"]["type"] == "LineString"]
    assert [x["properties"]["to_id"] for x in lines] == ["hospital:420071"]


# ---- beds ----

def test_occupancy_from_s3_numbers():
    assert beds.occupancy({"beds": 290, "bed_days": 106140, "inpatient_days": 47773}) == (290, 0.4501)


def test_occupancy_negative_zero_bed_days_is_null_never_a_percentage():
    assert beds.occupancy({"beds": 25, "bed_days": 0, "inpatient_days": 1200}) == (25, None)
    assert beds.occupancy(None) == (None, None)


def test_report_is_found_by_hospital_and_year_in_the_cms_table(tmp_path):
    f = tmp_path / "cms_hospital_cost_report_2024_SC.json"
    f.write_text('[{"Provider CCN": "420999", "Fiscal Year End Date": "2024-09-30", "Number of Beds": "10", '
                 '"Total Bed Days Available": "3650", "Total Days (V + XVIII + XIX + Unknown)": "1825"}]', encoding="utf-8")
    rows = [{"ccn": "420999", "latest_rpt_rec_num": 900001, "fy_end": "2024-09-30"}]
    assert beds.for_rows(rows, [f]) == {"420999": (10, 0.5)}


def test_real_files_if_built():
    hosp = DATA / "hospitals.geojson"
    areas_f = DATA / "tract_areas.geojson"
    if not (hosp.exists() and areas_f.exists()):
        pytest.skip("page data not built")
    h = {f["properties"]["ccn"]: f["properties"] for f in json.loads(hosp.read_text(encoding="utf-8"))["features"]}
    assert h["420071"]["staffed_beds"] == 290 and round(h["420071"]["occupancy_avg"] * 100, 1) == 45.0
    shapes = json.loads(areas_f.read_text(encoding="utf-8"))["features"]
    tracts = json.loads((DATA / "tracts.geojson").read_text(encoding="utf-8"))["features"]
    assert sorted(f["properties"]["geoid"] for f in shapes) == sorted(f["properties"]["geoid"] for f in tracts)
    assert len(areas_f.read_bytes()) < 1_600_000
