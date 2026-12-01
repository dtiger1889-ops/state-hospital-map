"""The first-open rule and the what-if sums, in Python (the page's logic.js does the same in the browser).

The reference the tests and the probe compare the page against: `first_open` and `what_if` are the same rules as
`HM.firstOpen` and `HM.whatIf` in page/logic.js. No network, nothing written.

Each neighborhood carries its ranked list of timed doors (page/data/er_ranked.json). With a closed set, its emergency
room is the first entry not in the set; a neighborhood whose first entry is open does not change. `people`,
`pushed`, `added_min` and `far_min` are the rules of hospitals.reliance, stretched from "the second entry" to "the
first open entry", so one closed door gives the numbers hospitals.geojson holds.
"""
import json
import sys
from pathlib import Path

PAGE_DATA = Path(__file__).resolve().parents[1] / "page" / "data"
OVER = 30  # minutes: "over 30 minutes from an emergency room"


def first_open(entries, closed):
    """entries: [[door index, minutes], ...] nearest first; closed: set of door indexes. {i, door, min} for the first
    entry not closed (i is its place in the list, 0 = nearest), or None when every entry is closed."""
    for i, (door, minutes) in enumerate(entries):
        if door not in closed:
            return {"i": i, "door": door, "min": minutes}
    return None


def read_ranked():
    return json.loads((PAGE_DATA / "er_ranked.json").read_text(encoding="utf-8"))


def read_tracts():
    """{geoid: properties of tracts.geojson plus lon, lat}"""
    out = {}
    for f in json.loads((PAGE_DATA / "tracts.geojson").read_text(encoding="utf-8"))["features"]:
        p = dict(f["properties"])
        p["lon"], p["lat"] = f["geometry"]["coordinates"]
        out[p["geoid"]] = p
    return out


def what_if(ranked, tracts, closed_ids):
    """Data contract `whatif_result`. ranked: the er_ranked dict; tracts: {geoid: properties with pop (and lon, lat for
    `dest`)}; closed_ids: door ids ("hospital:<key>"). A closed id that is not in the lists changes nothing."""
    doors = ranked["doors"]
    index = {d: i for i, d in enumerate(doors)}
    closed = {index[d] for d in closed_ids if d in index}
    changed, out_tracts = {}, []
    people = pushed = out_people = 0
    for geoid, entries in ranked["lists"].items():
        if not entries or entries[0][0] not in closed:
            continue
        pop = tracts[geoid]["pop"]
        was, was_min = entries[0]
        new = first_open(entries, closed)
        people += pop
        if new is None:
            out_people += pop
            out_tracts.append(geoid)
            changed[geoid] = {"to": None, "min": None, "was": doors[was], "was_min": was_min, "depth": len(entries)}
            if was_min <= OVER:
                pushed += pop
            continue
        changed[geoid] = {"to": doors[new["door"]], "min": new["min"], "was": doors[was], "was_min": was_min,
                          "depth": new["i"]}
        if was_min <= OVER and new["min"] > OVER:
            pushed += pop
    answered = [(g, c) for g, c in changed.items() if c["to"] is not None]
    wpop = sum(tracts[g]["pop"] for g, _ in answered)
    added = (round(sum(tracts[g]["pop"] * (c["min"] - c["was_min"]) for g, c in answered) / wpop, 1)
             if wpop else None)
    far = max((c["min"] for _, c in answered), default=None)
    groups = {}
    for g, c in answered:
        groups.setdefault(c["to"], []).append(g)
    dest = []
    for to, gs in groups.items():
        n = sum(tracts[g]["pop"] for g in gs)
        row = {"to": to, "people": n,
               "added_min": round(sum(tracts[g]["pop"] * (changed[g]["min"] - changed[g]["was_min"]) for g in gs) / n, 1)
               if n else None}
        if all("lon" in tracts[g] for g in gs) and n:
            row["lon"] = sum(tracts[g]["lon"] * tracts[g]["pop"] for g in gs) / n
            row["lat"] = sum(tracts[g]["lat"] * tracts[g]["pop"] for g in gs) / n
        dest.append(row)
    dest.sort(key=lambda r: (-r["people"], r["to"]))
    return {"closed": sorted(closed_ids), "people": people, "pushed": pushed, "added_min": added, "far_min": far,
            "out_people": out_people, "out_tracts": sorted(out_tracts), "changed": changed, "dest": dest}


if __name__ == "__main__":
    ids = sys.argv[1:]
    if not ids:
        sys.exit("usage: whatif.py hospital:<key> [hospital:<key> ...]")
    r = what_if(read_ranked(), read_tracts(), ids)
    print({k: v for k, v in r.items() if k not in ("changed", "dest")}, f"{len(r['changed'])} neighborhoods changed")
