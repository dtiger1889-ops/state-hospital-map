"""Tests for the tract table feed and the pulls."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

FEEDS = Path(__file__).resolve().parents[1] / "feeds"
TOOLS = str(Path(__file__).resolve().parents[2])
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)


def load_feed(name):
    sys.path.insert(0, str(FEEDS))
    spec = importlib.util.spec_from_file_location(name, FEEDS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_rerun_keeps_each_unchanged_files_pulled_date(tmp_path):
    pull = load_feed("pull_access")
    a, b = "a" * 64, "b" * 64
    (tmp_path / "SOURCES.md").write_text(
        "| file | URL | rows | bytes | sha256 | pulled |\n|---|---|---|---|---|---|\n"
        f"| same.csv | u | 1 | 2 | {a} | 2026-11-20 |\n| changed.csv | u | 1 | 2 | {a} | 2026-11-20 |\n", encoding="utf-8")
    manifest = {"same.csv": {"url": "u", "rows": 1, "bytes": 2, "sha256": a},
                "changed.csv": {"url": "u", "rows": 1, "bytes": 2, "sha256": b}}
    pull.write_sources(manifest, raw=tmp_path)
    text = (tmp_path / "SOURCES.md").read_text(encoding="utf-8")
    assert f"| same.csv | u | 1 | 2 | {a} | 2026-11-20 |" in text
    assert f"| changed.csv | u | 1 | 2 | {b} | 2026-11-20 |" not in text


def test_saved_pull_is_not_refetched(tmp_path, monkeypatch):
    from sc_data import cache
    pull = load_feed("pull_access")
    dest = tmp_path / "CenPop.txt"
    dest.write_bytes(b"STATEFP,COUNTYFP\n45,001\n")
    manifest = {"CenPop.txt": {"sha256": cache.sha256_file(dest), "bytes": dest.stat().st_size,
                               "rows": 1, "url": "u"}}

    def must_not_fetch(url):
        raise AssertionError("downloaded over a saved file")

    monkeypatch.setattr(cache, "_open", must_not_fetch)
    entry = cache.fetch("https://example.invalid/x", dest, manifest, "whole file")
    assert entry["sha256"] == cache.sha256_file(dest)
    assert dest.read_bytes() == b"STATEFP,COUNTYFP\n45,001\n"
    # the derived-file helper also leaves a matching file alone
    assert pull.save_once(dest, b"changed", manifest, "u", 1, "f") is False
    assert dest.read_bytes() == b"STATEFP,COUNTYFP\n45,001\n"


# ---- step 4: the tract table ----

CENTERS = ("﻿STATEFP,COUNTYFP,TRACTCE,POPULATION,LATITUDE,LONGITUDE\n"
           "45,001,000100,1000,34.0,-81.0\n"
           "45,001,000200,500,34.1,-81.1\n"
           "45,001,000300,200,34.2,-81.2\n"
           "45,001,000400,300,34.3,-81.3\n")
HOSP = {"45001000100": ["420004", "420087"], "45001000200": ["420009"]}


def fixture_tracts(tmp_path):
    access = load_feed("access")
    p = tmp_path / "c.txt"
    p.write_text(CENTERS, encoding="utf-8")
    centers = access.read_centers(p)
    cut = {
        "45001000100": [("45001000100", 0.0), ("45001000200", 600.0)],
        "45001000200": [("45001000200", 0.0), ("45001000100", 900.0)],
        "45001000300": [("45001000100", 1200.0)],
        # 45001000400 has no rows at all
    }
    return access, access.build(centers, cut, HOSP)


def by_id(tracts):
    return {t["geoid"]: t for t in tracts}


def test_population_sums(tmp_path):
    access, tracts = fixture_tracts(tmp_path)
    assert sum(t["pop"] for t in tracts) == 2000


def test_second_is_not_closer_and_differs(tmp_path):
    access, tracts = fixture_tracts(tmp_path)
    for t in tracts:
        if t["m1"] is not None and t["m2"] is not None:
            assert t["m2"] >= t["m1"]
            assert t["n2"] != t["n1"]
    t1 = by_id(tracts)["45001000100"]
    # two hospitals in one tract: the lower CCN is first, the other second at the same time
    assert (t1["n1"], t1["m1"], t1["n2"], t1["m2"]) == ("hospital:420004", 0.0, "hospital:420087", 0.0)


def test_null_patterns_allowed_only(tmp_path):
    access, tracts = fixture_tracts(tmp_path)
    for t in tracts:
        pat = (t["n1"] is None, t["m1"] is None, t["n2"] is None, t["m2"] is None)
        assert pat in {(True, True, True, True), (False, False, True, True), (False, False, False, False)}


def test_tract_with_no_rows_is_all_null(tmp_path):
    access, tracts = fixture_tracts(tmp_path)
    t = by_id(tracts)["45001000400"]
    assert (t["n1"], t["m1"], t["n2"], t["m2"], t["closer_than_pct"]) == (None, None, None, None, None)


def test_tract_reaching_one_hospital_keeps_first(tmp_path):
    access = load_feed("access")
    p = tmp_path / "c.txt"
    p.write_text(CENTERS, encoding="utf-8")
    cut = {"45001000300": [("45001000200", 1200.0)]}
    tracts = access.build(access.read_centers(p), cut, HOSP)
    t = by_id(tracts)["45001000300"]
    assert (t["n1"], t["m1"], t["n2"], t["m2"]) == ("hospital:420009", 20.0, None, None)


def test_repeated_tract_id_stops_naming_it(tmp_path):
    access = load_feed("access")
    p = tmp_path / "c.txt"
    p.write_text(CENTERS + "45,001,000100,5,34.0,-81.0\n", encoding="utf-8")
    with pytest.raises(access.AccessError, match="45001000100"):
        access.read_centers(p)


def test_real_tract_file_follows_the_rules():
    f = Path(__file__).resolve().parents[1] / "page" / "data" / "tracts.geojson"
    if not f.exists():
        pytest.skip("tracts.geojson not built")
    feats = json.loads(f.read_text(encoding="utf-8"))["features"]
    assert sum(x["properties"]["pop"] for x in feats) == 5118425
    for x in feats:
        p = x["properties"]
        pat = (p["n1"] is None, p["m1"] is None, p["n2"] is None, p["m2"] is None)
        assert pat in {(True, True, True, True), (False, False, True, True), (False, False, False, False)}
        if p["m2"] is not None:
            assert p["m2"] >= p["m1"] and p["n2"] != p["n1"]


# ---- drive-time fix audit finding 1: missing door times stop the build, never fall back to OpenTimes ----

def door_fixture(tmp_path):
    access = load_feed("access")
    p = tmp_path / "c.txt"
    p.write_text(CENTERS, encoding="utf-8")
    cut = {"45001000100": [("45001000100", 0.0), ("45001000200", 600.0)],
           "45001000200": [("45001000200", 0.0), ("45001000100", 900.0)]}
    return access, access.read_centers(p), cut


def test_door_times_replace_opentimes_and_own_tract_is_not_zero(tmp_path):
    access, centers, cut = door_fixture(tmp_path)
    door = {"45001000100": {"420004": 300.0, "420009": 720.0}, "45001000200": {"420009": 240.0}}
    t = {x["geoid"]: x for x in access.build(centers, cut, HOSP, door)}
    assert (t["45001000100"]["n1"], t["45001000100"]["m1"]) == ("hospital:420004", 5.0)
    assert (t["45001000100"]["n2"], t["45001000100"]["m2"]) == ("hospital:420009", 12.0)
    assert t["45001000200"]["m1"] == 4.0


def test_tract_missing_from_door_times_stops_the_build(tmp_path):
    access, centers, cut = door_fixture(tmp_path)
    with pytest.raises(ValueError, match="45001000200"):
        access.build(centers, cut, HOSP, {"45001000100": {"420004": 300.0}})


def test_missing_door_times_file_stops_the_build(tmp_path):
    access = load_feed("access")
    with pytest.raises(OSError):
        access.read_door_times(tmp_path / "absent.csv")


def test_origin_with_no_route_stays_no_route(tmp_path):
    access, centers, cut = door_fixture(tmp_path)
    f = tmp_path / "door_times.csv"
    f.write_text("origin_id,ccn,duration_sec\n45001000100,420004,300\n45001000200,420009,\n", encoding="utf-8")
    door = access.read_door_times(f)
    assert door == {"45001000100": {"420004": 300.0}, "45001000200": {}}
    t = {x["geoid"]: x for x in access.build(centers, cut, HOSP, door)}
    # the router found no road: no route, not the OpenTimes 0.0 to its own tract
    assert t["45001000200"]["n1"] is None and t["45001000200"]["m1"] is None
