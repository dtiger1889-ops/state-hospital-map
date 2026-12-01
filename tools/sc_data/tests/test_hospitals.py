import json

import pytest

from sc_data import hospitals, paths

HEADER = "ccn,name,facility_type,latitude,longitude,forhp_rural_approx,county_nonmetro,critical_access,net_patient_revenue,beds_pos_certified,src_finances\n"


def write_csv(tmp_path, rows):
    p = tmp_path / "m.csv"
    p.write_text(HEADER + "".join(rows), encoding="utf-8")
    return p


def test_real_summary_line():
    rows = hospitals.load()
    assert hospitals.summary(rows) == ("87 hospitals; 26 rural by location; 22 rural general or critical access; "
                                       "79 with cost-report revenue; 3 without coordinates")


def test_real_ids_and_text_columns():
    rows = hospitals.load()
    assert all(r["id"] == "hospital:" + r["ccn"] for r in rows)
    assert all(isinstance(r["ccn"], str) and isinstance(r["zip"], str) for r in rows)
    assert any(isinstance(r["net_patient_revenue"], (int, float)) for r in rows)


def test_card_fields_are_real_keys():
    rows = hospitals.load()
    keys = set(rows[0])
    fields = json.loads(paths.CARD_FIELDS_JSON.read_text(encoding="utf-8"))
    assert fields
    for f in fields:
        assert set(f) == {"key", "label", "format"}
        assert f["key"] in keys, f["key"]


def test_small_csv_rules(tmp_path):
    p = write_csv(tmp_path, [
        "420001,A,Short-term acute care,32.1,-80.1,yes,no,no,1000,100,rpt_rec_num 77 of x\n",
        "420002,B,Critical access,33.1,-81.1,no,no,yes - CAH,,25,\n",
        "420003,C,Psychiatric,34.1,-82.1,no,no,no,5.5,40,\n",
        "42001F,D,Federal VA,,,no,no,no,,200,\n",
    ])
    rows = {r["ccn"]: r for r in hospitals.load(p)}
    a, b, c, d = rows["420001"], rows["420002"], rows["420003"], rows["42001F"]
    assert a["any_rural"] is True and a["rural_general_cah"] is True and a["has_cost_report"] is True
    assert a["latest_rpt_rec_num"] == 77 and a["net_patient_revenue"] == 1000
    assert b["any_rural"] is True and b["has_cost_report"] is False and b["net_patient_revenue"] is None
    assert c["any_rural"] is False and c["rural_general_cah"] is False and c["net_patient_revenue"] == 5.5
    assert d["any_rural"] is None and d["latitude"] is None


def test_repeated_ccn_stops(tmp_path):
    p = write_csv(tmp_path, ["420001,A,x,1,1,no,no,no,1,1,\n", "420001,B,x,1,1,no,no,no,1,1,\n"])
    with pytest.raises(hospitals.LoaderError, match="repeated CCN 420001"):
        hospitals.load(p)


def test_malformed_ccn_stops(tmp_path):
    p = write_csv(tmp_path, ["42-1,A,x,1,1,no,no,no,1,1,\n"])
    with pytest.raises(hospitals.LoaderError, match="malformed CCN"):
        hospitals.load(p)
