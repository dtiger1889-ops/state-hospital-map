"""Trauma center levels on the map equal the state's published list (feeds/trauma.py).

Answer key: the SC Department of Public Health trauma center list as saved
(raw/trauma-levels-2026-11-29/dph_sc_trauma_system.html), read here by a second, line-based reader
that shares no code with feeds/trauma.py. Negatives: campuses the licensed hospital layer marks as trauma centers
(or gives a level) where the published list disagrees, from that folder's SOURCES.md."""
import json
import re
import sys
from html import unescape
from pathlib import Path

import pytest

FM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FM / "feeds"))
sys.path.insert(0, str(FM.parents[0]))
import er_campuses as E  # noqa: E402
import hospitals as H  # noqa: E402
import trauma as T  # noqa: E402

ROOT = FM.parents[1]
RAW = T.paths.RAW_ROOT / "trauma-levels-2026-11-29"
LAYER = T.paths.HOSPITAL_RAW /"scdph_licensed_hospitals_arcgis.json"
DATA = FM / "page" / "data"


def answer_key():
    """{listed name: (adult level, pediatric level)} from the page's text, one line per heading or item."""
    html = (RAW / "dph_sc_trauma_system.html").read_text(encoding="utf-8")
    body = html[html.index("South Carolina Trauma Centers</h2>"):html.index("For more information regarding")]
    lines = [unescape(re.sub(r"\s+", " ", s)).strip() for s in re.split(r"<[^>]+>", body)]
    key, group, level = {}, None, None
    for s in lines:
        m = re.match(r"(Adult|Pediatric) Level ([IV]+) ", s)
        if m:
            group, level = m.group(1), m.group(2)
            continue
        if group and s.endswith("Region)"):
            name = s[:s.rindex(" (")]
            a, p = key.get(name, (None, None))
            key[name] = (level, p) if group == "Adult" else (a, level)
    return key


# Which licensed campus each listed name means, checked by hand against the state layer's names and towns
# (scdph_licensed_hospitals_arcgis.json LF_NAME, LF_STREET_CITY), kept here apart from config/trauma_crosswalk.json so
# a wrong crosswalk row fails. Campuses of the same system in the same town are the
# traps: Spartanburg Medical Center is HTL-0125, not its Mary Black campus HTL-0946.
CAMPUS_KEY = {
    "Grand Strand Medical Center": ("HTL-0770", "MYRTLE BEACH"),
    "Prisma Health Greenville Memorial Hospital": ("HTL-0936", "GREENVILLE"),
    "(MUSC) Medical University of South Carolina": ("HTL-0811", "CHARLESTON"),
    "Prisma Health Richland": ("HTL-0741", "COLUMBIA"),
    "Spartanburg Medical Center": ("HTL-0125", "SPARTANBURG"),
    "Trident Medical Center": ("HTL-0777", "CHARLESTON"),
    "McLeod Regional Medical Center": ("HTL-0384", "FLORENCE"),
    "Rock Hill Hospital (Piedmont Medical Center)": ("HTL-0417", "ROCK HILL"),
    "AnMED Health Medical Center": ("HTL-0044", "ANDERSON"),
    "Conway Medical Center": ("HTL-0083", "CONWAY"),
    "Lexington Medical Center": ("HTL-0960", "WEST COLUMBIA"),
    "MUSC Florence Medical Center": ("HTL-0949", "FLORENCE"),
    "Regional Medical Center-Orangeburg": ("HTL-0971", "ORANGEBURG"),
    "Self Regional Medical Center": ("HTL-0038", "GREENWOOD"),
    "McCleod Health- Seacoast": ("HTL-0910", "LITTLE RIVER"),
    "Tidelands Waccamaw Community - Murrells Inlet": ("HTL-0989", "MURRELLS INLET"),
}
# same-system neighbours that must show no level
NOT_LISTED = ["HTL-0946", "HTL-0950", "HTL-0964", "HTL-0965", "HTL-0780"]


def test_campus_key_names_the_listed_hospitals_and_their_towns():
    assert set(CAMPUS_KEY) == set(answer_key())
    for name, (lic, city) in CAMPUS_KEY.items():
        assert layer_row(lic)["LF_STREET_CITY"] == city, name


def test_the_crosswalk_matches_the_campus_key():
    assert T.read_crosswalk() == {n: lic for n, (lic, _) in CAMPUS_KEY.items()}


@pytest.fixture(scope="module")
def built():
    campuses, _ = E.load()
    by_lic = {c["license"]: c["id"] for c in campuses}
    feats = json.loads((DATA / "hospitals.geojson").read_text(encoding="utf-8"))["features"]
    return campuses, by_lic, {f["properties"]["id"]: f["properties"] for f in feats}


def test_answer_key_has_the_published_counts():
    key = answer_key()
    adult = [v[0] for v in key.values() if v[0]]
    assert len(key) == 16
    assert {k: adult.count(k) for k in ("I", "II", "III", "IV")} == {"I": 5, "II": 3, "III": 6, "IV": 2}
    assert sorted(v[1] for v in key.values() if v[1]) == ["I", "II", "II", "II"]


def test_reader_matches_the_answer_key():
    assert {n: (v["adult"], v["pediatric"]) for n, v in T.read_list().items()} == answer_key()


def test_every_listed_campus_shows_the_published_levels(built):
    _, by_lic, props = built
    for name, (adult, ped) in answer_key().items():
        p = props[by_lic[CAMPUS_KEY[name][0]]]
        assert p["er"] is True, name
        assert (p["trauma_level"], p["trauma_pediatric"]) == (adult, ped), name


def test_no_other_hospital_shows_a_level(built):
    _, by_lic, props = built
    listed = {by_lic[lic] for lic, _ in CAMPUS_KEY.values()}
    shown = {i for i, p in props.items() if p.get("trauma_level") or p.get("trauma_pediatric")}
    assert shown == listed
    assert all("trauma_level" in p for p in props.values())
    for lic in NOT_LISTED:
        if lic in by_lic:
            assert props[by_lic[lic]]["trauma_level"] is None, lic


def test_negative_a_crosswalk_pointing_at_mary_black_is_caught(built):
    """A mutation: Spartanburg Medical Center mapped to its Mary Black campus passes the name-word guard,
    so only the campus key catches it."""
    campuses, _, _ = built
    cross = dict(T.read_crosswalk(), **{"Spartanburg Medical Center": "HTL-0946"})
    lv = T.levels(T.read_list(), cross, campuses)   # accepted by the build's own guards
    assert lv["HTL-0946"]["adult"] == "I"
    assert cross != {n: lic for n, (lic, _) in CAMPUS_KEY.items()}
    assert set(lv) != {lic for lic, _ in CAMPUS_KEY.values()}


def layer_row(lic):
    for f in json.loads(LAYER.read_text(encoding="utf-8"))["features"]:
        if f["attributes"]["LICENSE_NBR"] == lic:
            return f["attributes"]
    raise AssertionError(lic)


@pytest.mark.parametrize("lic,layer_ind,layer_level,shown", [
    ("HTL-0904", "Y", "III", None),   # Carolina Pines: the layer says a Level III trauma center; not on the list
    ("HTL-0937", "N", "I", None),     # Oconee Memorial: the layer has level I with indicator N; not on the list
    ("HTL-0417", "Y", "III", "II"),   # Rock Hill: the layer says III, the list II
    ("HTL-0044", "Y", "II", "III"),   # AnMed Medical Center: the layer says II, the list III
    ("HTL-0971", "N", None, "III"),   # MUSC Health Orangeburg: no level in the layer, list III
    ("HTL-0910", "N", None, "IV"),    # McLeod Seacoast
    ("HTL-0989", "N", None, "IV"),    # Tidelands Waccamaw
])
def test_the_list_rules_where_the_licensed_layer_disagrees(built, lic, layer_ind, layer_level, shown):
    _, by_lic, props = built
    a = layer_row(lic)
    assert (a["HSP_TRAUMA_CENTER_IND"], a["HSP_TRAUMA_CENTER_LEVEL"]) == (layer_ind, layer_level)
    assert lic in by_lic, "the campus is an emergency room on the map"
    assert props[by_lic[lic]]["trauma_level"] == shown


# ---- the reader and the crosswalk stop instead of guessing ----

CAMPUS = [{"license": "HTL-1", "name": "ALPHA MEDICAL CENTER"}, {"license": "HTL-2", "name": "BETA HOSPITAL"}]
PAGE = ("<h2>South Carolina Trauma Centers</h2><h3>Adult Level I Trauma Centers</h3><ul><li>Alpha Medical Center "
        "(Upstate Region)</li></ul><h3>Pediatric Level II Trauma Centers</h3><ul><li>Alpha Medical Center (Upstate "
        "Region)</li></ul>")


def write(tmp_path, html):
    p = tmp_path / "page.html"
    p.write_text(html, encoding="utf-8")
    return p


def test_reader_drops_the_region_and_joins_age_groups(tmp_path):
    assert T.read_list(write(tmp_path, PAGE)) == {"Alpha Medical Center": {"adult": "I", "pediatric": "II"}}


def test_no_saved_trauma_list_is_a_printed_skip_and_no_marks(tmp_path, capsys):
    assert T.load_if_present(CAMPUS, tmp_path / "missing.html") == {}
    assert "SKIP" in capsys.readouterr().out
    feats = [{"properties": {"id": "hospital:420001", "ccn": "420001", "er": True}}]
    out = H.add_trauma(feats, [{"ccn": "420001", "license": "HTL-1"}], {})
    assert (out[0]["properties"]["trauma_level"], out[0]["properties"]["trauma_pediatric"]) == (None, None)


def test_a_saved_list_the_reader_cannot_parse_still_stops(tmp_path):
    """negative: skipping is only for a file that is absent; a present page with no level headings is a hard stop"""
    with pytest.raises(T.TraumaError, match="no trauma level headings"):
        T.load_if_present(CAMPUS, write(tmp_path, "<h2>Trauma centers</h2><ul><li>x</li></ul>"))


def test_reader_stops_on_a_page_with_no_level_headings(tmp_path):
    with pytest.raises(T.TraumaError, match="no trauma level headings"):
        T.read_list(write(tmp_path, "<h2>Something else</h2><ul><li>x</li></ul>"))


def test_reader_stops_on_an_empty_level(tmp_path):
    with pytest.raises(T.TraumaError, match="lists no hospitals"):
        T.read_list(write(tmp_path, "<h3>Adult Level II Centers</h3><h3>Adult Level III Centers</h3><ul><li>x</li></ul>"))


def test_reader_stops_on_a_name_listed_twice(tmp_path):
    html = PAGE.replace("</ul><h3>Pediatric", "<li>Alpha Medical Center (Upstate Region)</li></ul><h3>Pediatric")
    with pytest.raises(T.TraumaError, match="listed twice"):
        T.read_list(write(tmp_path, html))


def test_a_listed_name_with_no_crosswalk_row_stops():
    with pytest.raises(T.TraumaError, match="no row"):
        T.levels({"Alpha Medical Center": {"adult": "I", "pediatric": None}}, {}, CAMPUS)


def test_a_crosswalk_row_the_list_lacks_stops():
    with pytest.raises(T.TraumaError, match="does not hold"):
        T.levels({}, {"Gamma": "HTL-1"}, CAMPUS)


def test_a_license_that_is_not_an_er_campus_stops():
    with pytest.raises(T.TraumaError, match="not an emergency room campus"):
        T.levels({"Alpha Medical Center": {"adult": "I", "pediatric": None}}, {"Alpha Medical Center": "HTL-9"}, CAMPUS)


def test_a_pair_with_no_shared_name_word_stops():
    with pytest.raises(T.TraumaError, match="share no name word"):
        T.levels({"Alpha Medical Center": {"adult": "I", "pediatric": None}}, {"Alpha Medical Center": "HTL-2"}, CAMPUS)


def test_add_trauma_reaches_medicare_rows_through_their_campus():
    feats = [{"properties": {"id": "hospital:420001", "ccn": "420001", "er": True}},
             {"properties": {"id": "hospital:HTL-2", "ccn": None, "license": "HTL-2", "er": True}},
             {"properties": {"id": "hospital:420009", "ccn": "420009", "er": False}}]
    campuses = [{"ccn": "420001", "license": "HTL-1"}, {"ccn": None, "license": "HTL-2"}, {"ccn": "420009", "license": "HTL-3"}]
    lv = {"HTL-1": {"adult": "II", "pediatric": None}, "HTL-3": {"adult": "I", "pediatric": "I"}}
    out = [(f["properties"]["trauma_level"], f["properties"]["trauma_pediatric"]) for f in H.add_trauma(feats, campuses, lv)]
    assert out == [("II", None), (None, None), (None, None)]


def test_page_copy_names_each_level_and_the_no_level_case():
    ex = json.loads((FM / "page" / "config" / "explainers.json").read_text(encoding="utf-8"))["trauma"]
    assert set(ex["levels"]) == {"I", "II", "III", "IV"} and set(ex["pediatric"]) == {"I", "II"}
    for k, t in ex["levels"].items():
        assert t.startswith(f"Level {k} trauma center: ")
    assert ex["none"].startswith("A hospital emergency room, not a designated trauma center")
    assert ex["source_url"] == T.TRAUMA_URL


def test_sources_panel_lists_the_trauma_list():
    rows = json.loads((DATA / "sources.json").read_text(encoding="utf-8"))
    assert any(r["url"] == T.TRAUMA_URL for r in rows)
