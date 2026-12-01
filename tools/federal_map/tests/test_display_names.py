"""No hospital name shown on the map is cut mid-word.

The CMS Provider of Services name field stops at 50 characters, so a long name arrives cut
("Edgefield County Healthcare an Affiliate of Self R"). The feed replaces each cut name from
config/display_names.json. A name of exactly 50 characters passes only when it is checked complete
and listed in COMPLETE_AT_50 below.
"""
import json
from pathlib import Path

FM = Path(__file__).resolve().parents[1]
DATA = FM / "page" / "data"

# Known-cut names as the page showed them before the fix (2026-11-30).
KNOWN_CUT = {
    "Edgefield County Healthcare an Affiliate of Self R",
    "Encompass Health Rehabilitation Hospital of Cola",
    "Encompass Health Rehabilitation Hospital of Flore",
    "Encompass Health Rehabilitation Hospital of Rock H",
    "Encompass Health Rehabilitation Hospital Greenvill",
}
# 50 characters long and checked to be the whole name (hospital's own naming, CMS Hospital General Information).
COMPLETE_AT_50 = {
    "The William J McCord Adolescent Treatment Facility",
    "University McDuffie County Regional Medical Center",
}


def shown_names():
    names = set()
    for f in ("hospitals.geojson", "border_hospitals.geojson"):
        for ft in json.loads((DATA / f).read_text(encoding="utf-8"))["features"]:
            names.add(ft["properties"]["name"])
    sc = json.loads((DATA / "scenarios.json").read_text(encoding="utf-8"))

    def walk(o):
        if isinstance(o, dict):
            if isinstance(o.get("name"), str):
                names.add(o["name"])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(sc)
    return names


def test_no_known_cut_name_is_shown():
    assert not (shown_names() & KNOWN_CUT)


def test_no_50_character_name_unless_checked_complete():
    bad = sorted(n for n in shown_names() if len(n) == 50 and n not in COMPLETE_AT_50)
    assert bad == []


def test_override_table_has_a_source_per_name():
    table = json.loads((FM / "config" / "display_names.json").read_text(encoding="utf-8"))
    assert table
    for o in table:
        assert o["ccn"] and o["name"] and o["source_url"] and o["checked"]
        assert len(o["name"]) != 50 or o["name"] in COMPLETE_AT_50
