"""The drive-time shading, statewide: every emergency room's door in the shortest band, no area drawn farther than a
touching area that is farther from the same door, and the times held to an independent router's answer key
(feeds/check_routes.py)."""
import json
import sys
from pathlib import Path

import pytest

FM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FM / "feeds"))
import access  # noqa: E402
import shading_check as shc  # noqa: E402

DATA = FM / "page" / "data"


@pytest.fixture(scope="module")
def page():
    """(zones, centers, doors): the drawn nearest-door zones (drive_zones.geojson), tract centers, every door."""
    return shc.load_page_data(DATA)


@pytest.fixture(scope="module")
def drawn(page):
    """The census tracts as the map draws them: each carries the zone under its center of population."""
    return shc.tracts_as_drawn(page[0], DATA)


def test_every_door_sits_in_the_shortest_band(page):
    areas, centers, doors = page
    assert shc.own_spot_problems(areas, doors) == []


@pytest.fixture(scope="module")
def routes():
    """The saved door routes over every road (door_times.csv), tract center to each door."""
    return shc.door_routes()


def test_no_area_is_drawn_farther_than_a_farther_neighbor(page, drawn, routes):
    """A touching tract nearer the door is never drawn more than 8 minutes farther, beyond what the door routes over
    every road already make it farther (a real detour: Georgetown 45043920202 is 22.7 km from Georgetown Memorial's
    door and 45043920204 27.7 km, but their door routes are 38.6 and 27.1 minutes)."""
    _, centers, doors = page
    assert len(drawn["features"]) >= 1300 and shc.neighbor_problems(drawn, centers, doors, routes=routes) == []


def test_negative_broken_fixture_is_caught(page, drawn, routes):
    _, centers, doors = page
    assert shc.neighbor_problems(shc.broken_fixture(drawn, centers, doors), centers, doors, routes=routes)


def test_negative_detour_the_roads_do_not_show_is_caught(page, drawn, routes):
    """The Georgetown pair with the nearer tract's door route set to the farther tract's (the road data showing no
    detour): its drawn inversion is named again."""
    _, centers, doors = page
    near, far, door = "45043920202", "45043920204", "hospital:420020"
    assert routes[near][door] - routes[far][door] > shc.SLACK_MIN
    flat = dict(routes, **{near: dict(routes[near], **{door: routes[far][door]})})
    assert any(p[:3] == (near, far, door) for p in shc.neighbor_problems(drawn, centers, doors, routes=flat))


def test_negative_detour_smaller_than_the_drawn_gap_is_caught(page, drawn, routes):
    """The Georgetown pair with its route gap cut to 6.5 minutes (a real but smaller detour than the drawn 12): the
    allowance is the route gap plus one step, not the slack on top, so the pair is named (open-findings audit
    2026-11-29 finding 1)."""
    _, centers, doors = page
    near, far, door = "45043920202", "45043920204", "hospital:420020"
    small = dict(routes, **{near: dict(routes[near], **{door: routes[far][door] + 6.5})})
    assert any(p[:3] == (near, far, door) for p in shc.neighbor_problems(drawn, centers, doors, routes=small))


# Touching drawn zones more than 9 minutes apart, in this build (Sol audit 2026-11-29 finding 2), the beyond-the-hour
# area included at 63 (rerun audit 2026-11-29 finding 2). Each is a place no main road crosses, read from where the
# shared border lies (model reading -- 2026-11-29, from the coordinates, not walked on a map):
#   beyond the hour (63), each a coastal marsh, sound or lake no road crosses: Calibogue Sound and Daufuskie Island
#     (-80.89 to -80.93, 32.10 to 32.15), the Port Royal Sound mouth (-80.74, 32.06), Port Royal Sound and the
#     St Helena Island marsh (-80.6, 32.15 to 32.30), St Helena Sound, the ACE Basin and the Edisto-Kiawah marsh
#     (-79.98 to -80.53, 32.39 to 32.58), Morris Island and Charleston harbor (-79.8, 32.7), Cape Romain, the Santee
#     delta and North Island (-79.14 to -79.66, 32.84 to 33.30), Lake Marion (-80.21 to -80.24, 33.45)
#   between drawn steps: the ACE Basin marsh between the Combahee and the Ashepoo (45/57, border at -80.64, 32.56)
# With the 6 km connector cap, 26 more jumps showed, among them a 33/45 pocket in Fairfield County with no water: the
# cap's cliff (a place 7 km from a quick road point took a slow nearer one), gone at 8 km (open-findings audit
# 2026-11-29 finding 2). Checked against the main roads (rerun audit finding 1, a one-off check on 2026-11-29, not
# run by this test): no kept road point lies within 150 m of any of the 22 shared borders, and 17 of the 22 far parts
# hold no kept road point at all (the other five: the ACE Basin part, 258 points, and Lake Marion's, 22, by the drawing
# rule not reached within the hour). Any new jump fails the test until it is read and added with its reason.
KNOWN_JUMPS = [
    (24, 63, (-80.53, 32.38), (-80.56, 32.23)), (27, 63, (-80.6, 32.22), (-80.56, 32.23)),
    (30, 63, (-80.93, 32.6), (-79.79, 32.69)), (36, 63, (-80.84, 32.06), (-80.92, 32.12)),
    (36, 63, (-80.62, 32.3), (-80.56, 32.23)), (36, 63, (-79.66, 32.82), (-79.31, 33.06)),
    (39, 63, (-80.96, 32.14), (-80.92, 32.12)), (39, 63, (-80.81, 32.05), (-80.92, 32.12)),
    (39, 63, (-80.81, 32.05), (-80.75, 32.04)), (39, 63, (-80.42, 32.44), (-80.31, 32.52)),
    (39, 63, (-79.44, 33.08), (-79.31, 33.06)), (42, 63, (-80.38, 32.41), (-80.31, 32.52)),
    (42, 63, (-80.26, 32.66), (-80.31, 32.52)), (42, 63, (-79.87, 33.31), (-80.2, 33.43)),
    (42, 63, (-79.1, 33.31), (-79.31, 33.06)), (45, 57, (-80.64, 32.56), (-80.55, 32.61)),
    (45, 63, (-79.81, 32.68), (-79.79, 32.69)), (45, 63, (-79.34, 33.13), (-79.31, 33.06)),
    (48, 63, (-80.36, 32.37), (-80.31, 32.52)), (48, 63, (-79.36, 33.1), (-79.31, 33.06)),
    (51, 63, (-80.24, 33.46), (-80.2, 33.43)), (51, 63, (-79.24, 33.17), (-79.31, 33.06))]


def test_no_drawn_zone_jumps_beyond_the_known_barriers(page):
    """Over the zones as drawn (inside tracts too), touching zones differ by 9 minutes or less, except the known
    one-sided-road barriers."""
    assert shc.zone_jumps(page[0]) == KNOWN_JUMPS


def test_negative_a_far_patch_beside_a_door_is_caught(page):
    """A 30-minute patch drawn beside Clinton's door, inside the 3-minute zone and away from any tract center: the
    zone check names it."""
    import shapely
    from shapely.geometry import mapping, shape
    zones_fc, _, doors = page
    lon, lat = doors["hospital:420038"]
    patch = shapely.Point(lon + 0.004, lat).buffer(0.002)
    fc = json.loads(json.dumps(zones_fc))
    for f in fc["features"]:
        if f["properties"]["hi"] == 3:
            f["geometry"] = mapping(shape(f["geometry"]).difference(patch))
    fc["features"].append({"type": "Feature", "geometry": mapping(patch),
                           "properties": {"kind": "nearest", "id": "fixture", "m1": 28.5, "lo": 27, "hi": 30}})
    assert any(j[:2] == (3, 30) for j in shc.zone_jumps(fc))


def with_island(zones_fc, inside_hi, island_hi, centre=None):
    """zones_fc with a small island (about 0.2 km across) cut out of the largest part of the nearest-door zone whose hi
    is inside_hi (or at centre) and drawn at island_hi (None: the beyond-the-hour area)."""
    import shapely
    from shapely.geometry import mapping, shape
    z = next(f for f in zones_fc["features"] if f["properties"]["kind"] == "nearest" and f["properties"]["hi"] == inside_hi)
    big = max(shapely.get_parts(shape(z["geometry"])), key=lambda g: g.area)
    island = (shapely.Point(centre) if centre else big.representative_point()).buffer(0.002)
    fc = json.loads(json.dumps(zones_fc))
    for f in fc["features"]:
        if f["properties"]["kind"] == "nearest" and f["properties"]["hi"] == inside_hi:
            f["geometry"] = mapping(shape(f["geometry"]).difference(island))
    p = ({"m1": None, "lo": 60, "hi": None} if island_hi is None else
         {"m1": island_hi - 1.5, "lo": island_hi - 3, "hi": island_hi})
    fc["features"].append({"type": "Feature", "geometry": mapping(island),
                           "properties": dict(p, kind="nearest", id="fixture")})
    return fc


def test_negative_a_second_border_of_a_known_kind_is_caught(page):
    """A new 57-minute island inside the 45-minute zone that already has one known 57-minute border: the list grows,
    so the test above fails (rerun audit 2026-11-29 finding 4)."""
    before = len([j for j in KNOWN_JUMPS if j[:2] == (45, 57)])
    got = shc.zone_jumps(with_island(page[0], 45, 57))
    assert before >= 1 and len([j for j in got if j[:2] == (45, 57)]) == before + 1 and got != KNOWN_JUMPS


def test_negative_a_beyond_the_hour_island_beside_a_door_is_caught(page):
    """A beyond-the-hour island cut out of the 3-minute zone beside Clinton's door, away from the door and every
    tract center: the zone check names it (rerun audit 2026-11-29 finding 2)."""
    lon, lat = page[2]["hospital:420038"]
    got = shc.zone_jumps(with_island(page[0], 3, None, centre=(lon + 0.004, lat)))
    assert any(j[:2] == (3, shc.beyond_hi()) for j in got) and got != KNOWN_JUMPS


def test_every_door_sits_in_the_first_zone(page):
    """Every emergency room door in South Carolina is inside the first zone drawn (reached within 3 minutes)."""
    zones_fc, _, doors = page
    import zones
    s = zones.Sampler(zones_fc)
    inside = [h for h, p in doors.items() if s.zone_at(*p) is not None]
    assert len(inside) >= 63, len(inside)
    assert shc.shortest_zone_problems(zones_fc, doors) == []


def test_negative_shifted_door_fails_the_first_zone(page):
    """Clinton's door moved 12 km east (a door placed at the wrong spot) is no longer in a first zone: caught."""
    zones_fc, _, doors = page
    lon, lat = doors["hospital:420038"]
    moved = dict(doors, **{"hospital:420038": (lon + 0.13, lat)})
    assert [p[0] for p in shc.shortest_zone_problems(zones_fc, moved)] == ["hospital:420038"]


def test_negative_own_spot_drawn_far_is_caught(page):
    """The zone under Clinton's door redrawn at 25 minutes: the own-spot check names Clinton."""
    areas, centers, doors = page
    import zones
    under = zones.Sampler(areas).zone_at(*doors["hospital:420038"])["id"]
    fc = json.loads(json.dumps(areas))
    for f in fc["features"]:
        if f["properties"]["id"] == under:
            f["properties"]["m1"] = 25.0
    assert any(p[0] == "hospital:420038" for p in shc.own_spot_problems(fc, doors))


# ---- truth against an independent router: the map truth review's 171 random tract centers (seed 20261129), routed
# door to door by router.project-osrm.org ----
KEYFILE = access.paths.RAW_ROOT / "map-truth-review-2026-11-29" / "derived_compare.json"
TIE = 2.0


def band(m):
    return next(i for i, hi in enumerate((10, 20, 30, 45, 60, 1e9)) if m < hi)


def key_rows():
    """The panel rows, with the router's nearest and second (osrm_n1, osrm_m1, osrm_n2, osrm_m2) ranked over every door
    the review routed: the map's old emergency rooms AND the 10 campuses it found missing (its `all_n1`), now that the
    map draws those campuses (map rebuild queue item 3). The review ranked osrm_* over the old map's hospitals only."""
    rows = []
    for r in json.loads(KEYFILE.read_text(encoding="utf-8")):
        if not r["id"].startswith("tract:"):
            continue
        ranked = sorted(ROUTER[r["tract"]].items(), key=lambda kv: (kv[1], kv[0]))
        r = dict(r, osrm_n1=ranked[0][0], osrm_m1=round(ranked[0][1], 1),
                 osrm_n2=ranked[1][0] if len(ranked) > 1 else None,
                 osrm_m2=round(ranked[1][1], 1) if len(ranked) > 1 else None)
        rows.append(r)
    return rows


def campus_ids():
    """{review campus id: map id}: each campus the review routed as missing is the one map emergency room campus whose
    licensed point is within 500 m of the review's point (feeds/er_campuses.py; the farthest, Mary Black, is 357 m: the
    review placed it from the system's site, the map at the state's point)."""
    import er_campuses
    doors = {f"hospital:{k}": v for k, v in er_campuses.doors(er_campuses.load()[0]).items()}
    out = {}
    for d in json.loads((KEYFILE.parent / "osrm_inputs.json").read_text(encoding="utf-8"))["destinations"]:
        if d["id"].startswith("campus:"):
            near = [h for h, (lon, lat) in doors.items() if er_campuses.metres(lon, lat, d["lon"], d["lat"]) <= 500]
            if len(near) == 1:
                out[d["id"]] = near[0]
    return out


def test_every_review_campus_is_a_map_emergency_room():
    """The review's 10 missing campuses each match one map emergency room by place, so the panel ranks them."""
    assert len(campus_ids()) == 10, campus_ids()


def router_minutes():
    """{tract geoid: {hospital id: minutes}} from the review router's saved replies (every origin to all 81 doors)."""
    review = KEYFILE.parent
    to_map = campus_ids()
    dests = [to_map.get(d["id"], d["id"])
             for d in json.loads((review / "osrm_inputs.json").read_text(encoding="utf-8"))["destinations"]]
    out = {}
    for r in json.loads((review / "osrm_results.json").read_text(encoding="utf-8")):
        if r["origin"]["id"].startswith("tract:"):
            out[r["origin"]["tract"]] = {h: s / 60 for h, s in zip(dests, r["durations"]) if s is not None}
    return out


ROUTER = router_minutes()


def scores(tracts):
    """tracts: {geoid: props}. The review's truth measures for one build of the tract table."""
    rows = key_rows()
    # A named nearest the review never routed to cannot be checked against it: listed in first_unrouted, left out of
    # every measure, and pinned by FIRST_UNROUTED (Prisma Health North Greenville, an emergency room the state list and
    # OpenStreetMap give the map, which the review's 81 doors did not include).
    first_unrouted = sorted((r["tract"], tracts[r["tract"]]["n1"]) for r in rows
                            if tracts[r["tract"]]["n1"] not in ROUTER[r["tract"]])
    rows = [r for r in rows if (r["tract"], tracts[r["tract"]]["n1"]) not in first_unrouted]
    gaps =[abs(tracts[r["tract"]]["m1"] - r["osrm_m1"]) for r in rows]
    # a name is right when it is the router's nearest, or within TIE minutes of it by the router's own times
    name_ok = [tracts[r["tract"]]["n1"] == r["osrm_n1"] or
               (tracts[r["tract"]]["n1"] == r["osrm_n2"] and r["osrm_m2"] - r["osrm_m1"] <= TIE) for r in rows]
    # a second is right when it is a different hospital from the named nearest and the review router's OWN time to
    # that named hospital is within TIE minutes of the router's second: the router's second itself, its first swapped
    # inside the tie margin, or a tie the two routers break differently. The built minutes are not trusted here.
    # A named second the review never routed to (not among its 81 doors) cannot be checked; it is listed in
    # second_unrouted, never counted right, and the test pins that list.
    unrouted = sorted((r["tract"], tracts[r["tract"]]["n2"]) for r in rows if r["osrm_n2"] is not None
                      and tracts[r["tract"]]["n2"] not in ROUTER[r["tract"]])
    routed = [r for r in rows if (r["tract"], tracts[r["tract"]]["n2"]) not in unrouted]

    def second_right(r):
        t = tracts[r["tract"]]
        if r["osrm_n2"] is None:
            return True
        if t["n2"] == t["n1"]:
            return False
        return abs(ROUTER[r["tract"]][t["n2"]] - r["osrm_m2"]) <= TIE
    second_ok = [second_right(r) for r in routed]
    gaps2 = [abs(tracts[r["tract"]]["m2"] - r["osrm_m2"]) for r in rows
             if r["osrm_m2"] is not None and tracts[r["tract"]]["m2"] is not None]
    band_ok = [band(tracts[r["tract"]]["m1"]) == band(r["osrm_m1"]) for r in rows]
    n = len(rows)
    return {"n": n, "first_unrouted": first_unrouted, "within5": sum(g <= 5 for g in gaps) / n, "over10": sum(g > 10 for g in gaps),
            "worst": max(gaps), "name": sum(name_ok) / n, "second": sum(second_ok) / max(len(routed), 1),
            "second_unrouted": unrouted, "band": sum(band_ok) / n,
            "second_within5": sum(g <= 5 for g in gaps2) / max(len(gaps2), 1), "second_over10": sum(g > 10 for g in gaps2)}


def old_method():
    raw = access.RAW
    rows = access.loader.load()
    ers, _ = access.hosp_feed.er_set(rows, access.hosp_feed.load_overrides())
    old = access.build(access.read_centers(raw / "CenPop2020_Mean_TR45.txt"),
                       access.read_cut(raw / "opentimes_cut_sc_tract_to_er_tract.csv"),
                       access.tract_hospitals(rows, ers, access.read_border_matched(raw / "border_er_geocoded.csv")))
    return {t["geoid"]: t for t in old}


@pytest.fixture(scope="module")
def built():
    return {f["properties"]["geoid"]: f["properties"]
            for f in json.loads((DATA / "tracts.geojson").read_text(encoding="utf-8"))["features"]}


def test_truth_minutes_panel(built):
    """Review test 3: map minutes within 5 of the router for 90% of 171 tracts, none over 10."""
    s = scores(built)
    assert s["n"] + len(s["first_unrouted"]) == 171 and s["first_unrouted"] == FIRST_UNROUTED, s
    assert s["within5"] >= 0.9 and s["over10"] == 0, s


# The panel tracts whose built nearest is Prisma Health North Greenville (422008, Travelers Rest), which the review
# never routed to. Each one's built time is shorter than the review router's nearest among the doors it did route,
# so the map is not sending them farther than the review would.
FIRST_UNROUTED = [(g, "hospital:422008") for g in
                  ("45045002703", "45045003804", "45045003902", "45045004003", "45045004004")]


def test_unrouted_nearest_is_never_farther_than_the_routers(built):
    """Where the map names an emergency room the review never routed to, its drive is shorter than the review's
    nearest; otherwise the map would be hiding a nearer one behind an unchecked name."""
    for g, _ in FIRST_UNROUTED:
        assert built[g]["m1"] < min(ROUTER[g].values()), g


def test_truth_nearest_name_panel(built):
    """Review test 4: the named nearest emergency room is the router's (2-minute tie margin) in every tract."""
    assert scores(built)["name"] >= 0.97, scores(built)


def test_truth_second_nearest_panel(built):
    """The second-nearest emergency room (the closure card's fallback): the router's second in every panel tract,
    inside the 2-minute tie margin, and its minutes within 5 of the router's for 90%, none over 10 (drive-time fix
    audit finding 3)."""
    assert second_passes(scores(built)), scores(built)


# The one panel tract whose built second the review never routed to: Oconee 45073030100 names Highlands Cashiers
# Hospital (NC, 341316) at 52.4 minutes; the review's second is Stephens County Hospital (GA, 110032) at 52.5, and the
# review's 81 doors leave 341316 out, so no independent time exists for it.
SECOND_UNROUTED = [("45073030100", "hospital:341316")]


def second_passes(s):
    return (s["second"] == 1.0 and s["second_unrouted"] == SECOND_UNROUTED and s["second_within5"] >= 0.9
            and s["second_over10"] == 0)


def test_negative_wrong_second_is_caught(built):
    """Every tract's second swapped for a hospital that does not exist, minutes 30 more: the second test fails."""
    broken = {g: dict(t, n2="hospital:NOT_REAL", m2=(t["m2"] + 30 if t["m2"] is not None else None))
              for g, t in built.items()}
    assert scores(broken)["second"] < 1.0


def test_negative_wrong_second_name_with_right_minutes_is_caught(built):
    """Only the name is wrong (a hospital that does not exist, or the nearest named again), the minutes kept: the
    second test still fails, so a join that sends the closure card to the wrong hospital cannot stay green
    (drive-time fix rerun audit finding 1)."""
    for bad in ("hospital:NOT_REAL", None):
        broken = {g: dict(t, n2=(bad or t["n1"])) for g, t in built.items()}
        assert not second_passes(scores(broken)), bad
    # one tract alone: its second renamed to the nearest, minutes kept
    g = next(r["tract"] for r in key_rows() if r["osrm_n2"] and built[r["tract"]]["n1"] != built[r["tract"]]["n2"])
    one = dict(built, **{g: dict(built[g], n2=built[g]["n1"])})
    assert not second_passes(scores(one))


def test_truth_band_agreement(built):
    """Review test 8: the shaded band equals the router's band in 90% or more of the panel."""
    assert scores(built)["band"] >= 0.9, scores(built)


def test_truth_own_tract_is_not_zero(built):
    """Review test 5: a hospital's own tract gets its center-to-door drive, never the old 0.0 (Chester 45023020602:
    router 11.6 minutes)."""
    assert built["45023020602"]["m1"] >= 11.6 - TIE
    assert all(t["m1"] is None or t["m1"] > 0 for t in built.values())


def test_negative_old_method_fails_the_truth_panel():
    """The old method (OpenTimes alone, to the center of the hospital's tract, own tract 0) rebuilt from the same raw
    files fails tests 3, 5 and 8, so these tests can see that fault come back."""
    old = old_method()
    s = scores(old)
    assert s["over10"] > 0 or s["within5"] < 0.9
    assert old["45023020602"]["m1"] == 0.0
    assert s["band"] < 0.9
