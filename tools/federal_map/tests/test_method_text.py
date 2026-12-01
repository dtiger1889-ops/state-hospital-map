"""The "Sources and method" sentence names every way a hospital gets into the emergency-room set."""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
OLD = ("A hospital counts as an emergency room here when Medicare’s hospital list says it has emergency services; "
       "hospitals across the state line count for drive times.")


def method_text():
    js = (HERE / "page" / "hospital.js").read_text(encoding="utf-8")
    m = re.search(r"const METHOD = (.*?);\n", js, re.S)
    return "".join(re.findall(r"'([^']*)'", m.group(1)))


def overrides_against_cms():
    """CCNs let in by an override whose CMS emergency flag is not Yes."""
    cms = json.loads((ROOT / "raw/sc-hospitals-2026-11-15/cms_hospital_general_information_SC.json")
                     .read_text(encoding="utf-8"))["results"]
    flag = {r["facility_id"]: r.get("emergency_services") for r in cms}
    ov = json.loads((HERE / "config" / "er_overrides.json").read_text(encoding="utf-8"))
    rows = ov if isinstance(ov, list) else ov.get("overrides", [])
    return [r["ccn"] for r in rows if r.get("include") and "ccn" in r and flag.get(r["ccn"]) != "Yes"]


def says_every_way_in(text):
    return "own site" in text and "state" in text.split("emergency services", 1)[-1]


def test_method_names_the_override_route():
    assert overrides_against_cms(), "no override against CMS: this test has nothing to hold"
    assert says_every_way_in(method_text()), method_text()


def test_negative_the_old_sentence_fails():
    assert not says_every_way_in(OLD)
