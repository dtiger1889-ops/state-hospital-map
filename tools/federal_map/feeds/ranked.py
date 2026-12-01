"""Ranked lists for the what-if view.

    PY tools/federal_map/feeds/ranked.py

No network. Reads the saved drive times to each emergency room's door, door_times.csv in
raw/shading-split-2026-11-29/door_times/ (routing.openstreetmap.de, pull_door_times.py), through
access.read_door_times, and writes page/data/er_ranked.json (data contract `er_ranked`):

    {"built": "YYYY-MM-DD", "doors": [door id, ...], "lists": {geoid: [[door index, minutes], ...]}}

Each neighborhood's doors are sorted by seconds, then key (the rule in access.build); minutes are
round(seconds / 60, 1), the rounding of tracts.geojson. The build stops, naming the neighborhood, when entry 1 or 2 of
a list differs from that neighborhood's n1, m1, n2, m2 in tracts.geojson, and naming the door when a door has no name.
"""
import datetime
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import access  # noqa: E402
import hospitals as hosp_feed  # noqa: E402

PAGE_DATA = hosp_feed.PAGE_DATA
OUT = PAGE_DATA / "er_ranked.json"
DOOR_TIMES = access.DOOR_TIMES


class RankedError(ValueError):
    pass


def rank(door_times):
    """{geoid: [(door id, seconds), ...]} nearest first; ties by key. Ids are "hospital:<key>"."""
    return {g: sorted(((f"hospital:{k}", s) for k, s in d.items()), key=lambda kv: (kv[1], kv[0]))
            for g, d in door_times.items()}


def listed_doors(door_times):
    """Every door id that is in any neighborhood's list."""
    return {f"hospital:{k}" for d in door_times.values() for k in d}


def build(door_times, tracts, names):
    """The er_ranked dict. tracts: {geoid: properties of tracts.geojson}; names: {door id: name}."""
    ranked = rank(door_times)
    doors = sorted({d for lst in ranked.values() for d, _ in lst})
    for d in doors:
        if not names.get(d):
            raise RankedError(f"door {d} has no name in hospitals.geojson or the border hospital list")
    index = {d: i for i, d in enumerate(doors)}
    lists = {}
    for g in sorted(ranked):
        lst = [[index[d], round(s / 60, 1)] for d, s in ranked[g]]
        t = tracts.get(g)
        if t is None:
            raise RankedError(f"neighborhood {g} has door times but is not in tracts.geojson")
        for k, (n, m) in enumerate((("n1", "m1"), ("n2", "m2"))):
            got = (doors[lst[k][0]], lst[k][1]) if k < len(lst) else (None, None)
            if got != (t[n], t[m]):
                raise RankedError(f"neighborhood {g}: entry {k + 1} of its list is {got} but tracts.geojson says "
                                  f"{(t[n], t[m])}")
        lists[g] = lst
    return {"built": datetime.date.today().isoformat(), "doors": doors, "lists": lists}


def read_tracts():
    data = json.loads((PAGE_DATA / "tracts.geojson").read_text(encoding="utf-8"))
    return {f["properties"]["geoid"]: f["properties"] for f in data["features"]}


def read_names():
    """{door id: name}: South Carolina emergency rooms from hospitals.geojson, border ones from the CMS NC/GA files."""
    data = json.loads((PAGE_DATA / "hospitals.geojson").read_text(encoding="utf-8"))
    names = {f["properties"]["id"]: f["properties"]["name"] for f in data["features"] if f["properties"].get("er")}
    for hid, b in hosp_feed.read_border_info().items():
        names.setdefault(hid, b["name"])
    return names


def main():
    try:
        door_times = access.read_door_times(DOOR_TIMES)
        out = build(door_times, read_tracts(), read_names())
    except (OSError, ValueError) as e:
        print(f"STOP: {e}")
        return 1
    OUT.write_text(json.dumps(out, separators=(",", ":")) + "\n", encoding="utf-8")
    sizes = [len(v) for v in out["lists"].values()]
    print(f"{len(out['lists']):,} neighborhoods, {len(out['doors'])} doors, lists of {min(sizes)} to {max(sizes)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
