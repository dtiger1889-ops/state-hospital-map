"""Beds and how full come from CMS's published Hospital Provider Cost Report table, not a parse of the raw HCRIS
files: reuse work others already publish instead of recreating it."""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "feeds"))
sys.path.insert(0, str(HERE.parents[1]))
import beds  # noqa: E402
from sc_data import paths  # noqa: E402

PUBLIC = sorted(paths.HOSPITAL_RAW.glob("cms_hospital_cost_report_20*_SC.json"))


def test_feed_reads_the_public_table_not_raw_worksheets():
    src = (HERE.parent / "feeds" / "beds.py").read_text(encoding="utf-8")
    assert "S300001" not in src and "nmrc" not in src
    assert "cms_hospital_cost_report_" in src


@pytest.mark.skipif(not PUBLIC, reason=f"needs {paths.HOSPITAL_RAW.name}/cms_hospital_cost_report_<year>_SC.json: "
                                       "run the feeds first")
def test_known_hospitals_match_the_public_table():
    rows = [{"ccn": "420071", "fy_end": "2024-09-30"}, {"ccn": "421301", "fy_end": "2024-09-30"},
            {"ccn": "420004", "fy_end": "2025-06-30"}]
    got = beds.for_rows(rows, PUBLIC)
    assert got["420071"] == (290, 0.4501)   # Self Regional: 47,773 / 106,140
    assert got["421301"] == (25, 0.3545)    # Abbeville: 3,244 / 9,150
    assert got["420004"][0] == 949          # MUSC Medical Center


def test_negative_zero_bed_days_is_null_and_unknown_year_is_left_out(tmp_path):
    f = tmp_path / "cms_hospital_cost_report_2024_SC.json"
    f.write_text(json.dumps([{"Provider CCN": "420999", "Fiscal Year End Date": "2024-09-30", "Number of Beds": "12",
                              "Total Bed Days Available": "0", "Total Days (V + XVIII + XIX + Unknown)": "900"}]),
                 encoding="utf-8")
    got = beds.for_rows([{"ccn": "420999", "fy_end": "2024-09-30"}, {"ccn": "420998", "fy_end": "2024-09-30"}], [f])
    assert got == {"420999": (12, None)}


def test_card_says_beds_the_cms_word_not_staffed():
    js = (HERE.parent / "page" / "logic.js").read_text(encoding="utf-8")
    line = js[js.index("HM.bedsLine"):js.index("HM.bedsLine") + 300]
    assert "staffed beds" not in line and "' beds;" in line
