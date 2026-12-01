"""Draw the South Carolina header icon once.

    PY tools/sc_data/icon/build_sc_icon.py [--out <svg>] [--tokens <tokens.json>]

Writes tools/sc_data/icon/sc-palmetto.svg: a round background, South Carolina's outline on it in the flag blue, a white
palmetto inside the outline. viewBox 0 0 64 64, no text, no outside references, under 4 KB (the script stops, exit 1,
when the file would be larger).

- Every look value is a `site_icon.*` token in tools/federal_map/page/config/tokens.json (blue, tree, disc, ring,
  ring_width, outline_tolerance in viewBox units, inset = how much of the disc's radius the state's box reaches,
  tree_height as a share of the state's height, header_px, show_crescent). A change is a token edit and a rerun.
- Outline: the state shape (FIPS 45) of the us-atlas 3.0.1 states file saved by the senators map
  (raw/senators-map-2026-11-13/states-albers-10m.json, U.S. Census Bureau shapes already projected to
  Albers USA), read by sc_outline.mjs with the pinned topojson-client; kept to its largest piece and simplified with
  shapely so it reads at 20 px.
- Palmetto: drawn here from simple shapes (a curved trunk and seven fronds), not copied from any flag artwork.
"""
import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

from shapely.affinity import affine_transform
from shapely.geometry import shape
from shapely.ops import polylabel

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = HERE / "sc-palmetto.svg"
TOKENS = ROOT / "tools" / "federal_map" / "page" / "config" / "tokens.json"
sys.path.insert(0, str(ROOT / "tools"))
from sc_data import paths  # noqa: E402

TOPO = paths.RAW_ROOT / "senators-map-2026-11-13" / "states-albers-10m.json"
BUNDLE = ROOT / "tools" / "senators_map" / "page" / "vendor" / "d3-topo.min.js"
NEEDED = ("blue", "tree", "disc", "ring", "ring_width", "outline_tolerance", "inset", "tree_height", "header_px",
          "show_crescent")
MAX_BYTES = 4096
SIZE = 64


def f(v):
    """A coordinate with at most one decimal, no trailing zero."""
    s = f"{v:.1f}"
    return s[:-2] if s.endswith(".0") else s


def ring_path(coords):
    pts = list(coords)[:-1]
    return "M" + "L".join(f"{f(x)} {f(y)}" for x, y in pts) + "Z"


def palmetto(cx, top, height):
    """Path data for a palmetto whose crown sits at (cx, top + 0.3 * height) and whose trunk ends at top + height."""
    crown_y = top + 0.3 * height
    base_y = top + height
    h = height
    # trunk: a slight curve, wider at the base
    tw0, tw1 = 0.075 * h, 0.045 * h
    trunk = (f"M{f(cx - tw0)} {f(base_y)}"
             f"Q{f(cx - 0.06 * h)} {f((crown_y + base_y) / 2)} {f(cx - tw1)} {f(crown_y)}"
             f"L{f(cx + tw1)} {f(crown_y)}"
             f"Q{f(cx + 0.02 * h)} {f((crown_y + base_y) / 2)} {f(cx + tw0)} {f(base_y)}Z")
    fronds = []
    # angle from straight up (degrees), length as a share of the height, how far the tip droops
    for ang, length, droop in ((-100, 0.36, 0.10), (-62, 0.38, 0.05), (-28, 0.34, 0.0), (0, 0.30, 0.0),
                               (28, 0.34, 0.0), (62, 0.38, 0.05), (100, 0.36, 0.10)):
        a = math.radians(ang)
        L = length * h
        tx, ty = cx + math.sin(a) * L, crown_y - math.cos(a) * L + droop * h
        # the frond's width at its middle, either side of the line from crown to tip
        mx, my = (cx + tx) / 2, (crown_y + ty) / 2
        dx, dy = tx - cx, ty - crown_y
        n = math.hypot(dx, dy) or 1
        px, py = -dy / n, dx / n
        w = 0.09 * h
        fronds.append(f"M{f(cx)} {f(crown_y)}Q{f(mx + px * w)} {f(my + py * w - 0.04 * h)} {f(tx)} {f(ty)}"
                      f"Q{f(mx - px * w)} {f(my - py * w - 0.04 * h)} {f(cx)} {f(crown_y)}Z")
    return trunk + "".join(fronds)


def crescent(x, y, r):
    return (f"M{f(x - r)} {f(y)}A{f(r)} {f(r)} 0 0 0 {f(x + r)} {f(y)}"
            f"A{f(r * 1.25)} {f(r * 1.25)} 0 0 1 {f(x - r)} {f(y)}Z")


def outline(tolerance):
    """South Carolina's largest piece as a shapely polygon in viewBox units (not yet placed)."""
    p = subprocess.run(["node", str(HERE / "sc_outline.mjs"), str(TOPO), str(BUNDLE)], capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit(f"build_sc_icon: outline helper failed: {p.stderr.strip()}")
    geom = shape(json.loads(p.stdout))
    if geom.geom_type == "MultiPolygon":
        geom = max(geom.geoms, key=lambda g: g.area)
    return geom


def build(tokens):
    t = tokens["site_icon"]
    missing = [k for k in NEEDED if k not in t]
    if missing:
        raise SystemExit(f"build_sc_icon: site_icon tokens missing: {', '.join(missing)}")
    c = SIZE / 2
    rw = float(t["ring_width"])
    R = c - rw / 2 - 0.5  # the ring's centre line, inside the 64 box
    state = outline(t["outline_tolerance"])
    minx, miny, maxx, maxy = state.bounds
    w, h = maxx - minx, maxy - miny
    # the state's box reaches `inset` of the disc's inner radius at its corners
    half_diag = math.hypot(w, h) / 2
    s = (R - rw / 2) * float(t["inset"]) / half_diag
    ox, oy = c - s * (minx + w / 2), c - s * (miny + h / 2)
    state = affine_transform(state, [s, 0, 0, s, ox, oy]).simplify(float(t["outline_tolerance"]), preserve_topology=True)
    sminx, sminy, smaxx, smaxy = state.bounds
    # the palmetto sits on the point deepest inside the state
    centre = polylabel(state, tolerance=0.1)
    th = (smaxy - sminy) * float(t["tree_height"])
    tree = palmetto(centre.x, centre.y - th * 0.42, th)
    extra = ""
    if t["show_crescent"]:
        extra = f'<path fill="{t["tree"]}" d="{crescent(sminx + 0.2 * (smaxx - sminx), sminy + 0.25 * (smaxy - sminy), 2.2)}"/>'
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {SIZE}" width="{t["header_px"]}" '
           f'height="{t["header_px"]}">'
           f'<circle cx="{f(c)}" cy="{f(c)}" r="{f(R)}" fill="{t["disc"]}" stroke="{t["ring"]}" stroke-width="{f(rw)}"/>'
           f'<path fill="{t["blue"]}" d="{ring_path(state.exterior.coords)}"/>'
           f'<path fill="{t["tree"]}" d="{tree}"/>{extra}</svg>\n')
    return svg


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--tokens", default=str(TOKENS))
    a = ap.parse_args(argv)
    tokens = json.loads(Path(a.tokens).read_text(encoding="utf-8"))
    svg = build(tokens)
    size = len(svg.encode("utf-8"))
    if size > MAX_BYTES:
        print(f"build_sc_icon: {size} bytes, over the {MAX_BYTES} byte budget; raise site_icon.outline_tolerance")
        return 1
    Path(a.out).write_text(svg, encoding="utf-8")
    print(f"build_sc_icon: wrote {a.out} ({size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
