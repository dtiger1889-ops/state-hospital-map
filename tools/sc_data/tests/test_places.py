import pytest

from sc_data import hospitals, places

PLACED = {"cd": 6, "county": "Richland", "county_fips": "45079", "lat": 34.0, "lon": -81.0,
          "coord_source": "master csv", "placed_by": "polygon"}
UNPLACED = {"unplaced": "outside South Carolina", "cd": None, "county": None, "county_fips": None,
            "lat": None, "lon": None}


def test_absent_file_loads_empty(tmp_path):
    assert places.load(tmp_path / "none.json") == {}


def test_round_trip(tmp_path):
    p = tmp_path / "places.json"
    places.write({"420001": PLACED, "420002": UNPLACED}, p)
    assert places.load(p) == {"420001": PLACED, "420002": UNPLACED}


def test_rejects_malformed(tmp_path):
    p = tmp_path / "places.json"
    bad = dict(PLACED)
    del bad["placed_by"]
    with pytest.raises(ValueError, match="missing placed_by"):
        places.write({"420001": bad}, p)
    with pytest.raises(ValueError, match="unplaced record needs lat: null"):
        places.write({"420001": {"unplaced": "x", "cd": None, "county": None, "county_fips": None}}, p)
    assert not p.exists()


def test_ccn_set_must_match(tmp_path):
    p = tmp_path / "places.json"
    with pytest.raises(ValueError, match="999999: not a CCN"):
        places.write({"999999": PLACED}, p, ccns={"420001"})
    with pytest.raises(ValueError, match="420001: missing from places"):
        places.write({}, p, ccns={"420001"})


def test_real_ccns_accepted(tmp_path):
    ccns = [r["ccn"] for r in hospitals.load()]
    out = places.write({c: PLACED for c in ccns}, tmp_path / "p.json", ccns=ccns)
    assert len(places.load(out)) == 87
