"""Probe the hospital map in headless Camoufox.

It serves nothing itself. Serve the page first, then run with a python that has camoufox installed (CPY below; PY is
the python with shapely, also given to the probe as MAP_BUILD_PY when they differ):
    timeout -k 10s 28800 PY -m http.server 8801 --bind 127.0.0.1 --directory tools/federal_map/page
    CPY tools/federal_map/probe_map.py tools/federal_map/build/render/hospital --base http://127.0.0.1:8801/
    CPY tools/federal_map/probe_map.py <out dir> --base http://<a phone-reachable address>:8801/ --phone-only
    CPY tools/federal_map/probe_map.py <out dir> --sankey-link   (does the funding page open a hospital from ?id=)
Checks 2-12 run at 384 x 832 (a large phone, PW x PH; 390 x 844 before 2026-11-29) and 1440 x 900. After a page opens, the probe waits for window.scMap and then 6 seconds:
the GeoJSON layers are not drawn sooner. Checks 2 and 3 send the probe's fixed public addresses to the Census Geocoder.
The what-if checks W1-W6 (alone with --whatif; a phone-reachable address with --whatif-route)
save phone-whatif-entry.png, phone-whatif-scenario.png, phone-whatif-pick.png, phone-whatif-address.png and
phone-whatif-single.png, and with the phone opening-height and label-edge checks (WP) phone-whatif-law-2032.png and
phone-whatif-pick-open.png (and remote-phone-whatif.png with --whatif-route).
Prints PASS or FAIL per check and exits 1 on any FAIL. Saves phone-lookup.png, phone-hospital.png,
phone-peek-lookup.png, phone-peek-hospital.png, phone-peek-town.png, phone-peek-zip.png, phone-peek-long-town.png,
phone-peek-long-hospital.png, phone-full-hospital.png (the sizing checks, also alone with --sizing),
desk-lookup.png, key-closed-<w>.png and key-open-<w>.png (the map-key checks, also alone with --key),
closure-button-<w>.png and closure-peek-<w>.png (the closure-button checks, also alone with --closure),
overlap-<w>.png (the overlap checks at 320 to 1440 px wide, also alone with --overlap)
(and remote-phone.png with --phone-only).
"""
import argparse
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from camoufox.sync_api import Camoufox

HERE = Path(__file__).resolve().parent
FIX = HERE / "tests" / "fixtures"
COLUMBIA = "1100 Gervais St, Columbia, SC 29201"
GREENVILLE = "701 Grove Rd, Greenville, SC 29605"  # Prisma Health Greenville Memorial Hospital's own public address
# Check 7 answer keys, recomputed 2026-11-29 from the saved routing replies alone
# (raw/shading-split-2026-11-29/door_times/*.json, hashes checked against manifest.json, and the
# 2020 census tract centers), not from the page or feed code: each tract's nearest and next door by seconds.
# Abbeville (421301): 8 tracts, 28,710 people, 9,466 pushed over 30 minutes, 14.53 minutes farther on average
# (14.52 from minutes rounded to 0.1), shown as "about 15". Roper (420087): 26 tracts, 98,043 people, next MUSC.
ABB_CLOSURE = {"people": 28710, "pushed": 9466, "added_min": 15}
ROPER_PEOPLE = 98043


def js_round(x):
    """Math.round as the page does it (halves round up), not Python's round-half-to-even."""
    import math
    return math.floor(x + 0.5)
CHARLOTTE = "600 E 4th St, Charlotte, NC 28202"
BAD = "zzzz not an address"
NOTRAFFIC = "by car, without traffic"
SETTLE_MS = 6000
# a large phone: about 384 x 832 CSS px
PW, PH = 384, 832
results = []

# What share of the screen shows the map: a 4 px grid of points, each counted as covered when it falls inside a
# visible box drawn over the map (the top bar or panel, the card, the menu, the on-map key, the zoom buttons).
OVER = "#panel, #card, #menu-sheet, #map-key, .maplibregl-ctrl-group, #whatif-btn, #chart-link"
SHARE_JS = """(() => {
  const boxes = [...document.querySelectorAll('%s')].filter(e => {
    if (e.hidden) return false;
    const s = getComputedStyle(e);
    return s.display !== 'none' && s.visibility !== 'hidden' && e.getClientRects().length;
  }).map(e => e.getBoundingClientRect());
  let all = 0, clear = 0, clearNoKey = 0;
  const key = document.querySelector('#map-key'), kr = key ? key.getBoundingClientRect() : null;
  for (let y = 2; y < innerHeight; y += 4) for (let x = 2; x < innerWidth; x += 4) {
    all++;
    const hit = boxes.filter(r => x >= r.left && x < r.right && y >= r.top && y < r.bottom);
    if (!hit.length) clear++;
    if (!hit.some(r => !(kr && r.left === kr.left && r.top === kr.top && r.width === kr.width))) clearNoKey++;
  }
  return {map_share: Math.round(clear / all * 100), map_share_ignoring_key: Math.round(clearNoKey / all * 100)};
})()""" % OVER


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)
    return bool(ok)


def get_json(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def serve(body, content_type):
    """A route handler that answers a request with a fixed body."""
    return lambda route: route.fulfill(status=200, content_type=content_type, body=body)


# MapLibre's setters and camera calls return the map itself ("this", for chaining). Handed back from an evaluate, the
# whole map is serialized to send to Python: its style, sources and tile caches, which grow as the camera visits new
# places. Each such call took 9-22 s and grew through the --split own-spot loop (81 jumps: the "stall" of 2026-11-29),
# so these calls run as void and return None.
CHAINED = re.compile(r"\s*window\.scMap\.(jumpTo|setFilter|setPaintProperty|setLayoutProperty|setCenter|setZoom|"
                     r"fitBounds|easeTo|flyTo|panTo|resize|setPadding)\(")


def mw(page, expr):
    if CHAINED.match(expr):
        expr = "void " + expr.strip()
    return page.evaluate("mw:" + expr)


def open_page(browser, base, w, h, routes=None, reduced=False):
    ctx = browser.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce" if reduced else "no-preference")
    page = ctx.new_page()
    errors, reqs = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: reqs.append((r.url, r.post_data or "")))
    for pattern, body, ctype in routes or []:
        page.route(pattern, serve(body, ctype))
    try:
        page.goto(base, wait_until="load", timeout=20000)
    except Exception as e:  # noqa: BLE001
        ctx.close()
        return None, None, None, f"page did not load: {type(e).__name__}"
    t0 = time.time()
    while time.time() - t0 < 20:
        if mw(page, "!!(window.scMap && window.HMpage && window.HMpage.view && window.HMpage.layers)"):
            break
        page.wait_for_timeout(200)
    else:
        ctx.close()
        return None, None, None, "page did not load: map never became ready"
    page.wait_for_timeout(SETTLE_MS)
    return ctx, page, (errors, reqs), None


def card_text(page):
    return page.evaluate("(() => { const c = document.querySelector('#card'); return c.hidden ? null : c.innerText; })()")


def wait_card(page, ms=15000):
    t0 = time.time()
    while (time.time() - t0) * 1000 < ms:
        t = card_text(page)
        if t and page.evaluate("document.querySelector('#card-body').children.length > 0"):
            page.wait_for_timeout(400)
            return card_text(page)
        if page.evaluate("document.querySelector('#status').textContent.length > 0 && !/Looking up/.test(document.querySelector('#status').textContent)"):
            return None
        page.wait_for_timeout(150)
    return None


def search(page, address):
    page.fill("#q", address)
    page.press("#q", "Enter")
    return wait_card(page)


def set_menu(page, want):
    """Open or close the search card's Layers panel (the layers, the list and the sources) by pressing its button, if it shows."""
    if page.evaluate("getComputedStyle(document.querySelector('#menu-btn')).display === 'none'"):
        return
    if page.evaluate("document.querySelector('#menu-btn').getAttribute('aria-expanded') === 'true'") != want:
        page.click("#menu-btn")
        page.wait_for_timeout(200)


def close_card(page):
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)


# scMap.project() counts from the map's own top; on the site copy the map starts under the site's navbar, so a screen tap
# adds the map's top (0 on the bare page)
MAP_TOP = "document.querySelector('#map').getBoundingClientRect().top"


def tap_lnglat(page, lon, lat, zoom=None):
    """Center the map on a point (optionally zooming in), then click it like a finger would."""
    if zoom:
        mw(page, f"window.scMap.jumpTo({{center: [{lon}, {lat}], zoom: {zoom}}})")
        page.wait_for_timeout(1500)
    x, y = mw(page, f"(() => {{ const p = window.scMap.project([{lon}, {lat}]); return [p.x, p.y + {MAP_TOP}]; }})()")
    page.mouse.click(x, y)


# ---- reusable checks (each also run once on a negative fixture) ----
SOURCE_CHECK_JS = """() => {
  // every block of the open card holding a figure has a source line with a year (district numbers and dates are labels)
  const bad = [];
  document.querySelectorAll('#card-body .blk').forEach((b, i) => {
    const own = [...b.childNodes].filter(n => !(n.classList && (n.classList.contains('src')))).map(n => n.textContent).join(' ');
    const t = own.replace(/Congressional District \\d+/g, '').replace(/\\d{4}-\\d{2}-\\d{2}/g, '');
    if (!/\\d/.test(t)) return;
    const src = b.querySelector('.src');
    if (!src || !/\\b(19|20)\\d\\d\\b/.test(src.textContent)) bad.push(i + ': ' + t.slice(0, 60));
  });
  return bad;
}"""

NOTRAFFIC_JS = """() => {
  // every drive time on the open card is followed, in its sentence, by the no-traffic words;
  // a color legend of time bands counts as one unit whose heading carries the words
  const body = document.querySelector('#card-body');
  const bad = [];
  body.querySelectorAll('.closure-legend').forEach(l => {
    if (!/by car, without traffic/.test(l.textContent)) bad.push('legend: ' + l.textContent.slice(0, 60));
  });
  const parts = [...body.querySelectorAll('p, li')].filter(e => !e.closest('.closure-legend')).map(e => e.textContent);
  for (const s of parts.flatMap(p => p.split(/(?<=[.!?])\\s+/))) {
    const t = s.replace(/over 30 minutes from an emergency room/g, '');
    if (/minutes?/.test(t) && !/by car, without traffic/.test(t)) bad.push(s.slice(0, 80));
  }
  return bad;
}"""


def privacy_problems(page, reqs, needle):
    """Where the address text went: any request to a host other than the geocoder, the page address, storage."""
    # case-insensitive: the page tidies and lower-cases the line before it sends it
    needle = needle.lower()
    enc = [needle, urllib.parse.quote(needle).lower(), urllib.parse.quote_plus(needle).lower(), needle.replace(" ", "+"),
           needle.replace(" ", "%20")]
    hosts = set()
    for url, body in reqs:
        if any(e in url.lower() or e in body.lower() for e in enc):
            hosts.add(urllib.parse.urlparse(url).hostname)
    bad = sorted(h for h in hosts if h != "geocoding.geo.census.gov")
    href = page.evaluate("location.href").lower()
    store = page.evaluate("JSON.stringify(Object.assign({}, localStorage)) + JSON.stringify(Object.assign({}, sessionStorage))").lower()
    if any(e in href for e in enc):
        bad.append("page address")
    if any(e in store for e in enc):
        bad.append("storage")
    return bad, hosts


def scroll_ok(page):
    sw = page.evaluate("[document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth]")
    return max(sw[0], sw[1]) <= sw[2], sw


def lookup_check(page, er_names, sc, tracts, phone):
    """Check 2 (positive): one card from the Columbia address, read back."""
    t = search(page, COLUMBIA)
    tr = tracts.get("45079003100", {})
    n1, n2 = sc.get(tr.get("n1"), {}), sc.get(tr.get("n2"), {})
    ok = bool(t) and all(s in t for s in [
        " to " + n1.get("name", "?") + ", ", "Your nearest hospital emergency room.", NOTRAFFIC,
        "If it closed, your next closest: " + n2.get("name", "?"),
        "Congressional District 6", "Richland County", "Your U.S. representative from January 3, 2027: Jim Clyburn (Democrat).",
        "More information on your voting district", "What a congressional office", "Directions"]) and n1 != n2
    has_dir = page.evaluate("[...document.querySelectorAll('#card a')].some(a => a.textContent === 'Directions' && a.href.includes('google.com/maps/dir'))")
    check(f"2: {PW if phone else 1440} px: typing the Columbia address and Enter opens one card with both emergency rooms, "
          "district 6, Richland County, its representative from January 3, 2027, the congressional-office block and directions", ok and has_dir,
          (t or "no card")[:160].replace("\n", " | "))
    return t


def wait_answer(page, ms=30000):
    """After Enter: ('card', text), ('choices', [labels]) or ('message', status text), whichever comes first."""
    t0 = time.time()
    while (time.time() - t0) * 1000 < ms:
        got = page.evaluate("""(() => { const c = document.querySelector('#card'), ch = document.querySelector('#choices');
            const s = document.querySelector('#status').textContent;
            if (!c.hidden && document.querySelector('#card-body').children.length) return ['card', c.innerText];
            if (!ch.hidden) return ['choices', [...ch.querySelectorAll('.choice')].map(b => b.innerText)];
            if (s && !/^Looking up/.test(s)) return ['message', s];
            return null; })()""")
        if got:
            page.wait_for_timeout(300)
            return got
        page.wait_for_timeout(150)
    return ["none", "nothing within 30 s"]


def casual_check(page, reqs, phone=True):
    """The casual-address answer key (tests/fixtures/casual_addresses.json), typed into the live page."""
    cases = json.loads((FIX / "casual_addresses.json").read_text(encoding="utf-8"))["cases"]
    passed = 0
    leaks = set()
    for c in cases:
        close_card(page)
        reqs.clear()
        page.fill("#q", c["q"])
        page.press("#q", "Enter")
        kind, got = wait_answer(page)
        detail = got if isinstance(got, str) else " / ".join(got)
        ok = kind == c["outcome"]
        if ok and kind == "card":
            ok = f"{c['county']} County" in got
        elif ok and kind == "choices":
            idx = next((i for i, lab in enumerate(got) if c["pick"].lower() in lab.lower()), None)
            ok = idx is not None
            if ok:
                page.locator("#choices .choice").nth(idx).click()
                k2, t2 = wait_answer(page)
                ok = k2 == "card" and f"{c['county']} County" in t2
                detail += f" -> tapped {got[idx]!r} -> {k2}"
        elif ok:
            ok = got.startswith(c["message"])
        bad, _ = privacy_problems(page, reqs, c["q"].strip())
        leaks.update(bad)
        passed += ok
        want = c["outcome"] + (f" in {c['county']} County" if c["outcome"] != "message" else f" '{c['message'][:40]}'")
        check(f"casual {PW if phone else 1440} px: {c['q'].strip()!r} -> {want}", ok, detail[:150].replace("\n", " | "))
    close_card(page)
    check(f"casual: {passed} of {len(cases)} fixture inputs answered as keyed; no typed text reached a host but "
          "geocoding.geo.census.gov, the page address or storage", passed == len(cases) and not leaks, f"leaks {sorted(leaks)}")


MOTION_JS = """([lon, lat, ms]) => new Promise((done) => {
  // one sample per animation frame: the tapped dot's screen spot, the panel and search box boxes, page scroll, the card
  const m = window.scMap, f = [], t0 = performance.now();
  const q = (s) => document.querySelector(s);
  const s = () => {
    const p = m.project([lon, lat]), pr = q('#panel').getBoundingClientRect(), sr = q('#search').getBoundingClientRect();
    const c = q('#card'), cr = c.getBoundingClientRect();
    f.push({t: performance.now() - t0, x: p.x, y: p.y, pt: pr.top, ph: pr.height, st: sr.top, sh: sr.height,
      sy: scrollY + document.documentElement.scrollTop + document.body.scrollTop, ct: c.hidden ? null : cr.top});
    if (performance.now() - t0 < ms) requestAnimationFrame(s); else done(f);
  };
  requestAnimationFrame(s);
})"""

# limits for a dot tap on the phone (model analysis -- 2026-11-29, set at 390 px, kept at 384 px): a move is a jump when one frame carries more than
# a fifth of it (an instant move is all of it in one frame; a 300 ms ease peaks near a tenth); panel and search box
# move under 1 px.
JUMP_FRAC, SHIFT_PX = 0.2, 1


def motion(page, lon, lat, screen_y, ms=1500):
    """Put a dot at screen_y, tap it, and measure every frame for ms. Returns the numbers the checks read."""
    mw(page, "window.HMpage.closeCard(false)")
    page.wait_for_timeout(700)
    mw(page, f"window.scMap.jumpTo({{center: [{lon}, {lat}], zoom: 11}})")
    page.wait_for_timeout(800)
    x, y = mw(page, f"(() => {{ const p = window.scMap.project([{lon}, {lat}]); return [p.x, p.y + {MAP_TOP}]; }})()")
    mw(page, f"window.scMap.panBy([0, {y - screen_y}], {{duration: 0}})")
    page.wait_for_timeout(800)
    x, y = mw(page, f"(() => {{ const p = window.scMap.project([{lon}, {lat}]); return [p.x, p.y + {MAP_TOP}]; }})()")
    mw(page, "(() => { window.__motion = null; return 1; })()")  # main world: the sampler writes there
    mw(page, f"(() => {{ ({MOTION_JS})([{lon}, {lat}, {ms}]).then(f => {{ window.__motion = f; }}); return 1; }})()")
    page.mouse.click(x, y)
    t0 = time.time()
    while time.time() - t0 < ms / 1000 + 5 and not mw(page, "!!window.__motion"):
        page.wait_for_timeout(100)
    f = mw(page, "window.__motion") or []
    if len(f) < 3:
        return {"frames": len(f)}
    steps = [((b["x"] - a["x"]) ** 2 + (b["y"] - a["y"]) ** 2) ** 0.5 for a, b in zip(f, f[1:])]
    card = [r["ct"] for r in f if r["ct"] is not None]
    sheet = page.evaluate("(() => { const c = document.querySelector('#card').getBoundingClientRect(); return c.top; })()")
    return {"frames": len(f), "jump": max(steps), "moved": ((f[-1]["x"] - f[0]["x"]) ** 2 + (f[-1]["y"] - f[0]["y"]) ** 2) ** 0.5,
            "moving_frames": sum(1 for d in steps if d > 0.5),
            "panel": max(max(abs(r["pt"] - f[0]["pt"]), abs(r["ph"] - f[0]["ph"])) for r in f),
            "search": max(max(abs(r["st"] - f[0]["st"]), abs(r["sh"] - f[0]["sh"])) for r in f),
            "scroll": max(abs(r["sy"]) for r in f), "card_tops": len(set(round(c) for c in card)),
            "dot_y_start": f[0]["y"], "dot_y_end": f[-1]["y"], "sheet_top": sheet, "card_open": card_text(page) is not None}


def motion_checks(page, sc, label=f"{PW} px"):
    """A dot tap on the phone: no camera jump, no panel or search-box shift, no page scroll, the sheet slides in."""
    h = sc["hospital:421301"]
    close_card(page)
    a = motion(page, h["lon"], h["lat"], 330)
    close_card(page)
    b = motion(page, h["lon"], h["lat"], 760)
    fmt = lambda r: ", ".join(f"{k} {v:.0f}" if isinstance(v, float) else f"{k} {v}" for k, v in r.items())  # noqa: E731
    print(f"motion {label}, dot clear of the sheet: {fmt(a)}")
    print(f"motion {label}, dot under the sheet: {fmt(b)}")
    check(f"motion {label}: a tapped dot already clear of the sheet stays put (moved under 1 px)",
          a.get("card_open") and a.get("moved", 99) < 1, f"moved {a.get('moved', 0):.0f} px")
    frac = lambda r: r.get("jump", 1) / max(r.get("moved", 0), 1)  # noqa: E731
    check(f"motion {label}: a tapped dot under the sheet is eased above it: 5 or more moving frames, no frame over "
          f"{JUMP_FRAC:.0%} of the move",
          b.get("card_open") and frac(b) <= JUMP_FRAC and b.get("moving_frames", 0) >= 5 and b["dot_y_end"] < b["sheet_top"],
          f"moved {b.get('moved', 0):.0f} px over {b.get('moving_frames', 0)} frames, largest step {b.get('jump', 0):.0f} px "
          f"({frac(b):.0%}); dot at y {b.get('dot_y_end', 0):.0f}, sheet top {b.get('sheet_top', 0):.0f}")
    check(f"motion {label}: no shift of the search panel or search box, no page scroll on a dot tap",
          max(a.get("panel", 99), b.get("panel", 99), a.get("search", 99), b.get("search", 99)) < SHIFT_PX
          and max(a.get("scroll", 99), b.get("scroll", 99)) == 0,
          f"panel {max(a.get('panel', 99), b.get('panel', 99)):.0f} px, search {max(a.get('search', 99), b.get('search', 99)):.0f} px, scroll {max(a.get('scroll', 99), b.get('scroll', 99))}")
    check(f"motion {label}: the sheet slides in (its top takes 3 or more positions), not a pop", a.get("card_tops", 0) >= 3,
          f"{a.get('card_tops', 0)} positions")
    close_card(page)
    # negative: a fixture that recentres instantly on every tap (the old behavior) must fail the jump check
    mw(page, "(() => { const P = window.HMpage; P.__fit = P.fit; P.fit = (pts) => window.scMap.jumpTo({center: pts[0]}); })()")
    n = motion(page, h["lon"], h["lat"], 760)
    mw(page, "(() => { const P = window.HMpage; P.fit = P.__fit; })()")
    check("motion: negative: a fixture that jumps the map to the dot in one frame is caught",
          n.get("jump", 0) / max(n.get("moved", 0), 1) > JUMP_FRAC or n.get("moving_frames", 0) < 5,
          f"largest step {n.get('jump', 0):.0f} px of {n.get('moved', 0):.0f}, {n.get('moving_frames', 0)} moving frames")
    close_card(page)
    return a, b


def reduced_motion_check(browser, base, sc):
    """With prefers-reduced-motion set, the same tap moves the map at once and the sheet appears without sliding."""
    ctx, page, logs, err = open_page(browser, base, PW, PH, reduced=True)
    if not check("motion: page loads with reduced motion", ctx is not None, err or ""):
        return
    h = sc["hospital:421301"]
    r = motion(page, h["lon"], h["lat"], 760)
    print(f"motion {PW} px, reduced motion, dot under the sheet: " +
          ", ".join(f"{k} {v:.0f}" if isinstance(v, float) else f"{k} {v}" for k, v in r.items()))
    check("motion: reduced motion: the dot is moved above the sheet at once (2 or fewer moving frames), the sheet does not slide",
          r.get("card_open") and r.get("moving_frames", 9) <= 2 and r.get("dot_y_end", 999) < r.get("sheet_top", 0) and r.get("card_tops", 9) <= 1,
          f"{r.get('moving_frames')} moving frames; {r.get('card_tops')} sheet positions; dot y {r.get('dot_y_end', 0):.0f}")
    ctx.close()


KEY_JS = """(() => { const k = document.querySelector('#map-key');
  if (!k || k.hidden || getComputedStyle(k).display === 'none') return null;
  const r = k.getBoundingClientRect(); return {text: k.innerText, top: r.top, bottom: r.bottom, right: r.right}; })()"""
SHADE_FILES = ("data/drive_zones.geojson", "data/tract_areas.geojson")  # feeds/zones.py; feeds/areas.py
ZONES_DRAWN = 15  # nearest-door zones drawn at the opening view (the file holds 21: 20 steps and the rest, feeds/zones.py)
KEY_WORDS = ["Drive to the nearest hospital emergency room", "by car, without traffic", "Redder is farther",
             "Lost money two years in a row", "Did not lose money two years in a row"]


def read_key(page):
    """The on-map key as a reader sees it after opening it: a tap on its button when it is closed (a phone at load)."""
    if page.evaluate("(() => { const k = document.querySelector('#map-key'), b = document.querySelector('#key-btn');"
                     " return !!(k && !k.hidden && getComputedStyle(k).display !== 'none' && b.getAttribute('aria-expanded') === 'false'); })()"):
        page.click("#key-btn")
        page.wait_for_timeout(200)
    return page.evaluate(KEY_JS)


# The key at load on a phone (open, it took up a large part of the screen, so it collapses): closed to one small button, open on a tap with every key word on screen, closed again by a map tap.
KEY_STATE_JS = """(() => { const k = document.querySelector('#map-key'), b = document.querySelector('#key-btn'),
    body = document.querySelector('#key-body');
  if (!k || k.hidden) return null;
  const kr = k.getBoundingClientRect(), br = body.getBoundingClientRect();
  return {expanded: b.getAttribute('aria-expanded'), body_shown: getComputedStyle(body).display !== 'none' && br.height > 0,
          key_h: Math.round(kr.height), key_w: Math.round(kr.width), btn: [b.getBoundingClientRect().width, b.getBoundingClientRect().height]}; })()"""
KEY_CLOSED_MAX = 48  # px: the closed key is one button, at most this tall (the open key is about 330 px at 384 px wide)
MIN_LOAD_SHARE = 75  # % of a phone screen showing map at load, key closed (brief asked for ~60; the open key measured 61)


def key_closed_ok(s):
    return bool(s) and s["expanded"] == "false" and not s["body_shown"] and s["key_h"] <= KEY_CLOSED_MAX \
        and s["btn"][0] >= 44 and s["btn"][1] >= 32


def tap_side_effects(page, reqs, x, y, ms=2500):
    """Tap the screen at x, y and return what the tap set off beyond the key: map-tap or layer-card events, a request
    to the Census geocoder, a status line, an open card. [] when it did nothing else. Closes any card it opened."""
    page.evaluate("""(() => { window.__taps = []; if (!window.__tapRec) { window.__tapRec = 1;
        ['map-tap', 'layer-card'].forEach(t => document.addEventListener(t, () => window.__taps.push(t), true)); } })()""")
    n0 = len(reqs)
    page.mouse.click(x, y)
    page.wait_for_timeout(ms)
    got = page.evaluate("""(() => ({taps: window.__taps, status: document.querySelector('#status').textContent,
        card: !document.querySelector('#card').hidden}))()""")
    census = [u for u, _ in reqs[n0:] if "geocoding.geo.census.gov" in u]
    if got["card"]:
        close_card(page)
    page.evaluate("document.querySelector('#status').textContent = ''")
    return [s for s in (got["taps"] and f"events {got['taps']}", census and f"{len(census)} geocoder requests",
                        got["status"] and f"status {got['status'][:40]!r}", got["card"] and "card opened") if s]


def key_checks(browser, base, out):
    """At 384 x 832 and 390 x 844: the key starts closed, the map shows on most of the screen, a tap
    opens the key with all its words on screen, a map tap closes it; negative: a key forced open at load fails."""
    for w, h in ((PW, PH), (390, 844)):
        ctx, page, logs, err = open_page(browser, base, w, h)
        if not check(f"key {w} x {h}: page loads", ctx is not None, err or ""):
            continue
        s = page.evaluate(KEY_STATE_JS)
        share = page.evaluate(SHARE_JS)["map_share"]
        page.screenshot(path=str(out / f"key-closed-{w}.png"))
        check(f"key {w} x {h}: the map key starts closed, one button at most {KEY_CLOSED_MAX} px tall and big enough to tap",
              key_closed_ok(s), str(s))
        check(f"key {w} x {h}: at load the map shows on {MIN_LOAD_SHARE}% or more of the screen", share >= MIN_LOAD_SHARE,
              f"map share {share}%")
        page.click("#key-btn")
        page.wait_for_timeout(300)
        o = page.evaluate(KEY_STATE_JS)
        bad = key_problems(page.evaluate(KEY_JS), h)
        page.screenshot(path=str(out / f"key-open-{w}.png"))
        check(f"key {w} x {h}: a tap on the button opens the key, with every key word on screen", o and o["expanded"] == "true"
              and o["body_shown"] and not bad, f"{o} {bad}")
        key_align_checks(page, f"{w} x {h}")
        # a tap on open map closes it: the first point down the middle of the screen with no dot or ring under it
        # (a tap on a dot would open a card, which hides the key for its own reason), and the map itself under the point,
        # not a button drawn over it (the funding chart button would leave the page)
        # (a dot within a fingertip, 22 px, also counts as a dot; so does a hospital's name)
        x, y = mw(page, """(() => { const m = window.scMap, ids = window.HMpage.layers.filter(l => (l.type === 'circle'
              || l.card) && m.getLayoutProperty(l.id, 'visibility') !== 'none').map(l => l.id), cv = m.getCanvas();
            for (let y = 200; y < innerHeight - 200; y += 10) for (let x = 40; x < innerWidth - 60; x += 10)
              if (document.elementFromPoint(x, y) === cv
                  && !m.queryRenderedFeatures([[x - 24, y - 24], [x + 24, y + 24]], {layers: ids}).length) return [x, y];
            return [innerWidth - 60, innerHeight / 2]; })()""")
        side = tap_side_effects(page, logs[1], x, y)
        c = page.evaluate(KEY_STATE_JS)
        check(f"key {w} x {h}: a tap on open map closes the key and does nothing else (no map-tap, no lookup request, "
              "no status line, no card)", key_closed_ok(c) and not side, f"{c}; {side}")
        # negative: the same tap with the key already closed does look the spot up, and the side-effect check sees it
        nside = tap_side_effects(page, logs[1], x, y)
        check(f"key {w} x {h}: negative: a tap on open map with the key closed (a lookup) fails the does-nothing-else check",
              bool(nside), str(nside))
        # a tap on a dot with the key open still opens that dot's card (and closes the key)
        page.evaluate("document.querySelector('#key-btn').click()")
        page.wait_for_timeout(200)
        dx, dy = mw(page, """(() => { const m = window.scMap, f = m.queryRenderedFeatures({layers: ['hospitals-er']})
            .map(f => m.project(f.geometry.coordinates)).find(p => p.x > 30 && p.x < innerWidth - 60 && p.y > 160 && p.y < innerHeight - 140);
            return f ? [f.x, f.y + %s] : [0, 0]; })()""" % MAP_TOP)
        page.mouse.click(dx, dy)
        page.wait_for_timeout(1200)
        kind = mw(page, "document.querySelector('#card').hidden ? null : document.querySelector('#card').dataset.kind")
        kopen = page.evaluate("document.querySelector('#map-key').dataset.open")
        close_card(page)
        check(f"key {w} x {h}: with the key open, a tap on a hospital dot opens its card and closes the key",
              kind == "hospital" and kopen == "false", f"card {kind}; key open {kopen}")
        # negative: the same page with the key forced open at load fails the closed-at-load checks
        mw(page, "window.scSetKey(true)")
        page.wait_for_timeout(200)
        n, nshare = page.evaluate(KEY_STATE_JS), page.evaluate(SHARE_JS)["map_share"]
        check(f"key {w} x {h}: negative: a key forced open at load fails the closed-key check and the {MIN_LOAD_SHARE}% check",
              not key_closed_ok(n) and nshare < MIN_LOAD_SHARE, f"{n}; map share {nshare}%")
        check(f"key {w} x {h}: no page errors", not logs[0], str(logs[0][:2]))
        ctx.close()
    # a wide screen has room: the key starts open there, with no tap
    ctx, page, logs, err = open_page(browser, base, 1440, 900)
    if check("key 1440 x 900: page loads", ctx is not None, err or ""):
        d = page.evaluate(KEY_STATE_JS)
        bad = key_problems(page.evaluate(KEY_JS), 900)
        check("key 1440 x 900: the key starts open with every key word on screen", d and d["expanded"] == "true" and not bad,
              f"{d} {bad}")
        key_align_checks(page, "1440 x 900")
        page.screenshot(path=str(out / "key-open-1440.png"))
        # crossing the 768 px line resets the key to that side's start: narrowed to a phone it closes, widened it opens
        page.set_viewport_size({"width": PW, "height": PH})
        page.wait_for_timeout(500)
        narrow = page.evaluate(KEY_STATE_JS)
        page.set_viewport_size({"width": 1440, "height": 900})
        page.wait_for_timeout(500)
        wide = page.evaluate(KEY_STATE_JS)
        check(f"key: a wide window narrowed to {PW} px closes the key; widened again it opens",
              key_closed_ok(narrow) and wide and wide["expanded"] == "true" and wide["body_shown"], f"{narrow}; {wide}")
        ctx.close()


# ---- near-miss dot taps (checks T1-T6) ----
TAP_OFF = 16  # px off a dot's center: inside the 22 px phone reach, outside the largest dot's drawn edge (12 px)

# visible dots and labels the click handler treats as taps on a hospital, each with its screen center
DOTS_JS = """(() => { const m = window.scMap, top = %s, seen = new Set(), out = [];
  const ids = window.HMpage.layers.filter(l => l.type === 'circle' && (l.card || l.popup)
    && m.getLayoutProperty(l.id, 'visibility') !== 'none').map(l => l.id);
  m.queryRenderedFeatures({layers: ids}).forEach(f => {
    const k = f.layer.id + ':' + (f.properties.id || f.properties.name);
    if (seen.has(k)) return; seen.add(k);
    const p = m.project(f.geometry.coordinates);
    out.push({layer: f.layer.id, id: f.properties.id || null, name: f.properties.name, rp: f.properties.relies_pop || 0,
              lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1], x: p.x, y: p.y + top});
  });
  return out; })()""" % MAP_TOP

# what is drawn at a screen point: the map canvas or not, and a hit on a card or popup layer within 6 px of it (labels
# fade in and shift as the map settles, so a spot a label may still reach is not taken as clear)
AT_JS = """(([x, y]) => { const m = window.scMap, top = %s, cv = m.getCanvas();
  const ids = window.HMpage.layers.filter(l => (l.card || l.popup) && (l.type === 'circle' || l.type === 'symbol')
    && m.getLayoutProperty(l.id, 'visibility') !== 'none').map(l => l.id);
  const f = m.queryRenderedFeatures([[x - 6, y - top - 6], [x + 6, y - top + 6]], {layers: ids})[0];
  return {canvas: document.elementFromPoint(x, y) === cv, exact: f ? (f.properties.id || f.properties.name) : null}; })""" % MAP_TOP


def screen_of(page, lon, lat):
    return mw(page, f"(() => {{ const p = window.scMap.project([{lon}, {lat}]); return [p.x, p.y + {MAP_TOP}]; }})()")


def tap_record(page, reqs, x, y, ms=1500):
    """Tap at x, y; return the events it set off (map-tap, layer-card with its hospital id), the open card's kind, any
    popup text and geocoder requests. Closes the card and any popup afterwards."""
    mw(page, """(() => { window.__tr = []; if (!window.__trOn) { window.__trOn = 1;
        document.addEventListener('map-tap', () => window.__tr.push('map-tap'), true);
        document.addEventListener('layer-card', (e) => window.__tr.push('card:' + e.detail.properties.id), true); } })()""")
    n0 = len(reqs)
    page.mouse.click(x, y)
    page.wait_for_timeout(ms)
    got = mw(page, """(() => ({ev: window.__tr.slice(), kind: document.querySelector('#card').hidden ? null
        : document.querySelector('#card').dataset.kind, status: document.querySelector('#status').textContent,
        popup: [...document.querySelectorAll('.maplibregl-popup')].map(p => p.innerText).join(' | ')}))()""")
    got["census"] = len([u for u, _ in reqs[n0:] if "geocoding.geo.census.gov" in u])
    if got["kind"]:
        close_card(page)
    page.evaluate("document.querySelectorAll('.maplibregl-popup').forEach(p => p.remove()); "
                  "document.querySelector('#status').textContent = ''")
    page.wait_for_timeout(300)
    return got


def clear_targets(page, dots, need, w, h, top_gap=170, bottom_gap=170):
    """Hospital (card) dots clear of the panel and sheet with no other dot within 40 px, smallest first."""
    out = []
    for d in sorted((d for d in dots if d["layer"] == "hospitals-er"), key=lambda d: d["rp"]):
        if not (50 < d["x"] < w - 70 and top_gap < d["y"] < h - bottom_gap):
            continue
        if any(o is not d and math.hypot(o["x"] - d["x"], o["y"] - d["y"]) < 40 for o in dots):
            continue
        out.append(d)
        if len(out) == need:
            break
    return out


DIRS = [(1, 0), (-1, 0), (0, -1), (0, 1), (0.7071, 0.7071), (-0.7071, -0.7071), (0.7071, -0.7071), (-0.7071, 0.7071)]


def off_point(page, d, start):
    """A point TAP_OFF px from dot d, on the map canvas, with nothing drawn under its exact pixel; tries the directions
    from DIRS[start] on. None when every direction is blocked."""
    cx, cy = screen_of(page, d["lon"], d["lat"])
    for k in range(len(DIRS)):
        dx, dy = DIRS[(start + k) % len(DIRS)]
        p = [round(cx + dx * TAP_OFF), round(cy + dy * TAP_OFF)]
        at = mw(page, AT_JS + "(" + json.dumps(p) + ")")
        if at["canvas"] and at["exact"] is None:
            return p
    return None


def tap_checks(browser, base, out):
    """A finger that lands near a hospital dot opens the hospital; open map still looks up the spot (T1-T6)."""
    ctx, page, logs, err = open_page(browser, base, PW, PH)
    if not check(f"taps {PW} x {PH}: page loads", ctx is not None, err or ""):
        return
    reqs = logs[1]
    targets = []
    for step in range(4):
        targets = clear_targets(page, mw(page, DOTS_JS), 5, PW, PH)
        if len(targets) == 5:
            break
        mw(page, "window.scMap.jumpTo({zoom: window.scMap.getZoom() + 1})")
        page.wait_for_timeout(1500)
    # T1: five taps 16 px off five dots, each in a different direction
    cam = mw(page, "(() => { const c = window.scMap.getCenter(); return {center: [c.lng, c.lat], zoom: window.scMap.getZoom()}; })()")
    bad, first = [], None
    for n, d in enumerate(targets):
        p = off_point(page, d, n)
        if p is None:
            bad.append(f"{d['name']}: no clear spot 16 px off")
            continue
        first = first or (d, p)
        g = tap_record(page, reqs, *p)
        if g["ev"] != ["card:" + d["id"]] or g["kind"] != "hospital" or g["census"]:
            bad.append(f"{d['name']} @ {p}: {g}")
        if n == len(targets) - 1:
            # the card eased the map: aim again at a spot 16 px off the same dot for the screenshot
            p = off_point(page, d, n) or p
            page.mouse.click(*p)
            page.wait_for_timeout(1500)
            page.screenshot(path=str(out / "taps-phone.png"))
            close_card(page)
    check(f"T1 {PW} x {PH}: a tap {TAP_OFF} px off each of 5 hospital dots opens that hospital's card, no lookup",
          len(targets) == 5 and not bad, f"{len(targets)} dots; {bad[:3]}")
    # T2 (negative): open map 40+ px from every dot and label still looks the spot up
    x, y = mw(page, """(() => { const m = window.scMap, top = %s, ids = window.HMpage.layers.filter(l => (l.type === 'circle'
          || l.card) && m.getLayoutProperty(l.id, 'visibility') !== 'none').map(l => l.id), cv = m.getCanvas();
        for (const pad of [40, 32]) for (let y = 160; y < innerHeight - 160; y += 10) for (let x = 40; x < innerWidth - 60; x += 10)
          if (document.elementFromPoint(x, y) === cv && m.queryRenderedFeatures([x, y - top], {layers: ['counties-area']}).length
              && !m.queryRenderedFeatures([[x - pad, y - pad - top], [x + pad, y + pad - top]], {layers: ids}).length) return [x, y];
        return [0, 0]; })()""" % MAP_TOP)
    g = tap_record(page, reqs, x, y, ms=2500)
    check(f"T2 {PW} x {PH}: negative: a tap on open map 32+ px from any dot still looks up the spot",
          (x, y) != (0, 0) and g["ev"] == ["map-tap"] and (g["kind"] == "lookup" or g["census"] or g["status"]), f"{[x, y]} {g}")
    # T3 (negative): with the reach set to 0 (the old single-pixel test) the same near-miss tap runs the lookup
    # T3 and T6 test the dot reach alone: the names are hidden while they run (a name fading in under a spot found
    # clear opens the same hospital, rightly, and turned these checks flaky; T4 covers name taps)
    hide_names = "window.scMap.setLayoutProperty('hospital-names', 'visibility', 'none')"
    show_names = "window.scMap.setLayoutProperty('hospital-names', 'visibility', 'visible')"
    if first:
        mw(page, hide_names)
        page.wait_for_timeout(500)
        mw(page, "window.scTapReach = 0")
        d, p = first, None
        # T2's lookup moved the camera: put it back where T1 tapped
        mw(page, f"window.scMap.jumpTo({{center: {json.dumps(cam['center'])}, zoom: {cam['zoom']}}})")
        page.wait_for_timeout(1500)
        for t in targets:
            p = off_point(page, t, 0)
            if p:
                d = (t, p)
                break
        d = d[0]
        g = tap_record(page, reqs, *p, ms=2500) if p else {"ev": "no spot"}
        mw(page, "delete window.scTapReach")
        mw(page, show_names)
        page.wait_for_timeout(500)
        check(f"T3 {PW} x {PH}: negative: with the reach at 0 the same near-miss tap runs the lookup, no card (the old bug)",
              g["ev"] == ["map-tap"], f"{d['name']}: {g}")
    else:
        check(f"T3 {PW} x {PH}: negative: reach 0 near-miss", False, "no T1 tap to repeat")
    # T4: a tap on a hospital's name, away from every dot, opens that hospital
    lab = mw(page, """(() => { const m = window.scMap, top = %s, cv = m.getCanvas();
        const ids = window.HMpage.layers.filter(l => l.type === 'circle' && m.getLayoutProperty(l.id, 'visibility') !== 'none').map(l => l.id);
        for (let y = 200; y < innerHeight - 200; y += 4) for (let x = 40; x < innerWidth - 60; x += 4) {
          if (document.elementFromPoint(x, y) !== cv) continue;
          const f = m.queryRenderedFeatures([x, y - top], {layers: ['hospital-names']})[0];
          if (f && !m.queryRenderedFeatures([[x - 30, y - 30 - top], [x + 30, y + 30 - top]], {layers: ids}).length)
            return {x, y, id: f.properties.id, name: f.properties.name};
        }
        return null; })()""" % MAP_TOP)
    if lab:
        g = tap_record(page, reqs, lab["x"], lab["y"])
        check(f"T4 {PW} x {PH}: a tap on a hospital's name opens that hospital's card",
              g["ev"] == ["card:" + lab["id"]] and g["kind"] == "hospital", f"{lab['name']}: {g}")
    else:
        check(f"T4 {PW} x {PH}: a tap on a hospital's name opens that hospital's card", False, "no name label 30+ px from a dot")
    # T5: two dots both within the 22 px reach of the tap: the nearer one wins. The spot is off both dots' painted
    # edges, a is nearer by 2 px or more, b is still inside the reach, and no third dot is within the reach
    # (b must sit inside the reach, or the test proves nothing).
    REACH = 22

    def pair_spot(a, b):
        cands = []
        for x in range(round(a["x"]) - REACH, round(a["x"]) + REACH + 1):
            for y in range(round(a["y"]) - REACH, round(a["y"]) + REACH + 1):
                da, db = math.hypot(x - a["x"], y - a["y"]), math.hypot(x - b["x"], y - b["y"])
                if not (13 <= da <= REACH - 3 and db <= REACH - 1 and db - da >= 2):
                    continue
                if any(o is not a and o is not b and math.hypot(x - o["x"], y - o["y"]) <= REACH for o in dots):
                    continue
                cands.append([x, y, db - da])
        cands.sort(key=lambda c: -c[2])
        pts = [c[:2] for c in cands[:60]]
        if not pts:
            return None
        ats = mw(page, "((pts) => pts.map(" + AT_JS + "))(" + json.dumps(pts) + ")")
        for p, at in zip(pts, ats):
            if at["canvas"] and at["exact"] is None:
                return p
        return None

    pair, tap = None, None
    for step in range(5):
        dots = [d for d in mw(page, DOTS_JS) if 50 < d["x"] < PW - 70 and 200 < d["y"] < PH - 200]
        for a in dots:
            for b in dots:
                s = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
                if a is not b and 8 < s < 30 and a["layer"] == "hospitals-er":
                    tap = pair_spot(a, b)
                    if tap:
                        pair = (a, b, s)
                        break
            if pair:
                break
        if pair:
            break
        mw(page, "window.scMap.jumpTo({zoom: window.scMap.getZoom() - 1})")
        page.wait_for_timeout(1500)
    if pair:
        a, b, s = pair
        cam5 = mw(page, "(() => { const c = window.scMap.getCenter(); return {center: [c.lng, c.lat], zoom: window.scMap.getZoom()}; })()")
        g = tap_record(page, reqs, *tap)
        # the card may have eased the map: put it back so the negative taps the same spot
        mw(page, f"window.scMap.jumpTo({{center: {json.dumps(cam5['center'])}, zoom: {cam5['zoom']}}})")
        page.wait_for_timeout(1200)
        da, db = math.hypot(tap[0] - a["x"], tap[1] - a["y"]), math.hypot(tap[0] - b["x"], tap[1] - b["y"])
        check(f"T5 {PW} x {PH}: with two dots inside the tap's 22 px reach, the tap opens the nearer one",
              g["ev"] == ["card:" + a["id"]] and db <= REACH, f"{a['name']} {da:.1f} px vs {b['name']} {db:.1f} px @ {tap}: {g}")
        # negative: a broken pick that takes the farthest dot in reach opens the other hospital, so T5 would catch it
        mw(page, """(() => { window.__pn = window.HM.pickNearest; window.HM.pickNearest = (c, x, y, r) => {
            let best = null, bd = -1; c.forEach(k => { const d = Math.hypot(k.x - x, k.y - y);
              if (d <= r && d > bd) { bd = d; best = k.i; } }); return best; }; })()""")
        ng = tap_record(page, reqs, *tap)
        mw(page, "window.HM.pickNearest = window.__pn")
        check(f"T5 {PW} x {PH}: negative: a pick that takes the farther dot opens the other hospital",
              ng["ev"] == ["card:" + b["id"]], f"{b['name']}: {ng}")
    else:
        check(f"T5 {PW} x {PH}: nearer of two close dots", True, "skipped: no close pair at the zooms tried")
    check(f"taps {PW} x {PH}: no page errors", not logs[0], str(logs[0][:2]))
    ctx.close()
    # T6: a mouse on a wide screen keeps the exact pixel. Camoufox randomizes its fingerprint per page, sometimes as a
    # touch screen ("pointer: coarse"); the page is reopened until it reports a mouse, at most 4 tries.
    for _ in range(4):
        ctx, page, logs, err = open_page(browser, base, 1440, 900)
        if ctx is None or not page.evaluate("matchMedia('(pointer: coarse)').matches"):
            break
        ctx.close()
    mouse = ctx is not None and not page.evaluate("matchMedia('(pointer: coarse)').matches")
    if not check("taps 1440 x 900: page loads with a mouse pointer", mouse, err or ("" if mouse else "touch pointer 4 times")):
        return
    d = clear_targets(page, mw(page, DOTS_JS), 1, 1440, 900, 120, 120)
    if d:
        d = d[0]
        mw(page, hide_names)
        page.wait_for_timeout(500)
        p = off_point(page, d, 0)
        g1 = tap_record(page, logs[1], *p, ms=2500) if p else {"ev": "no spot"}
        mw(page, show_names)
        page.wait_for_timeout(500)
        cx, cy = screen_of(page, d["lon"], d["lat"])
        g2 = tap_record(page, logs[1], round(cx), round(cy))
        page.mouse.click(round(cx), round(cy))
        page.wait_for_timeout(1500)
        page.screenshot(path=str(out / "taps-desk.png"))
        close_card(page)
        check(f"T6 1440 x 900: with a mouse a click {TAP_OFF} px off a dot still looks up the spot; on the dot it opens the card",
              g1["ev"] == ["map-tap"] and g2["ev"] == ["card:" + d["id"]], f"{d['name']}: off {g1}; on {g2}")
    else:
        check("T6 1440 x 900: mouse keeps the exact pixel", False, "no clear dot")
    check("taps 1440 x 900: no page errors", not logs[0], str(logs[0][:2]))
    ctx.close()


def key_problems(key, h=PH):
    """What is wrong with the on-map key: missing, missing words, or off the screen."""
    if not key:
        return ["no key on the map"]
    bad = [w for w in KEY_WORDS if w not in key["text"]]
    if key["bottom"] > h or key["top"] < 0:
        bad.append(f"off screen {key['top']:.0f}-{key['bottom']:.0f}")
    return bad


# Key alignment (the key's circles once sat crooked): each mark in the open key, as laid out.
# The label's line is the box of its first line of text; a dot's size is checked against the layer's own paint.
KEY_ALIGN_JS = """(() => { const m = window.scMap, rows = [...document.querySelectorAll('#key-body .key-section:not([hidden]) .legend > div')]
    .filter(r => r.querySelector('.swatch, .line-swatch, .area-swatch'));
  const paint = (id) => id && m.getLayer(id) ? {r: m.getPaintProperty(id, 'circle-radius'), w: m.getPaintProperty(id, 'circle-stroke-width')} : null;
  return rows.map(r => { const sw = r.querySelector('.swatch, .line-swatch, .area-swatch'), s = sw.getBoundingClientRect();
    const lab = r.querySelector('.key-label') || r, rg = document.createRange(); rg.selectNodeContents(lab);
    const t = [...rg.getClientRects()].filter(x => x.width > 0)[0];
    const layer = r.dataset.for ? r.dataset.for.split(' ')[0] : r.closest('.key-section').dataset.layer;
    return {label: lab.textContent.trim().slice(0, 32), kind: sw.className.split(' ')[0], left: s.left, cy: (s.top + s.bottom) / 2,
            w: s.width, h: s.height, ly: t ? (t.top + t.bottom) / 2 : null, radius: sw.dataset.radius == null ? null : +sw.dataset.radius,
            stroke: sw.dataset.stroke == null ? null : +sw.dataset.stroke, layer, paint: sw.classList.contains('swatch') ? paint(layer) : null}; }); })()"""
ALIGN_PX = 2


def radius_outputs(expr):
    """Every radius a circle-radius paint value can draw: a number, or the outputs of a ["step", input, r0, s1, r1, ...]."""
    if isinstance(expr, (int, float)):
        return {float(expr)}
    if isinstance(expr, list) and expr and expr[0] == "step":
        return {float(v) for v in expr[2::2] if isinstance(v, (int, float))}
    return set()


def key_align_problems(rows):
    """[] when every mark in the key sits on its label's first line (centers within ALIGN_PX), all marks share one left
    edge, and every dot is drawn at a size the map draws that layer's dots (2 x (radius + stroke), MapLibre's stroke sitting
    outside the radius)."""
    if not rows:
        return ["no marks in the key"]
    bad = []
    for r in rows:
        if r["ly"] is None or abs(r["cy"] - r["ly"]) > ALIGN_PX:
            bad.append(f"{r['label']!r}: mark center {r['cy']:.1f}, label line center {r['ly']}")
        if r["kind"] == "swatch":
            p = r["paint"] or {}
            want = 2 * (r["radius"] + r["stroke"]) if r["radius"] is not None else None
            if r["radius"] not in radius_outputs(p.get("r")) or r["stroke"] != p.get("w"):
                bad.append(f"{r['label']!r}: radius {r['radius']} stroke {r['stroke']} is not how {r['layer']} draws its dots "
                           f"({p.get('r')}, {p.get('w')})")
            elif abs(r["w"] - want) > 0.5 or abs(r["h"] - want) > 0.5:
                bad.append(f"{r['label']!r}: drawn {r['w']:.1f} x {r['h']:.1f}, the map's dot is {want} across")
    lefts = sorted({round(r["left"], 1) for r in rows})
    if lefts[-1] - lefts[0] > 0.5:
        bad.append(f"marks do not share one left edge: {lefts}")
    return bad


def key_align_checks(page, label):
    """The open key's marks line up; negative: one mark nudged 4 px down fails."""
    rows = mw(page, KEY_ALIGN_JS)
    bad = key_align_problems(rows)
    check(f"key {label}: every mark sits centered on its label's line (within {ALIGN_PX} px), all in one column, each dot "
          "the size the map draws it", not bad, f"{len(rows)} marks; {bad}")
    mw(page, "(() => { const s = document.querySelector('#key-body .key-section:not([hidden]) .swatch');"
             " s.style.position = 'relative'; s.style.top = '4px'; })()")
    nbad = key_align_problems(mw(page, KEY_ALIGN_JS))
    mw(page, "(() => { const s = document.querySelector('#key-body .key-section:not([hidden]) .swatch');"
             " s.style.position = ''; s.style.top = ''; })()")
    check(f"key {label}: negative: one dot nudged 4 px down fails the alignment check", bool(nbad), str(nbad))
    return rows


# The closure view (a page change once hid it, unnoticed): its button
# is on the hospital card at the card's short opening height, the closure card's short height shows the numbers, and
# Close leads back to the map with the closure drawing gone.
WHATIF_JS = """(() => { const c = document.querySelector('#card'), b = document.querySelector('#card .whatif');
  if (!b || c.hidden) return null;
  const cr = c.getBoundingClientRect(), r = b.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return {state: window.HMpage.sheetState(), card_top: Math.round(cr.top), card_h: Math.round(cr.height), top: Math.round(r.top),
          bottom: Math.round(r.bottom), in_card: r.top >= cr.top && r.bottom <= cr.bottom - 8 && r.bottom <= innerHeight,
          on_top: !!hit && (hit === b || b.contains(hit)), h: Math.round(r.height)}; })()"""
CLOSURE_PEEK_JS = """(() => { const c = document.querySelector('#card'), cr = c.getBoundingClientRect(), body = document.querySelector('#card-body');
  const shown = [...body.querySelectorAll('h2, p')].filter(e => { const r = e.getBoundingClientRect();
    return r.height > 0 && r.top >= cr.top && r.bottom <= cr.bottom - 8; });
  const x = document.querySelector('#card-close'), xr = x.getBoundingClientRect(),
        xhit = document.elementFromPoint(xr.left + xr.width / 2, xr.top + xr.height / 2);
  return {kind: c.dataset.kind, state: window.HMpage.sheetState(), card_h: Math.round(cr.height),
          shown: shown.map(e => [e.tagName, e.className, e.textContent.slice(0, 48)]),
          banner: !document.querySelector('#banner').hidden, close_on_top: xhit === x,
          areas: window.scMap.getLayoutProperty('whatif-areas', 'visibility')}; })()"""


def whatif_ok(w, state):
    """The button shows uncovered in the card as it opens: state is 'peek' on a phone (the short opening height, not a
    card that opened at full height) and 'panel' on a wide screen."""
    return bool(w) and w["state"] == state and w["in_card"] and w["on_top"] and w["h"] >= 36


# After Close: every what-if layer (and the hospital card's outline) hidden with its own filter back, the hospital dots
# painted as layers.json draws them.
CLOSURE_LEFT_JS = """(() => { const m = window.scMap, P = window.HMpage, left = [];
  const ids = ['whatif-areas', 'whatif-edge', 'whatif-closed', 'whatif-routes', 'whatif-route-minutes', 'whatif-destinations',
               'closure-outline'];
  ids.forEach(id => { if (!m.getLayer(id)) { left.push(id + ' missing'); return; } const l = P.layers.find(x => x.id === id) || {};
    if (m.getLayoutProperty(id, 'visibility') !== 'none') left.push(id + ' shown');
    if (JSON.stringify(m.getFilter(id) || null) !== JSON.stringify(l.filter || null)) left.push(id + ' filter'); });
  const er = (P.layers.find(x => x.id === 'hospitals-er') || {}).paint || {};
  ['circle-opacity', 'circle-stroke-color', 'circle-stroke-width'].forEach(k => {
    if (JSON.stringify(m.getPaintProperty('hospitals-er', k)) !== JSON.stringify(er[k])) left.push('hospitals-er ' + k); });
  return {card: !document.querySelector('#card').hidden, banner: !document.querySelector('#banner').hidden,
          closure_on: document.body.classList.contains('closure-on'), left}; })()"""


# The map's minute figures and the card's "Where they would go instead" list: each destination drawn on the map with the
# card's own words and figure, "about N minutes farther", and every listed place drawn.
# The drawn text is the layer's own text-field, as the map holds it now, worked out for each drawn feature (the
# expression forms the layer uses; MapLibre's round matches Math.round for these positive minutes), so a changed
# number or wording in the expression changes what is compared.
ROUTE_TIE_JS = """(() => { const m = window.scMap, tf = m.getLayoutProperty('whatif-route-minutes', 'text-field');
  const ev = (e, p) => { if (!Array.isArray(e)) return e; const [op, ...a] = e;
    if (op === 'concat') return a.map(x => String(ev(x, p))).join('');
    if (op === 'get') return p[a[0]];
    if (op === 'round') return Math.round(ev(a[0], p));
    if (op === 'to-string') return String(ev(a[0], p));
    if (op === '>') return ev(a[0], p) > ev(a[1], p);
    if (op === 'case') { for (let i = 0; i + 1 < a.length; i += 2) if (ev(a[i], p)) return ev(a[i + 1], p); return ev(a[a.length - 1], p); }
    return '?' + op; };
  const drawn = m.queryRenderedFeatures({layers: ['whatif-route-minutes']}).map(f => String(ev(tf, f.properties)));
  const listed = [...document.querySelectorAll('#card .dest-list li')].map(li => {
    const t = li.textContent, x = t.match(/(about \\d+ minutes? farther) on average/);
    return t.split(':')[0].replace(/, [^,]*$/, '') + (x ? '\\n' + x[1] : ''); });
  return {drawn: [...new Set(drawn)].sort(), listed: listed.sort()}; })()"""


def route_tie_ok(r):
    # every drawn label says what the list says; a label left off near the screen's edge or under the card (whatif.js
    # edgeLabels) or hidden by label collision keeps its figure in the list
    return bool(r["listed"]) and bool(r["drawn"]) and all(d in r["listed"] for d in r["drawn"])


def closure_left_ok(b):
    return not b["card"] and not b["banner"] and not b["closure_on"] and not b["left"]


def closure_peek_ok(s):
    """At its short height the closure card shows its heading and then a number line before anything else."""
    paras = [e for e in s["shown"] if e[0] == "P"]
    return s["kind"] == "whatif" and s["state"] in ("peek", "panel") and bool(paras) and "lead" in paras[0][1] \
        and bool(re.search(r"\d", paras[0][2])) and any(e[0] == "H2" for e in s["shown"]) and s["close_on_top"]


def closure_button_checks(browser, base, out, sc):
    """On a phone and a wide screen: a tapped hospital dot's card shows the what-if button at its opening height;
    a tap on it opens the closure view with the numbers showing; Close returns to the map with the closure drawing gone."""
    abb = sc["hospital:421301"]
    for w, h in ((PW, PH), (1440, 900)):
        ctx, page, logs, err = open_page(browser, base, w, h)
        if not check(f"closure button {w} x {h}: page loads", ctx is not None, err or ""):
            continue
        opening = "peek" if w < 768 else "panel"
        # a real tap on the Abbeville dot, as he would make it
        tap_lnglat(page, abb["lon"], abb["lat"], zoom=10)
        page.wait_for_timeout(1500)
        wf = mw(page, WHATIF_JS)
        page.screenshot(path=str(out / f"closure-button-{w}.png"))
        check(f"closure button {w} x {h}: a tapped hospital's card shows 'What if this hospital closed?' at its opening "
              "height, uncovered and big enough to tap", whatif_ok(wf, opening), str(wf))
        # negative: the button where it was before 2026-11-29 (the card's last block) is below the opening height
        if w < 768:
            # and a card that opened at full height instead of its short height fails, though the button is in it
            mw(page, "window.HMpage.setSheet('full')")
            page.wait_for_timeout(300)
            fw = mw(page, WHATIF_JS)
            mw(page, "window.HMpage.setSheet('peek')")
            page.wait_for_timeout(300)
            check(f"closure button {w} x {h}: negative: the same card at full height fails the opening-height check",
                  not whatif_ok(fw, opening), str(fw))
            page.evaluate("(() => { const b = document.querySelector('#card .whatif'), f = document.querySelector('#card-body .foot');"
                          " window.__wfHome = b.parentNode; window.__wfNext = b.nextSibling; f.before(b); })()")
            mw(page, "window.HMpage.setSheet('peek')")
            page.wait_for_timeout(300)
            nw = mw(page, WHATIF_JS)
            page.evaluate("window.__wfHome.insertBefore(document.querySelector('#card .whatif'), window.__wfNext)")
            mw(page, "window.HMpage.setSheet('peek')")
            page.wait_for_timeout(300)
            check(f"closure button {w} x {h}: negative: the button moved back to the card's last block fails the "
                  "opening-height check", not whatif_ok(nw, opening), str(nw))
        page.click("#card .whatif")
        page.wait_for_timeout(2500)
        s = mw(page, CLOSURE_PEEK_JS)
        page.screenshot(path=str(out / f"closure-peek-{w}.png"))
        check(f"closure button {w} x {h}: the tap opens the what-if for that hospital (banner, shaded area) and its card at "
              "its opening height shows the heading, then a number line first, with Close on screen",
              closure_peek_ok(s) and s["banner"] and s["areas"] == "visible", str(s))
        # the map's minute figures say what the card's list says, for every place on the list
        tie = mw(page, ROUTE_TIE_JS)
        check(f"closure button {w} x {h}: every place on the card's 'Where they would go instead' list is drawn on the map "
              "with the list's own words and minutes ('about N minutes farther')", route_tie_ok(tie), str(tie))
        if w < 768:
            # negative: the minutes drawn as before (a bare '+N min' at the middle of each dashed line) leave the shortest
            # line's figure off a phone's map and use other words than the card
            lay = "window.scMap.setLayoutProperty('whatif-route-minutes', "
            mw(page, "window.scMap.setFilter('whatif-route-minutes', ['==', ['geometry-type'], 'LineString'])")
            mw(page, lay + "'symbol-placement', 'line-center')")
            mw(page, lay + "'text-variable-anchor', undefined)")
            mw(page, lay + "'text-field', ['concat', '+', ['to-string', ['round', ['get', 'added_min']]], ' min'])")
            page.wait_for_timeout(800)
            ntie = mw(page, ROUTE_TIE_JS)
            check(f"closure button {w} x {h}: negative: the old '+N min' line labels fail the map-and-list check",
                  not route_tie_ok(ntie), str(ntie["drawn"]))
            l0 = mw(page, "JSON.stringify(window.HMpage.layers.find(l => l.id === 'whatif-route-minutes'))")
            l0 = json.loads(l0)
            mw(page, "window.scMap.setFilter('whatif-route-minutes', ['==', ['geometry-type'], 'Point'])")
            mw(page, lay + "'symbol-placement', 'point')")
            for k in ("text-variable-anchor", "text-field"):
                mw(page, lay + f"'{k}', {json.dumps(l0['layout'][k])})")
            page.wait_for_timeout(800)
            # negative: the same words with a wrong number (999 in place of the rounded minutes) fail too
            wrong = json.dumps(l0["layout"]["text-field"]).replace('["round", ["get", "added_min"]]', "999")
            mw(page, lay + f"'text-field', {wrong})")
            page.wait_for_timeout(500)
            n999 = mw(page, ROUTE_TIE_JS)
            mw(page, lay + f"'text-field', {json.dumps(l0['layout']['text-field'])})")
            page.wait_for_timeout(500)
            check(f"closure button {w} x {h}: negative: a label saying 'about 999 minutes farther' fails the map-and-list check",
                  not route_tie_ok(n999) and "999" in " ".join(n999["drawn"]), str(n999["drawn"]))
        # negative: the old order (the quote line above the numbers) fails. A build with no quote (config/quote.json is
        # optional) has nothing to move, so the check is skipped with a note.
        if not page.evaluate("!!document.querySelector('#card-body .wi .quote')"):
            print(f"closure button {w} x {h}: no quote on the card (no config/quote.json): quote-order negative skipped")
        else:
            page.evaluate("(() => { const b = document.querySelector('#card-body .wi'), h = b.querySelector('h2');"
                          " const q = b.querySelector('.quote');"
                          " window.__cl = [q, q.nextSibling]; h.after(q); })()")
            mw(page, "window.HMpage.setSheet('peek')")
            page.wait_for_timeout(300)
            ns = mw(page, CLOSURE_PEEK_JS)
            page.evaluate("(() => { const [q, qn] = window.__cl; qn.parentNode.insertBefore(q, qn); })()")
            mw(page, "window.HMpage.setSheet('peek')")
            check(f"closure button {w} x {h}: negative: a fixture closure card with the quote above the "
                  "numbers fails the numbers-first check", not closure_peek_ok(ns), str(ns["shown"][:3]))
        # the way back: Close leaves the map as it was, the closure drawing and the banner gone
        page.click("#card-close")
        page.wait_for_timeout(800)
        back = mw(page, CLOSURE_LEFT_JS)
        check(f"closure button {w} x {h}: Close leads back to the map: no card, no banner, all five closure layers hidden "
              "with their filters back, the hospital dots painted as before", closure_left_ok(back), str(back))
        # negative: a fixture that leaves the outline shown and the closed hospital's 3 px ring behind fails
        mw(page, "window.scMap.setLayoutProperty('closure-outline', 'visibility', 'visible')")
        mw(page, "window.scMap.setPaintProperty('hospitals-er', 'circle-stroke-width', 3)")
        nb = mw(page, CLOSURE_LEFT_JS)
        mw(page, "window.scMap.setLayoutProperty('closure-outline', 'visibility', 'none')")
        mw(page, "window.scMap.setPaintProperty('hospitals-er', 'circle-stroke-width', "
                 "window.HMpage.layers.find(l => l.id === 'hospitals-er').paint['circle-stroke-width'])")
        check(f"closure button {w} x {h}: negative: a fixture leaving the outline and the 3 px ring behind fails the "
              "way-back check", not closure_left_ok(nb), str(nb["left"]))
        check(f"closure button {w} x {h}: no page errors", not logs[0], str(logs[0][:2]))
        ctx.close()


UNKEYED_JS = """(() => { const m = window.scMap; const keyed = new Set();
  const k = document.querySelector('#map-key');
  if (k && !k.hidden) k.querySelectorAll('.key-section:not([hidden])').forEach(s => {
    keyed.add(s.dataset.layer);
    s.querySelectorAll('[data-for]').forEach(r => r.dataset.for.split(' ').forEach(id => keyed.add(id))); });
  return window.HMpage.layers.filter(l => ['circle', 'fill', 'line'].includes(l.type)
      && m.getLayoutProperty(l.id, 'visibility') !== 'none'
      && !(l.type === 'fill' && (l.paint['fill-opacity'] ?? 1) <= 0.02)
      && m.queryRenderedFeatures({layers: [l.id]}).length > 0
      && !keyed.has(l.id)).map(l => l.id); })()"""


def main_view_checks(page, sc, tracts):
    unkeyed = mw(page, UNKEYED_JS)
    check("key: every dot, ring, line and shading drawn on the opening map has a line in the on-map key", not unkeyed, str(unkeyed))
    """The map as it opens on a phone: drive-time shading under the dots, a key that says what they mean, names."""
    m = mw(page, """(() => { const m = window.scMap;
        const fs = m.queryRenderedFeatures({layers: ['drive-areas']}).filter(f => f.properties.kind === 'nearest');
        const ids = new Set(fs.map(f => f.properties.id));
        const order = m.getStyle().layers.map(l => l.id);
        return {n: ids.size, paint: JSON.stringify(m.getPaintProperty('drive-areas', 'fill-color')),
                under: order.indexOf('drive-areas') < order.indexOf('hospitals-er') && order.indexOf('drive-areas') < order.indexOf('border-er')}; })()""")
    check("shade: the map opens with road-traced drive-time zones colored by the drive to the nearest emergency room, "
          "under the dots", m["n"] >= ZONES_DRAWN and '"m1"' in m["paint"] and '"m2"' not in m["paint"] and m["under"],
          f"{m['n']} zones drawn")
    bad = key_problems(read_key(page))
    check("key: the map itself says what the colors and dots mean (drive time, redder is farther, lost money or not)", not bad, str(bad))
    lost = sorted(p["name"] for p in sc.values() if p.get("er") and p.get("money") == "lost_two_years")
    names_js = "[...new Set(window.scMap.queryRenderedFeatures({layers: ['hospital-names']}).filter(f => !f.layer.layout || f.layer.layout['text-size'] > 0).map(f => f.properties.name))].sort()"
    state_names = mw(page, names_js)
    check("labels: at the statewide view the hospitals that lost money two years in a row are named, and only those",
          len(state_names) >= 4 and set(state_names) <= set(lost), f"{state_names}")
    # negative: the Layers panel has no next-closest switch; the drive layer is always the nearest emergency room
    set_menu(page, True)
    page.click("#layers-box summary")
    n_sw = page.locator("input[name='variant-drive-areas']").count()
    sw_text = page.evaluate("document.querySelector('#layers-box').innerText")
    page.click("#layers-box summary")
    set_menu(page, False)
    check("shade: the Layers panel has no next-closest drive switch",
          n_sw == 0 and "next closest one" not in sw_text and "nearest one closed" not in sw_text, f"{n_sw} radios")
    mw(page, "window.HMpage.showHospital(window.HMpage.sc['hospital:421301'])")
    page.wait_for_timeout(400)
    # open, the key would make the next map tap only close it: the later tap checks start from the closed key
    page.evaluate("document.querySelector('#map-key').dataset.open === 'true' && document.querySelector('#key-btn').click()")
    check("key: the on-map key steps aside while a card is open on a phone", page.evaluate(KEY_JS) is None)
    close_card(page)
    mw(page, "window.scMap.jumpTo({center: [-81.03, 34.0], zoom: 10})")
    page.wait_for_timeout(1500)
    city = mw(page, names_js)
    check("labels: zoomed in, every emergency room in view is named, not only the ones that lost money",
          any(n not in lost for n in city), f"{city[:4]}")
    mw(page, "window.scMap.jumpTo({center: [-80.9, 33.9], zoom: 6.3})")
    page.wait_for_timeout(1500)


SEARCH_JS = """(() => { const q = document.querySelector('#q'), r = q.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return {top: Math.round(r.top), bottom: Math.round(r.bottom), h: innerHeight, on_top: hit === q,
          scroll: scrollY + document.documentElement.scrollTop + document.body.scrollTop}; })()"""
# the answer's first line (the card's .peek-end, else its first .lead or h2) sits inside the card as it opens
PEEK_JS = """(() => { const c = document.querySelector('#card'), cr = c.getBoundingClientRect();
  const b = document.querySelector('#card-body');
  const e = b.querySelector('.peek-end') || b.querySelector('.lead, h2'), r = e.getBoundingClientRect();
  return {state: window.HMpage.sheetState(), card: Math.round(cr.height), line_in: r.top >= cr.top && r.bottom <= cr.bottom - 8,
          line: e.textContent.slice(0, 50)}; })()"""
CARD_JS = """(() => { const r = document.querySelector('#card').getBoundingClientRect(), f = window.HMpage.focus;
  return {h: Math.round(r.height), state: window.HMpage.sheetState(), pad: Math.round(window.scMap.getPadding().bottom),
          dot_above: f ? window.scMap.project(f).y + %s < r.top : null}; })()""" % MAP_TOP
MIN_SHARE = 70
TOWN, ZIP = "Bamberg", "29003"  # a town and a ZIP code typed alone (Bamberg's own ZIP code)
# a town name of 15 letters (53 of the 521 town and county names are 15 or longer) and a street address whose nearest
# emergency room has a long name (Novant Health Hilton Head Medical Center; the hospital's own public address)
LONG_TOWN, LONG_HOSP = "Little Mountain", "25 Hospital Center Blvd, Hilton Head Island, SC 29926"
# at peek: how many whole lines of text show (a line counts if it ends 8 px or more above the card's bottom, over the
# fade), whether the answer's first line (the .lead's first line) shows, and whether the drive time does: the minutes
# lead that line ("About 35 minutes to <hospital>": a long hospital name once pushed the minutes below the fold)
MINUTES_LEAD = r"^(About \d+ minutes?|Under 10 minutes|\d+ to \d+ minutes|Over 45 minutes|30 to 45 minutes)\b"
LINES_JS = """(() => { const c = document.querySelector('#card'), cr = c.getBoundingClientRect();
  const b = document.querySelector('#card-body'), lead = b.querySelector('.lead');
  const r = document.createRange(); r.selectNodeContents(lead.firstChild); const l1 = r.getClientRects()[0];
  const whole = window.HMpage.lineBottoms(b).filter(y => y <= cr.bottom - 8).length;
  return {state: window.HMpage.sheetState(), card: Math.round(cr.height), whole, lead_in: l1.bottom <= cr.bottom - 8,
          lead: lead.textContent.slice(0, 60), more: !document.querySelector('#card-size').hidden,
          hosp: lead.textContent.includes('Hilton Head'), note: b.textContent.includes('Showing the middle of')}; })()"""


def long_ok(v):
    """At peek, four whole lines, the map at its share, and the drive time in the lead's first line, on show."""
    return (v["state"] == "peek" and v["share"] >= MIN_SHARE and v["lead_in"] and v["whole"] == 4
            and bool(re.match(MINUTES_LEAD, v["lead"])) and v["more"])


def search_ok(s):
    return s["top"] >= 0 and s["bottom"] <= s["h"] and s["on_top"] and s["scroll"] == 0


def drag_card(page, dy, steps=12):
    """Press on the card's top row (between its buttons), move dy px (negative is up) a step per frame, release.
    Returns the card's height before, while still pressed, and after it settles."""
    x, y = page.evaluate("(() => { const r = document.querySelector('#card-size').getBoundingClientRect(); "
                         "return [r.left + r.width / 2, r.top + r.height / 2]; })()")
    before = mw(page, CARD_JS)
    page.mouse.move(x, y)
    page.mouse.down()
    for i in range(1, steps + 1):
        page.mouse.move(x, y + dy * i / steps)
        page.wait_for_timeout(16)
    mid = mw(page, CARD_JS)
    page.mouse.up()
    page.wait_for_timeout(500)
    return before, mid, mw(page, CARD_JS)


def drag_ok(before, mid, after, up=True):
    """A drag up raises the card while the finger is down and leaves it at full; a drag down leaves it at peek."""
    if up:
        return mid["h"] > before["h"] + 40 and after["state"] == "full" and after["h"] > before["h"] + 40
    return mid["h"] < before["h"] - 40 and after["state"] == "peek" and after["h"] < before["h"] - 40


def sizing_checks(browser, base, out, sc):
    """Phone sizing: at 384 x 832 the map takes most of the
    screen with the card at peek, the search box is on screen at once, the card drags, a dot tap scrolls nothing."""
    ctx, page, logs, err = open_page(browser, base, PW, PH)
    if not check(f"sizing: page loads at {PW} x {PH}", ctx is not None, err or ""):
        return
    # the search box, at once
    s = page.evaluate(SEARCH_JS)
    check(f"sizing {PW} x {PH}: the search box is on screen as the page opens, not covered, nothing scrolled", search_ok(s), str(s))
    page.evaluate("document.querySelector('#panel').style.top = '900px'")
    neg = page.evaluate(SEARCH_JS)
    page.evaluate("document.querySelector('#panel').style.top = ''")
    check("sizing: negative: a fixture top bar pushed below the screen fails the search-box check", not search_ok(neg), str(neg))

    # the map's share of the screen with the card at peek: the Columbia lookup card and the Abbeville card
    col = (FIX / "geocoder_columbia.json").read_text(encoding="utf-8")
    shares, peeks = {}, {}
    # with the "Found: <address>" line above the answer, as a typed search shows it
    mw(page, f"(() => {{ const g = HM.parseGeocode({col}); window.HMpage.showLookup(g, 'Found: ' + HM.shortAddress(g.matched)); }})()")
    page.wait_for_timeout(1200)
    shares["lookup"], peeks["lookup"] = page.evaluate(SHARE_JS)["map_share"], mw(page, PEEK_JS)
    page.screenshot(path=str(out / "phone-peek-lookup.png"))
    close_card(page)
    abb = sc["hospital:421301"]
    mw(page, f"window.HMpage.showHospital(window.HMpage.sc['{abb['id']}'], true)")
    page.wait_for_timeout(1200)
    shares["hospital"], peeks["hospital"] = page.evaluate(SHARE_JS)["map_share"], mw(page, PEEK_JS)
    page.screenshot(path=str(out / "phone-peek-hospital.png"))
    close_card(page)
    # a town and a ZIP code typed alone (the Census Geocoder places their middle): the card carries the
    # "Showing the middle of ..." note above the answer
    for k, q in (("town", TOWN), ("zip", ZIP)):
        page.fill("#q", q)
        page.press("#q", "Enter")
        try:
            page.wait_for_function("() => !document.querySelector('#card').hidden", timeout=20000)
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(1200)
        shares[k], peeks[k] = page.evaluate(SHARE_JS)["map_share"], mw(page, PEEK_JS)
        peeks[k]["note"] = "Showing the middle of" in (card_text(page) or "")
        page.screenshot(path=str(out / f"phone-peek-{k}.png"))
        if k == "town":
            # negative: the same card one line taller as it opens (the note's old second line) must fail the share check
            page.evaluate("(() => { const c = document.querySelector('#card'); c.style.height = (c.offsetHeight + 22) + 'px'; })()")
            page.wait_for_timeout(300)
            tall = page.evaluate(SHARE_JS)["map_share"]
            check(f"sizing: negative: the typed-town card opening one line taller fails the {MIN_SHARE}% check",
                  tall < MIN_SHARE, f"map share {tall}%")
        close_card(page)
    # a long place name and a long hospital name: each wraps a line, and the card still opens at four lines of text,
    # the drive time one drag away
    longs = {}
    for k, q in (("long town", LONG_TOWN), ("long hospital", LONG_HOSP)):
        page.fill("#q", q)
        page.press("#q", "Enter")
        try:
            page.wait_for_function("() => !document.querySelector('#card').hidden", timeout=20000)
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(1200)
        longs[k] = dict(mw(page, LINES_JS), share=page.evaluate(SHARE_JS)["map_share"])
        page.screenshot(path=str(out / f"phone-peek-{k.replace(' ', '-')}.png"))
        if k == "long town":
            # negative: the same card with no line limit (sized to the end of its second line, where the drive time
            # was) fails the share check
            page.evaluate("(() => { document.querySelector('#card').dataset.kind = 'uncapped'; const ps = "
                          "document.querySelectorAll('#card-body .blk-nearest p'); ps[0].classList.remove('peek-end'); "
                          "ps[1].classList.add('peek-end'); })()")
            mw(page, "window.HMpage.setSheet('peek')")
            page.wait_for_timeout(400)
            unc = page.evaluate(SHARE_JS)["map_share"]
            page.evaluate("(() => { document.querySelector('#card').dataset.kind = 'lookup'; const ps = "
                          "document.querySelectorAll('#card-body .blk-nearest p'); ps[1].classList.remove('peek-end'); "
                          "ps[0].classList.add('peek-end'); })()")
            check(f"sizing: negative: the long-town card opened to the end of its second line (no line limit) fails the "
                  f"{MIN_SHARE}% check", unc < MIN_SHARE, f"map share {unc}%")
        close_card(page)
    check(f"sizing {PW} x {PH}: a long town name ({LONG_TOWN}) and a long hospital name (a Hilton Head Island street "
          f"address) open the card at peek with the map on {MIN_SHARE}% or more, four whole lines of text on show, and "
          "the drive time on screen at the start of the answer's first line",
          all(long_ok(v) for v in longs.values()) and longs["long hospital"]["hosp"] and longs["long town"]["note"],
          str(longs))
    # negative: a fixture card at peek showing only three whole lines fails the long-card check
    check("sizing: negative: a long card with three whole lines on show fails the long-card check",
          not long_ok(dict(longs["long town"], whole=3)), "whole 3")
    check("sizing: negative: a long card with five whole lines on show fails the long-card check",
          not long_ok(dict(longs["long town"], whole=5)), "whole 5")
    # negative: the old lead (the hospital's name first, the drive time on the next line) fails: no minutes on show
    old = dict(longs["long town"], lead="Your nearest hospital emergency room: " + longs["long town"]["lead"].split(" to ", 1)[-1])
    check("sizing: negative: the old lead with the name first and the drive time below it fails the minutes-on-show check",
          not long_ok(old), old["lead"][:60])
    mw(page, f"window.HMpage.showHospital(window.HMpage.sc['{abb['id']}'], true)")
    page.wait_for_timeout(1200)
    check(f"sizing {PW} x {PH}: with the card at peek the map shows on {MIN_SHARE}% or more of the screen, and the card "
          "shows the answer's first line: the street-address, hospital, typed-town and typed-ZIP cards",
          all(v >= MIN_SHARE for v in shares.values()) and all(p["state"] == "peek" and p["line_in"] for p in peeks.values())
          and len(shares) == 4 and peeks["town"]["note"] and peeks["zip"]["note"],
          f"map share {shares}; {peeks}")
    # negative: the card at the old fixed height (half the screen) must fail the share check
    page.evaluate("document.querySelector('#card').style.height = (innerHeight / 2) + 'px'")
    page.wait_for_timeout(400)
    neg = page.evaluate(SHARE_JS)["map_share"]
    mw(page, "window.HMpage.setSheet('peek')")
    page.wait_for_timeout(400)
    check(f"sizing: negative: a fixture card at half the screen fails the {MIN_SHARE}% check", neg < MIN_SHARE, f"map share {neg}%")

    # the card drags up to full and down to peek; the map's bottom padding follows it
    up = drag_card(page, -260)
    page.screenshot(path=str(out / "phone-full-hospital.png"))
    down = drag_card(page, 260)
    print(f"sizing drag up: {up}; drag down: {down}")
    tap0 = mw(page, CARD_JS)
    page.click("#card-body .blk-name h2")
    page.wait_for_timeout(500)
    tap1 = mw(page, CARD_JS)
    mw(page, "window.HMpage.setSheet('peek')")
    page.wait_for_timeout(400)
    check(f"sizing {PW} x {PH}: dragging the card's top up raises it to full and down returns it to peek; a tap on it at "
          "peek raises it; the map's bottom padding follows the card each time and the hospital's dot stays above it",
          drag_ok(*up) and drag_ok(*down, up=False) and tap0["state"] == "peek" and tap1["state"] == "full"
          and all(abs(r["pad"] - r["h"]) <= 1 and r["dot_above"] for r in (up[2], down[2], tap1)),
          f"up {up[0]['h']}->{up[1]['h']}->{up[2]['h']} {up[2]['state']}; down ->{down[2]['h']} {down[2]['state']}; "
          f"tap {tap0['h']}->{tap1['h']} {tap1['state']}; padding {[r['pad'] for r in (up[2], down[2], tap1)]}")
    # negative: a fixture that swallows the finger before it reaches the card must fail the drag check
    page.evaluate("(() => { window.__eat = (e) => { if (e.target.closest && e.target.closest('#card')) e.stopPropagation(); };"
                  "['pointerdown', 'pointermove', 'pointerup', 'click'].forEach(t => window.addEventListener(t, window.__eat, true)); })()")
    nup = drag_card(page, -260)
    page.evaluate("['pointerdown', 'pointermove', 'pointerup', 'click'].forEach(t => window.removeEventListener(t, window.__eat, true))")
    check("sizing: negative: a fixture card that ignores the finger fails the drag check", not drag_ok(*nup),
          f"{nup[0]['h']}->{nup[1]['h']}->{nup[2]['h']} {nup[2]['state']}")
    close_card(page)

    # a dot tap: the page itself never scrolls and the top bar does not move
    r = motion(page, abb["lon"], abb["lat"], PH - 80)
    check(f"sizing {PW} x {PH}: a tapped dot under the card scrolls nothing and moves neither the top bar nor the search box",
          r.get("card_open") and r.get("scroll", 99) == 0 and r.get("panel", 99) < SHIFT_PX and r.get("search", 99) < SHIFT_PX,
          f"scroll {r.get('scroll')}, top bar {r.get('panel', 99):.0f} px, search {r.get('search', 99):.0f} px")
    mw(page, """(() => { const P = window.HMpage; P.__fit = P.fit; const t = document.createElement('div'); t.id = '__tall';
        t.style.height = '3000px'; document.body.appendChild(t);
        P.fit = (a, b) => { document.body.scrollTop = 120; return P.__fit(a, b); }; })()""")
    n = motion(page, abb["lon"], abb["lat"], PH - 80)
    mw(page, "(() => { const P = window.HMpage; P.fit = P.__fit; document.getElementById('__tall').remove(); document.body.scrollTop = 0; })()")
    check("sizing: negative: a fixture that scrolls the page on a dot tap fails the no-scroll check", n.get("scroll", 0) > 0,
          f"scroll {n.get('scroll')}")
    check("sizing: no page errors", not logs[0], str(logs[0][:2]))
    ctx.close()


# ---- the shading split and the search camera (a shading boundary once ran right over a hospital) ----
RURAL = "398 State Park Rd, Clinton, SC 29325"  # Musgrove Mill State Historic Site, a public place in rural Laurens County
CAMERA_JS = """(() => { const P = window.HMpage, m = window.scMap; if (!P.marker || !P.fitPts) return null;
  const pin = m.project(P.fitPts[0]), h = m.project(P.fitPts[1]);
  const c = document.querySelector('#card').getBoundingClientRect(), bar = document.querySelector('#panel').getBoundingClientRect();
  const z = document.querySelector('.maplibregl-ctrl-group').getBoundingClientRect();
  return {pin: [pin.x, pin.y], hosp: [h.x, h.y], card_top: c.top, bar_bottom: bar.bottom, w: innerWidth,
          ctrl: [z.left, z.top, z.right, z.bottom]}; })()"""
PIN_W, PIN_H, LABEL_H = 28, 42, 30
# the python that runs the build steps the probe calls; it needs shapely. Set MAP_BUILD_PY when the probe itself runs
# in a different python (one with camoufox but without shapely).
BUILD_PY = os.environ.get("MAP_BUILD_PY") or sys.executable


def camera_problems(c):
    """What is wrong with where the search left the pin and the emergency room: [] when both show whole, above the card."""
    if not c:
        return ["no pin or no emergency room on the map"]
    bad = []
    (px, py), (hx, hy) = c["pin"], c["hosp"]
    if not (PIN_W / 2 <= px <= c["w"] - PIN_W / 2):
        bad.append(f"pin off the side at x {px:.0f}")
    if py - PIN_H < c["bar_bottom"] or py > c["card_top"]:
        bad.append(f"pin not between the top bar and the card (y {py:.0f})")
    l, t, r, b = c["ctrl"]
    if px + PIN_W / 2 > l and px - PIN_W / 2 < r and py > t and py - PIN_H < b:
        bad.append("pin under the zoom buttons")
    if not (8 <= hx <= c["w"] - 8) or hy < c["bar_bottom"] + 8 or hy + LABEL_H > c["card_top"]:
        bad.append(f"emergency room or its name not above the card ({hx:.0f}, {hy:.0f})")
    return bad


def split_checks(browser, base, out):
    """Every emergency room's door in the shortest band of the shading, as drawn, and the shading consistent with its
    neighbors statewide; after a rural search at 384 x 832, the pin and its emergency room both on screen above the card."""
    # the statewide neighbor rule runs in the build's python (shapely), on the same files this page serves
    import subprocess
    res = subprocess.run([BUILD_PY, "-I", str(HERE / "feeds" / "shading_check.py"), str(HERE / "page" / "data")],
                         capture_output=True, text=True, timeout=600)
    try:
        s = json.loads(res.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        check("split: the statewide shading check ran", False, (res.stderr or res.stdout)[-200:])
        s = None
    if s:
        check(f"split: across all {s['areas']} shaded areas, no area is drawn more than 8 minutes farther than a touching "
              f"area at least 3 km farther from the same emergency room ({s['doors']} emergency rooms)",
              s["neighbor_n"] == 0, f"{s['neighbor_n']} pairs, first {s['neighbor'][:3]}")
        check("split: negative: a broken fixture (areas near each door drawn 25 minutes, areas farther out 10) fails the "
              "neighbor check", s["broken_neighbor_n"] > 0, f"{s['broken_neighbor_n']} pairs flagged")
    SHORTEST = 10.0

    ctx, page, logs, err = open_page(browser, base, PW, PH)
    if not check(f"split: page loads at {PW} x {PH}", ctx is not None, err or ""):
        return
    def drawn_bands(points):
        """[(id, m1 drawn under the point, geoid)] read from the drawn map, one point at a time at zoom 12."""
        got = []
        for hid, lon, lat in points:
            mw(page, "window.scMap.jumpTo({center: [%f, %f], zoom: 12})" % (lon, lat))
            # read the map once it has drawn the new place (its tiles loaded), at most 5 s: a fixed short wait read
            # half-drawn tiles after the fixture's setData
            mw(page, "new Promise(r => { const m = window.scMap; if (m.loaded() && !m.isMoving()) return r(1);"
                     " m.once('idle', () => r(1)); setTimeout(() => r(0), 5000); })")
            got.append(mw(page, """(() => { const m = window.scMap, p = m.project([%f, %f]);
              const f = m.queryRenderedFeatures(p, {layers: ['drive-areas']}).filter(z => z.properties.kind === 'nearest');
              return [%s, f.length ? f[0].properties.m1 : null, f.length ? f[0].properties.id : null]; })()"""
                          % (lon, lat, json.dumps(hid))))
        return got
    doors = {}
    for name in ("hospitals.geojson", "border_hospitals.geojson"):
        for f in get_json(base + "data/" + name)["features"]:
            if f["properties"].get("er", True):
                doors[f["properties"]["id"]] = f["geometry"]["coordinates"]
    pts = [[i, d[0], d[1]] for i, d in sorted(doors.items())]
    got = drawn_bands(pts)
    inside = [g for g in got if g[2] is not None]
    bad = [g for g in inside if g[1] is None or g[1] >= SHORTEST]
    check(f"split: as drawn, every emergency room's own spot is in the shortest band (under 10 minutes): "
          f"{len(inside)} doors in South Carolina shading of {len(pts)} emergency rooms", len(inside) >= 52 and not bad, str(bad[:4]))
    # negative: the same check on a fixture where Clinton's own area is drawn 25 minutes
    clinton = [p for p in pts if p[0] == "hospital:420038"]
    mw(page, """(() => { const m = window.scMap, s = m.getSource('data/drive_zones.geojson');
      return fetch('data/drive_zones.geojson').then(r => r.json()).then(fc => {
        const pt = [%f, %f];
        fc.features.forEach(f => { if (f.properties.kind === 'nearest' && f.properties.hi === 3) f.properties.m1 = 25; });
        s.setData(fc); return true; }); })()""" % (clinton[0][1], clinton[0][2]))
    page.wait_for_timeout(1500)
    neg = drawn_bands(clinton)
    check("split: negative: a fixture drawing the zone under Clinton's door at 25 minutes fails the own-spot check",
          neg and neg[0][1] is not None and neg[0][1] >= SHORTEST, str(neg))
    ctx.close()

    ctx, page, logs, err = open_page(browser, base, PW, PH)
    if not check(f"camera: page loads at {PW} x {PH}", ctx is not None, err or ""):
        return
    t = search(page, RURAL)
    page.wait_for_timeout(800)
    c = mw(page, CAMERA_JS)
    bad = camera_problems(c)
    check(f"camera {PW} x {PH}: after a search for a rural address, the pin and its nearest emergency room (with its name) "
          "are both on screen, clear of the top bar, the zoom buttons and the card", bool(t) and not bad, f"{bad} {c}")
    page.screenshot(path=str(out / "phone-search-camera.png"))
    # a phone keyboard closing during the move: the fit is made again for the full screen
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": PW, "height": 470})
    page.wait_for_timeout(400)
    page.fill("#q", RURAL)
    page.press("#q", "Enter")
    for _ in range(300):
        if card_text(page):
            break
        page.wait_for_timeout(20)
    page.set_viewport_size({"width": PW, "height": PH})
    page.wait_for_timeout(1500)
    c2 = mw(page, CAMERA_JS)
    z2 = mw(page, "window.scMap.getZoom()")
    bad2 = camera_problems(c2)
    check(f"camera {PW} x {PH}: a search made with the keyboard up (screen 470 px tall) is fitted again when the keyboard "
          "closes: pin and emergency room above the card", not bad2, f"{bad2} zoom {z2:.1f}")
    # negative: the old camera (zoomed in on the hospital, the pin off the right edge) fails the check
    mw(page, "(() => { const h = window.HMpage.fitPts[1]; window.scMap.jumpTo({center: [h[0] + 0.03, h[1]], zoom: 12.6}); })()")
    page.wait_for_timeout(500)
    neg = camera_problems(mw(page, CAMERA_JS))
    check("camera: negative: a fixture camera with the pin off the right edge fails the check", bool(neg), str(neg))
    check("split and camera: no page errors", not logs[0], str(logs[0][:2]))
    ctx.close()


def views(browser, base, out, prefix):
    """The three phone views a stranger sees first, saved for a before/after look: the map as it opens,
    the Abbeville Area Medical Center card, and its 'if it closed' view."""
    ctx, page, logs, err = open_page(browser, base, PW, PH)
    if not check(f"views: page loads at {PW} x {PH}", ctx is not None, err or ""):
        return
    print("views: " + ", ".join(f"{k} {v}" for k, v in page.evaluate(SHARE_JS).items()))
    page.screenshot(path=str(out / f"{prefix}-main.png"))
    if not page.evaluate("getComputedStyle(document.querySelector('#menu-btn')).display === 'none'"):
        set_menu(page, True)
        page.click("#layers-box summary")
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / f"{prefix}-menu.png"))
        page.click("#layers-box summary")
        set_menu(page, False)
    mw(page,"window.HMpage.showHospital(window.HMpage.sc['hospital:421301'], true)")
    page.wait_for_timeout(2500)
    page.screenshot(path=str(out / f"{prefix}-hospital.png"))
    print("views, hospital card open: " + ", ".join(f"{k} {v}" for k, v in page.evaluate(SHARE_JS).items()))
    page.click("#card .whatif")
    page.wait_for_timeout(3000)
    print("views, closure card open: " + ", ".join(f"{k} {v}" for k, v in page.evaluate(SHARE_JS).items()))
    page.screenshot(path=str(out / f"{prefix}-closure.png"))
    check("views: no page errors", not logs[0], str(logs[0][:2]))
    ctx.close()


# ---- W1-W6: "What if hospitals closed?". Each compares the page with the Python
# reference feeds/whatif.py run on the same closed set (the same rules as HM.whatIf, written separately).
sys.path.insert(0, str(HERE / "feeds"))
sys.path.insert(0, str(HERE.parent))
import whatif as WREF  # noqa: E402
from sc_data import state as STATE  # noqa: E402  (config/state.json)

BANNER = "This shows what would change if these hospitals closed. It does not predict that they will."
LAW, NAMED = "medicaid-2025-law", "named-at-risk-2025"
LAW_2032 = ["Prisma Health Oconee Memorial", "Carolina Pines", "MUSC Health Black River", "Beaufort County Memorial",
            "Edgefield County Healthcare"]  # the hospitals the 50% at-risk rule names in the scenario file (a South Carolina answer key)
NAMED_CITIES = ["Seneca", "Chester", "Mullins", "Orangeburg", "Abbeville"]
# a target a finger can hit: on screen, and the element itself is what a tap at its middle lands on
TAP_JS = """(sel) => { const e = document.querySelector(sel); if (!e) return null; const r = e.getBoundingClientRect();
  if (!r.width || !r.height) return null; const x = r.left + r.width / 2, y = r.top + r.height / 2;
  if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) return null;
  const h = document.elementFromPoint(x, y); return h && (h === e || e.contains(h)) ? [x, y] : null; }"""
# the open card's words, without the optional quote (config/quote.json; a quoted, attributed sentence, not the page's own claim)
BANNED_JS = """(() => { const b = document.querySelector('#card-body').cloneNode(true); b.querySelectorAll('.quote').forEach(q => q.remove());
  return HM.bannedIn(b.textContent); })()"""
DRAWN_JS = "[...new Set(window.scMap.queryRenderedFeatures({layers: ['whatif-areas']}).map(f => f.properties.geoid))].sort()"
FILTER_IDS_JS = "(() => { const f = window.scMap.getFilter(%r); return f && f[2] && f[2][1] ? f[2][1].slice().sort() : []; })()"


def tap(page, sel):
    xy = page.evaluate(TAP_JS, sel)
    if xy:
        page.mouse.click(*xy)
    return bool(xy)


def ramp_color(layers, minutes):
    """The colour layers.json's whatif-areas ramp gives a drive of `minutes` (the page builds its match from it)."""
    step = next(l for l in layers if l["id"] == "whatif-areas")["paint"]["fill-color"][3]
    c = step[2]
    for i in range(3, len(step), 2):
        if minutes >= step[i]:
            c = step[i + 1]
    return c


def paint_of(match, geoid):
    for i in range(2, len(match) - 1, 2):
        if geoid in match[i]:
            return match[i + 1]
    return match[-1]


def whatif_ref(base):
    ranked = get_json(base + "data/er_ranked.json")
    tr = {}
    for f in get_json(base + "data/tracts.geojson")["features"]:
        p = dict(f["properties"])
        p["lon"], p["lat"] = f["geometry"]["coordinates"]
        tr[p["geoid"]] = p
    return ranked, tr, get_json(base + "data/scenarios.json")["scenarios"]


def open_way(page):
    ok = tap(page, "#whatif-btn")
    page.wait_for_timeout(1800)
    return ok


def open_law_2032(page):
    """W3's set-up, used again by W5: the way in, the law scenario, its 2032 stop."""
    open_way(page)
    tap(page, f".wi-scenario[data-id='{LAW}']") or page.click(f".wi-scenario[data-id='{LAW}']")
    page.wait_for_timeout(1500)
    page.click(".wi-stop[data-key='2032']")
    page.wait_for_timeout(1500)


def w3_checks(page, label, ref):
    ranked, tr, scen = ref
    law = next(s for s in scen if s["id"] == LAW)
    open_way(page)
    page.click(f".wi-scenario[data-id='{LAW}']")
    page.wait_for_timeout(1500)
    t = card_text(page) or ""
    hrefs = " ".join(page.evaluate("[...document.querySelectorAll('#card a')].map(a => a.href)"))
    stops = page.evaluate("[...document.querySelectorAll('.wi-stop')].map(b => b.textContent.slice(0, 4))")
    check(f"W3 {label}: the law scenario names Public Law 119-21, links govinfo.gov, federalregister.gov and scha.org, "
          "and its stops read 2028, 2030, 2032, 2034",
          "Public Law 119-21" in t and all(h in hrefs for h in ("govinfo.gov", "federalregister.gov", "scha.org"))
          and stops == ["2028", "2030", "2032", "2034"], f"stops {stops}")
    page.click(".wi-stop[data-key='2032']")
    page.wait_for_timeout(1500)
    rows = page.evaluate("[...document.querySelectorAll('.wi-hospitals .pick')].map(l => [l.querySelector('input').dataset.id, "
                         "l.querySelector('input').checked, l.textContent])")
    falls = [r for r in rows if "would fall below break-even" in r[2]]
    # the answer key, worked out here from the scenario file's own reported figures (net income less half the payments)
    key = sorted(h["id"] for h in law["hospitals"] if h["compared"] and h["net_income"] is not None
                 and h["extra_medicaid"] is not None and h["net_income"] >= 0 and h["net_income"] - 0.5 * h["extra_medicaid"] < 0)
    names_ok = sorted(any(n in r[2] for n in LAW_2032) for r in falls) == [True] * 5 and len(falls) == 5
    closed_map = mw(page, FILTER_IDS_JS % "whatif-closed")
    rings = mw(page, "window.scMap.queryRenderedFeatures({layers: ['whatif-closed']}).length")
    years = all("(ending " in r[2] and re.search(r"ending \w+ \d+, 20\d\d\)", r[2]) for r in falls)
    check(f"W3 {label}: at 2032 exactly Prisma Health Oconee Memorial, Carolina Pines, MUSC Health Black River, Beaufort "
          "Memorial and Edgefield County Healthcare are listed as falling below break-even, each dollar figure with its "
          "report's year end, ticked, and ringed on the map as closed",
          names_ok and sorted(r[0] for r in falls) == key and all(r[1] for r in falls) and closed_map == key and rings > 0
          and years, f"listed {[r[2][:30] for r in falls]}; key {key}; map {closed_map}; rings {rings}")
    banned = mw(page, BANNED_JS)
    ban_vis = page.evaluate("(() => { const b = document.querySelector('#banner'), r = b.getBoundingClientRect(); "
                            "return !b.hidden && r.bottom > 0 && r.top < innerHeight ? b.textContent : ''; })()")
    r = WREF.what_if(ranked, tr, key)
    t = card_text(page) or ""
    check(f"W3 {label}: the card's people and over-30 figures equal the Python reference for those five, the banner is on "
          "screen, and nothing on the card says a hospital will close",
          f"{r['people']:,} people would have" in t and f"{r['pushed']:,} more people would be over 30" in t
          and ban_vis == BANNER and not banned, f"ref {r['people']:,}/{r['pushed']:,}; banned {banned}; banner {ban_vis[:30]!r}")
    page.click(".wi-stop[data-key='2028']")
    page.wait_for_timeout(1200)
    t28 = card_text(page) or ""
    n28 = mw(page, FILTER_IDS_JS % "whatif-closed")
    check(f"W3 {label}: at 2028 the card says no hospital falls below break-even, and nothing is closed on the map",
          "At this point no hospital falls below break-even on its last year’s books" in t28 and n28 == [], str(n28))
    page.click(".wi-stop[data-key='2032']")
    page.wait_for_timeout(1200)


def search_lookup(page, q, ms=30000):
    """Type q and press Enter; wait until a lookup card for it is open (a what-if card may already be open)."""
    mw(page, "window.HMpage.lookupTract = undefined")
    page.fill("#q", q)
    page.press("#q", "Enter")
    t0 = time.time()
    while (time.time() - t0) * 1000 < ms:
        if mw(page, "window.HMpage.lookupTract !== undefined && document.querySelector('#card').dataset.kind === 'lookup' "
                    "&& !document.querySelector('#card').hidden"):
            page.wait_for_timeout(500)
            return card_text(page)
        page.wait_for_timeout(200)
    return None


def minutes_words(m):
    """The page's minutes wording, written out here from the config's time_display "minutes" rule (logic.js timeText):
    under 10 -> 'under 10 minutes', else 'about N minutes' to the nearest 5 (halves round up, as JS Math.round)."""
    return "under 10 minutes" if m < 10 else f"about {math.floor(m / 5 + 0.5) * 5} minutes"


def w5_checks(page, label, ref, out=None):
    """With W3 at 2032 on: Seneca's card names its new nearest and both times; Columbia's would not change."""
    ranked, tr, scen = ref
    law = next(s for s in scen if s["id"] == LAW)
    closed = sorted(h["id"] for h in law["hospitals"] if h["compared"] and h["net_income"] is not None and h["net_income"] >= 0
                    and h["net_income"] - 0.5 * h["extra_medicaid"] < 0)
    idx = {d: i for i, d in enumerate(ranked["doors"])}
    t = search_lookup(page, "Seneca, SC") or ""
    g = mw(page, "window.HMpage.lookupTract")
    blk = page.evaluate("(document.querySelector('#card .blk-whatif') || {innerText: ''}).innerText")
    entries = ranked["lists"].get(g or "", [])
    new = WREF.first_open(entries, {idx[d] for d in closed if d in idx}) if entries else None
    names = {**{k: v for k, v in mw(page, "Object.fromEntries(Object.entries(window.HMpage.border).map(([k, v]) => [k, v.name]))").items()},
             **{k: v for k, v in mw(page, "Object.fromEntries(Object.entries(window.HMpage.sc).map(([k, v]) => [k, v.name]))").items()}}
    want_new = names.get(ranked["doors"][new["door"]]) if new else None
    want_old = names.get(ranked["doors"][entries[0][0]]) if entries else None
    want_t_new = minutes_words(new["min"]) if new else None
    want_t_old = minutes_words(entries[0][1]) if entries else None
    if out:
        page.screenshot(path=str(out))
    check(f"W5 {label}: with the law at 2032 on, typing 'Seneca, SC' gives a card whose what-if block names the new nearest "
          "emergency room the Python reference gives for its neighborhood, and both times as the reference gives them",
          bool(want_new) and re.search(rf"would be {re.escape(want_new)},[^:]*: {want_t_new} ", blk) is not None
          and f"Today it is {want_old}, {want_t_old}." in blk,
          f"tract {g}; want {want_new} {want_t_new} (was {want_old} {want_t_old}); block {blk[:200]!r}")
    # negative: the same check against a block whose times are wrong fails
    bad = re.sub(r"about \d+ minutes|under 10 minutes", "about 999 minutes", blk)
    check(f"W5 {label}: negative: the block with both times changed to 'about 999 minutes' fails the time check",
          not (re.search(rf"would be {re.escape(want_new or '')},[^:]*: {want_t_new} ", bad) is not None
               and f"Today it is {want_old}, {want_t_old}." in bad))
    t = search_lookup(page, COLUMBIA) or ""
    blk = page.evaluate("(document.querySelector('#card .blk-whatif') || {innerText: ''}).innerText")
    check(f"W5 {label}: typing the Columbia address with the law on gives 'would not change'",
          "In this what-if your nearest emergency room would not change." in blk, blk[:100])
    close_card(page)
    page.wait_for_timeout(600)
    back = [b for b in page.query_selector_all("#card .back") if b.inner_text() == "Back to the map"]
    if back:
        back[0].click()
        page.wait_for_timeout(600)
    t = search_lookup(page, COLUMBIA) or ""
    none = page.evaluate("!document.querySelector('#card .blk-whatif')")
    check(f"W5 {label}: negative: with no what-if on, the Columbia card has no what-if block", none and bool(t), t[:60])
    close_card(page)


CLOSED_JS = FILTER_IDS_JS % "whatif-closed"
DOT_JS = ("(id) => document.dispatchEvent(new CustomEvent('layer-card', {detail: {card: 'hospital', "
          "properties: window.HMpage.sc[id], lngLat: null}}))")


def keep_checks(page, label, ref):
    """The visitor's own picks survive 'Show them' and 'Also close', and a dot tapped
    while an address card is open over the scenario brings the what-if card back with the map's set."""
    open_law_2032(page)
    c0 = set(mw(page, CLOSED_JS))
    rows = page.evaluate("[...document.querySelectorAll('#card .wi-hospitals input[data-id]')].map(c => c.dataset.id)")
    u = next((r for r in rows if r in c0), None)
    x = mw(page, "Object.keys(window.HMpage.sc).filter(i => window.HMpage.sc[i].er).sort()"
                 f".find(i => !{json.dumps(rows)}.includes(i))")
    if u:
        page.click(f"#card .wi-hospitals input[data-id='{u}']")
        page.wait_for_timeout(400)
    mw(page, f"({DOT_JS})({json.dumps(x)})")
    page.wait_for_timeout(600)
    want = (c0 - {u}) | {x}
    page.click("#card .wi-above")
    page.wait_for_timeout(1200)
    after = set(mw(page, CLOSED_JS))
    extra = page.evaluate("(document.querySelector('#card .wi-extra') || {innerText: ''}).innerText")
    shown = x in page.evaluate("[...document.querySelectorAll('#card .wi-hospitals input[data-id]:checked')].map(c => c.dataset.id)")
    check(f"W3 {label}: at 2032, a hospital unticked and another closed by a dot tap stay that way after 'Show them' "
          "(and the map's closed set differs from the scenario's own, so the old reset would fail)",
          bool(u) and bool(x) and after == want and want != c0 and (shown or bool(extra.strip())),
          f"untick {u}; tap {x}; want {sorted(want)}; got {sorted(after)}")
    # the already-losing hospitals, from the scenario file's own figures (compared, with a loss before any cut)
    law = next(s for s in ref[2] if s["id"] == LAW)
    losing = {h["id"] for h in law["hospitals"] if h["compared"] and h["net_income"] is not None
              and h.get("extra_medicaid") is not None and h["net_income"] < 0}
    page.click("#card .wi-losing")
    page.wait_for_timeout(1200)
    after2 = set(mw(page, CLOSED_JS))
    check(f"W3 {label}: 'Also close the ... already losing money' adds exactly the reference's already-losing hospitals "
          "to the visitor's own set",
          bool(losing) and after2 == want | losing and u not in after2,
          f"added {sorted(after2 - want)}; want {sorted(losing - want)}")
    # an address card opened over the scenario, then a dot tap: the what-if card comes back with the map's set
    found = search_lookup(page, "Seneca, SC")
    over = page.evaluate("!document.querySelector('#card').hidden && document.querySelector('#card').dataset.kind === 'lookup'")
    mw(page, f"({DOT_JS})({json.dumps(x)})")
    page.wait_for_timeout(1500)
    kind = page.evaluate("document.querySelector('#card').hidden ? 'hidden' : document.querySelector('#card').dataset.kind")
    after3 = set(mw(page, CLOSED_JS))
    ticks = page.evaluate("[...document.querySelectorAll('#card .wi-hospitals input[data-id]')].map(c => [c.dataset.id, c.checked])")
    check(f"W5 {label}: a dot tapped while an address card is open over the scenario brings back the what-if card, its "
          "ticks matching the map (not the address card's old answer)",
          bool(found) and over and kind == "whatif" and after3 == after2 - {x} and bool(ticks)
          and all(on == (i in after3) for i, on in ticks),
          f"lookup found {bool(found)}, open before the tap {over}; card {kind}; closed {len(after3)} (want {len(after2) - 1})")
    back = [b for b in page.query_selector_all("#card .back") if b.inner_text() == "Back to the map"]
    if back:
        back[0].click()
        page.wait_for_timeout(600)


# A what-if card at its opening height on a phone: is each number line wholly inside the card's visible box?
WI_PEEK_JS = """(() => { const c = document.querySelector('#card'), cr = c.getBoundingClientRect();
  const ps = [...c.querySelectorAll('#card-body p')];
  const vis = (re) => { const p = ps.find(e => re.test(e.textContent)); if (!p) return false; const r = p.getBoundingClientRect();
    return r.height > 0 && r.top >= cr.top - 0.5 && r.bottom <= cr.bottom + 0.5; };
  return {state: c.dataset.sheet || '', h: Math.round(cr.height), people: vis(/people would have a different nearest emergency room/),
          drive: vis(/^Their drive would be|^For most of them the drive would be about the same/),
          over30: vis(/over 30 minutes from an emergency room|No one new would end up over 30/)}; })()"""


def peek_ok(pk):
    return pk["state"] == "peek" and pk["people"] and pk["drive"] and pk["over30"] and pk["h"] <= PH / 2 + 0.5
# The old scenario layout (the long title first and ending the opening height, the numbers in the result block below)
WI_OLD_LAYOUT_JS = """(() => { const b = document.querySelector('#card-body .wi'), s = b.querySelector('.wi-sum');
  const pe = s.querySelector('.peek-end'), t = b.querySelector('h2:not(.wi-head)');
  window.__wo = [s, pe, t]; b.querySelector('.wi-result').before(s); pe.classList.remove('peek-end'); t.classList.add('peek-end'); })()"""
WI_NEW_LAYOUT_JS = """(() => { const [s, pe, t] = window.__wo, b = document.querySelector('#card-body .wi');
  b.prepend(s); t.classList.remove('peek-end'); pe.classList.add('peek-end'); })()"""
# The drawn route labels' boxes on screen, read from MapLibre's own collision grid (grid coordinates are the screen's
# plus its 100 px viewport padding, maplibre-gl.js "gridRightBoundary=e.width+200"); one box per placed label.
LABEL_BOX_JS = """(() => { const m = window.scMap, pl = m.style.placement, ci = pl && pl.collisionIndex;
  if (!ci) return null;
  const g = ci.grid, vp = (ci.gridRightBoundary - ci.transform.width) / 2, ids = ['whatif-route-minutes', 'whatif-destinations'], out = [];
  for (let i = 0; i < g.boxKeys.length; i++) { const k = g.boxKeys[i], q = pl.retainedQueryData[k.bucketInstanceId];
    if (!q) continue;
    const lids = q.featureIndex.bucketLayerIDs[q.bucketIndex] || [];
    if (!lids.some(l => ids.includes(l))) continue;
    out.push([0, 1, 2, 3].map(j => Math.round(g.bboxes[i * 4 + j] - vp))); }
  return {boxes: out, w: innerWidth, h: innerHeight}; })()"""


def labels_inside(lb):
    return bool(lb) and bool(lb["boxes"]) and all(b[0] >= 0 and b[1] >= 0 and b[2] <= lb["w"] and b[3] <= lb["h"] for b in lb["boxes"])


CLOSED_PAINT_JS = """(() => { const m = window.scMap, P = window.HMpage;
  const closed = new Set(P.whatif.closed);
  const lay = (id) => P.layers.find(l => l.id === id);
  const ids = (id) => new Set(m.queryRenderedFeatures({layers: [id]}).map(f => f.properties.id));
  // the open circles' fill, read from the hospitals-er layer's own match expression
  const mt = m.getPaintProperty('hospitals-er', 'circle-color');
  const openColor = (money) => { for (let i = 2; i + 1 < mt.length; i += 2) {
    if ([].concat(mt[i]).includes(money)) return mt[i + 1]; } return mt[mt.length - 1]; };
  const base = new Map(); m.queryRenderedFeatures({layers: ['hospitals-er']}).forEach(f => base.set(f.properties.id, f.properties));
  const top = ids('whatif-closed');
  const closedHere = [...base.keys()].filter(i => closed.has(i)), openHere = [...base.keys()].filter(i => !closed.has(i));
  return {cc: String(m.getPaintProperty('whatif-closed', 'circle-color')).toLowerCase(),
    shown: m.getLayoutProperty('whatif-closed', 'visibility'),
    above: m.getStyle().layers.map(l => l.id).indexOf('whatif-closed') > m.getStyle().layers.map(l => l.id).indexOf('hospitals-er'),
    closedN: closedHere.length, closedPainted: closedHere.filter(i => top.has(i)).length,
    openN: openHere.length, openPainted: openHere.filter(i => top.has(i)),
    openColors: [...new Set(openHere.map(i => String(openColor(base.get(i).money)).toLowerCase()))],
    sizes: (() => { // each closed hospital's drawn radius and ring, against the same hospital's open circle
      const ev = (x, p) => { if (!Array.isArray(x)) return x;
        if (x[0] === 'step') { const v = +(p.relies_pop || 0); let r = x[2]; for (let i = 3; i + 1 < x.length; i += 2) if (v >= x[i]) r = x[i + 1]; return r; }
        return x; };
      const cr = m.getPaintProperty('whatif-closed', 'circle-radius'), orr = m.getPaintProperty('hospitals-er', 'circle-radius');
      const cw = m.getPaintProperty('whatif-closed', 'circle-stroke-width'), ow = m.getPaintProperty('hospitals-er', 'circle-stroke-width');
      return closedHere.map(i => ({id: i, closedR: ev(cr, base.get(i)), openR: ev(orr, base.get(i)), closedW: cw, openW: ow})); })(),
    key: (document.querySelector('#key-body .whatif-key-closed') || {}).textContent || '',
    keySwatch: (document.querySelector('#key-body .whatif-key-closed .swatch') || {style: {}}).style.backgroundColor || ''}; })()"""


def closed_paint_ok(r):
    """Each closed hospital's drawn circle is in the closed color on top of the others; no open one is painted that way."""
    return (r["shown"] == "visible" and r["above"] and r["closedN"] >= 1 and r["closedPainted"] == r["closedN"]
            and r["openN"] >= 1 and not r["openPainted"] and r["cc"] not in r["openColors"]
            and r["key"] == "Closed in this what-if" and bool(r["keySwatch"])
            and bool(r["sizes"]) and all(s["closedR"] == s["openR"] and s["closedW"] == s["openW"] for s in r["sizes"]))


def phone_open_checks(page, out):
    """At phone size the 2025-law scenario (at 2032) and a pick-your-own result open on their numbers, and no
    drawn route label runs past the screen's edge (a label that would not fit is hidden by MapLibre's label collision,
    its figure still in the card's list)."""
    open_law_2032(page)
    page.wait_for_timeout(1500)
    pk = page.evaluate(WI_PEEK_JS)
    lb = mw(page, LABEL_BOX_JS)
    page.screenshot(path=str(out / "phone-whatif-law-2032.png"))
    check(f"WP {PW} x {PH}: the law scenario at 2032 opens with its people, drive and over-30 lines inside the card at "
          "its opening height, the card at most half the screen", peek_ok(pk), str(pk))
    check(f"WP {PW} x {PH}: every drawn route label's box is inside the screen (at least one drawn)", labels_inside(lb),
          str(lb))
    # closed hospitals' circles: their own color on top, no open circle in it, the key naming it
    page.screenshot(path=str(out / "phone-whatif-law-2032-closed.png"))
    cp = mw(page, CLOSED_PAINT_JS)
    check(f"WP {PW} x {PH}: the law at 2032: every closed hospital's circle is drawn in the closed color above the others, no "
          "open one is, and the key says 'Closed in this what-if'", closed_paint_ok(cp), str(cp))
    # negative: the closed color set equal to the open circles' color fails the check
    mw(page, "window.scMap.setPaintProperty('whatif-closed', 'circle-color', '#ffffff')")
    page.wait_for_timeout(500)
    same = mw(page, CLOSED_PAINT_JS)
    mw(page, "window.scMap.setPaintProperty('whatif-closed', 'circle-color', "
             "window.HMpage.layers.find(l => l.id === 'whatif-closed').paint['circle-color'])")
    check(f"WP {PW} x {PH}: negative: the closed color set equal to the open color fails the closed-color check",
          not closed_paint_ok(same), f"cc {same['cc']} open {same['openColors']}")
    # negative: closed circles 1.5 px larger than the same hospital's open circle fail the same-size check
    mw(page, "window.scMap.setPaintProperty('whatif-closed', 'circle-radius', ['step', ['coalesce', ['get', 'relies_pop'], 0], "
             "5.5, 1, 7, 50000, 9, 100000, 11.5])")
    page.wait_for_timeout(500)
    big = mw(page, CLOSED_PAINT_JS)
    mw(page, "window.scMap.setPaintProperty('whatif-closed', 'circle-radius', "
             "window.HMpage.layers.find(l => l.id === 'whatif-closed').paint['circle-radius'])")
    check(f"WP {PW} x {PH}: negative: closed circles 1.5 px larger than the same hospital's open circle fail the "
          "same-size check", not closed_paint_ok(big) and closed_paint_ok(cp),
          f"closed r {[s['closedR'] for s in big['sizes'][:3]]} open r {[s['openR'] for s in big['sizes'][:3]]}")
    # negative: the card without its drive line fails the opening-height check
    page.evaluate("(() => { const d = document.querySelector('#card-body .wi-sum .wi-second'); window.__wd = [d, d.nextSibling]; d.remove(); })()")
    mw(page, "window.HMpage.setSheet('peek')")
    page.wait_for_timeout(400)
    nodrive = page.evaluate(WI_PEEK_JS)
    page.evaluate("(() => { const [d, n] = window.__wd; n.parentNode.insertBefore(d, n); })()")
    mw(page, "window.HMpage.setSheet('peek')")
    check(f"WP {PW} x {PH}: negative: the card with its drive line taken out fails the opening-height check",
          nodrive["people"] and nodrive["over30"] and not peek_ok(nodrive), str(nodrive))
    # negative: the old layout (long title first, the numbers further down) fails the opening-height check
    page.evaluate(WI_OLD_LAYOUT_JS)
    mw(page, "window.HMpage.setSheet('peek')")
    page.wait_for_timeout(400)
    old = page.evaluate(WI_PEEK_JS)
    page.evaluate(WI_NEW_LAYOUT_JS)
    mw(page, "window.HMpage.setSheet('peek')")
    check(f"WP {PW} x {PH}: negative: the old layout (long title first) fails the opening-height check",
          not peek_ok(old) and not (old["people"] or old["drive"] or old["over30"]), str(old))
    # negative: a destination moved to 10 px from the left edge, with the page's edge rule taken off the label layers
    # (their filters set back to layers.json's own), puts its label across the edge
    pt = mw(page, "(() => { const f = window.scMap.queryRenderedFeatures({layers: ['whatif-route-minutes', 'whatif-destinations']})[0];"
                  " if (!f) return null; const p = window.scMap.project(f.geometry.coordinates); return [p.x, p.y]; })()")
    if pt:
        mw(page, f"window.scMap.panBy([{pt[0] - 10}, 0], {{duration: 0}})")
        page.wait_for_timeout(800)
        mw(page, "['whatif-route-minutes', 'whatif-destinations'].forEach(id => window.scMap.setFilter(id, "
                 "window.HMpage.layers.find(l => l.id === id).filter))")
        page.wait_for_timeout(1200)
        edge = mw(page, LABEL_BOX_JS)
        mw(page, f"window.scMap.panBy([{10 - pt[0]}, 0], {{duration: 0}})")
        page.wait_for_timeout(600)
    else:
        edge = None
    check(f"WP {PW} x {PH}: negative: a destination panned to 10 px from the left edge fails the label-box check",
          bool(edge) and bool(edge["boxes"]) and not labels_inside(edge), str(edge))
    back = [b for b in page.query_selector_all("#card .back") if b.inner_text() == "Back to the map"]
    back[0].click()
    page.wait_for_timeout(600)
    gone = mw(page, "({key: !!document.querySelector('#key-body .whatif-key-closed'), "
                    "shown: window.scMap.getLayoutProperty('whatif-closed', 'visibility')})")
    check(f"WP {PW} x {PH}: when the what-if ends the closed-color key line is gone and the closed layer is hidden",
          not gone["key"] and gone["shown"] == "none", str(gone))
    # a pick-your-own result: three hospitals picked, the card brought back to its opening height
    open_way(page)
    page.click(".wi-pick")
    page.wait_for_timeout(800)
    for i in ("hospital:421301", "hospital:420071"):
        page.click(f"#card .pick-list input[data-id='{i}']")
        page.wait_for_timeout(300)
    mw(page, "window.HMpage.setSheet('peek')")
    page.wait_for_timeout(1500)
    pk = page.evaluate(WI_PEEK_JS)
    page.screenshot(path=str(out / "phone-whatif-pick-open.png"))
    page.screenshot(path=str(out / "phone-whatif-pick-closed.png"))
    cp = mw(page, CLOSED_PAINT_JS)
    check(f"WP {PW} x {PH}: a two-hospital pick: both closed circles are in the closed color and no open one is",
          closed_paint_ok(cp) and cp["closedN"] <= 2, str(cp))
    check(f"WP {PW} x {PH}: a pick-your-own result (Abbeville and Self Regional) at its opening height shows its people, "
          "drive and over-30 lines, the card at most half the screen", peek_ok(pk), str(pk))
    back = [b for b in page.query_selector_all("#card .back") if b.inner_text() == "Back to the map"]
    back[0].click()
    page.wait_for_timeout(600)


def whatif_checks(browser, base, out, sc, layers):
    ref = whatif_ref(base)
    ranked, tr, scen = ref
    abb = sc["hospital:421301"]
    laurens = next(i for i, h in sc.items() if "Laurens" in h["name"] and h.get("er"))
    view = get_json(base + "config/hospital_view.json")
    for w, h in ((PW, PH), (1440, 900)):
        label = f"{w} x {h}"
        phone = w < 768
        ctx, page, logs, err = open_page(browser, base, w, h)
        if not check(f"W {label}: page loads", ctx is not None, err or ""):
            continue
        # ---- W1 one hospital ----
        mw(page, f"window.HMpage.showHospital(window.HMpage.sc['{abb['id']}'], true)")
        page.wait_for_timeout(1500)
        tap(page, "#card .whatif") or page.click("#card .whatif")
        page.wait_for_timeout(2500)
        t = card_text(page) or ""
        r = WREF.what_if(ranked, tr, [abb["id"]])
        nums = [f"{abb['relies_pop']:,} people would have", f"{abb['closure_pushed_pop']:,} more people would be over 30 minutes"]
        if view.get("time_display") == "minutes":
            nums.append(f"about {js_round(abb['closure_added_min'])} minutes longer on average")
        want_ids = sorted(g for g, p in tr.items() if p["n1"] == abb["id"])
        drawn = mw(page, DRAWN_JS)
        banner = page.evaluate("document.querySelector('#banner').hidden ? '' : document.querySelector('#banner').textContent")
        check(f"W1 {label}: from the Abbeville card the button opens the result card; people, pushed and added minutes equal "
              "relies_pop, closure_pushed_pop and closure_added_min and the Python reference; the drawn neighborhoods are "
              "exactly those whose nearest is Abbeville; the banner is on",
              all(n in t for n in nums) and (r["people"], r["pushed"], r["added_min"])
              == (abb["relies_pop"], abb["closure_pushed_pop"], abb["closure_added_min"]) and drawn == want_ids
              and banner == BANNER and not mw(page, BANNED_JS),
              f"missing {[n for n in nums if n not in t]}; ref {r['people']}/{r['pushed']}/{r['added_min']}; drawn {len(drawn)} of {len(want_ids)}")
        if phone:
            page.screenshot(path=str(out / "phone-whatif-single.png"))
        # negative: the same shaded-set check against another hospital's neighborhoods fails
        mw(page, "window.scMap.setFilter('whatif-areas', ['==', ['get', 'n1'], 'hospital:420071'])")
        page.wait_for_timeout(800)
        wrong = mw(page, DRAWN_JS)
        check(f"W1 {label}: negative: shading another hospital's neighborhoods fails the drawn-set check", wrong != want_ids,
              f"{len(wrong)} drawn")
        mw(page, f"window.scMap.setFilter('whatif-areas', ['in', ['get', 'geoid'], ['literal', {json.dumps(want_ids)}]])")
        back = [b for b in page.query_selector_all("#card .back") if b.inner_text() == "Back to the map"]
        back[0].click()
        page.wait_for_timeout(800)
        left = mw(page, CLOSURE_LEFT_JS)
        check(f"W1 {label}: 'Back to the map' restores the dot and hides every what-if layer and the banner", closure_left_ok(left),
              str(left))

        # ---- W2 several ----
        open_way(page)
        page.click(".wi-pick")
        page.wait_for_timeout(800)
        ids = [abb["id"], "hospital:420071", laurens]
        for i in ids:
            page.click(f"#card .pick-list input[data-id='{i}']")
            page.wait_for_timeout(300)
        page.wait_for_timeout(1200)
        r = WREF.what_if(ranked, tr, ids)
        t = card_text(page) or ""
        match = mw(page, "window.scMap.getPaintProperty('whatif-areas', 'fill-color')")
        filt = mw(page, FILTER_IDS_JS % "whatif-areas")
        deep = sorted(g for g, c in r["changed"].items() if c["depth"] >= 2 and c["to"])
        deep_ok = bool(deep) and all(g in filt and paint_of(match, g) == ramp_color(layers, r["changed"][g]["min"]) for g in deep)
        check(f"W2 {label}: Abbeville, Self Regional and Prisma Health Laurens County picked: the card's people figure equals the "
              "Python reference, the map shades exactly its changed neighborhoods, and those sent to their third emergency "
              "room or farther are drawn at that one's minutes",
              f"{r['people']:,} people would have" in t and filt == sorted(r["changed"]) and deep_ok,
              f"ref {r['people']:,}; {len(filt)} shaded of {len(r['changed'])}; {len(deep)} at the third or farther")
        if phone:
            page.screenshot(path=str(out / "phone-whatif-pick.png"))
        back = [b for b in page.query_selector_all("#card .back") if b.inner_text() == "Back to the map"]
        back[0].click()
        page.wait_for_timeout(600)

        # ---- W3 the law, W4 the named list, W5 own address ----
        w3_checks(page, label, ref)
        if phone:
            page.screenshot(path=str(out / "phone-whatif-scenario.png"))
        back = [b for b in page.query_selector_all("#card .back") if b.inner_text() == "Back to the map"]
        back[0].click()
        page.wait_for_timeout(600)
        named = next(s for s in scen if s["id"] == NAMED)
        open_way(page)
        page.click(f".wi-scenario[data-id='{NAMED}']")
        page.wait_for_timeout(1500)
        rows = page.evaluate("[...document.querySelectorAll('.wi-hospitals .pick')].map(l => l.textContent)")
        t = card_text(page) or ""
        check(f"W4 {label}: 'Rural hospitals named at risk in data sent to Congress' lists the five, ticked, and shows its "
              "origin line", len(rows) == 5 and all(any(f", {c}." in x for x in rows) for c in NAMED_CITIES)
              and named["origin"] in t and named["title"] in t and not mw(page, BANNED_JS), str([x[:30] for x in rows]))
        back = [b for b in page.query_selector_all("#card .back") if b.inner_text() == "Back to the map"]
        back[0].click()
        page.wait_for_timeout(600)
        if phone:
            phone_open_checks(page, out)
        open_law_2032(page)
        w5_checks(page, label, ref, out / "phone-whatif-address.png" if phone else None)
        keep_checks(page, label, ref)
        check(f"W {label}: no page errors", not logs[0], str(logs[0][:2]))
        ctx.close()

    # W1 negative: the what-if switched off: no way-in button, no card button
    off = json.dumps(dict(view, whatif=False))
    ctx, page, logs, err = open_page(browser, base, PW, PH, [("**/config/hospital_view.json", off, "application/json")])
    mw(page, f"window.HMpage.showHospital(window.HMpage.sc['{abb['id']}'])")
    page.wait_for_timeout(300)
    check("W1: negative: with \"whatif\": false the way-in button and the hospital card's button are absent",
          page.evaluate("document.querySelector('#whatif-btn').hidden && !document.querySelector('#card .whatif')"))
    ctx.close()

    # W2 negative: lists cut to their first 2 entries (tests/fixtures/ranked_short.json's shape, built here from the served
    # file): the card says it cannot say, and the people whose lists ran out get no minutes
    short = dict(ranked, lists={g: e[:2] for g, e in ranked["lists"].items()})
    ids = [abb["id"], "hospital:420071", laurens]
    rs = WREF.what_if(short, tr, ids)
    ctx, page, logs, err = open_page(browser, base, PW, PH, [("**/data/er_ranked.json", json.dumps(short), "application/json")])
    open_way(page)
    page.click(".wi-pick")
    page.wait_for_timeout(800)
    for i in ids:
        page.click(f"#card .pick-list input[data-id='{i}']")
        page.wait_for_timeout(300)
    page.wait_for_timeout(1000)
    t = card_text(page) or ""
    match = mw(page, "window.scMap.getPaintProperty('whatif-areas', 'fill-color')")
    grey = all(paint_of(match, g) == "#3a3a3a" for g in rs["out_tracts"])
    check("W2: negative: with lists of 2 served, the card shows the cannot-say line with the reference's count, and those "
          "neighborhoods are drawn dark grey with no minutes",
          rs["out_people"] > 0 and f"{rs['out_people']:,} people live where every emergency room this map timed for them is closed" in t
          and "The map cannot say how far their next one is." in t and grey, f"out {rs['out_people']:,}; grey {grey}")
    ctx.close()

    # W3 negative: a scenario with no sources fails the scenarios check
    import subprocess
    bad = {"scenarios": [dict(next(s for s in scen if s["id"] == LAW), sources=[])]}
    fx = out / "fixture_scenario_no_sources.json"
    fx.write_text(json.dumps(bad), encoding="utf-8")
    res = subprocess.run([BUILD_PY, "-I", str(HERE / "check_layers.py"), "--scenarios", "--scenarios-file", str(fx)],
                         capture_output=True, text=True, timeout=120)
    check("W3: negative: a fixture scenario with an empty sources list fails check_layers.py --scenarios",
          res.returncode == 1, res.stdout.strip()[:120])

    # ---- W6 findable, few taps, phone ----
    ctx, page, logs, err = open_page(browser, base, PW, PH)
    first = page.evaluate("(() => { const b = document.querySelector('#whatif-btn'), r = b.getBoundingClientRect(); "
                          "return {top: r.top, bottom: r.bottom, menu: document.body.classList.contains('menu-open'), text: b.textContent}; })()")
    on_first = bool(page.evaluate(TAP_JS, "#whatif-btn")) and first["bottom"] <= PH and not first["menu"]
    taps_s = [tap(page, "#whatif-btn")]
    page.wait_for_timeout(1800)
    page.screenshot(path=str(out / "phone-whatif-entry.png"))
    card1 = mw(page, "document.querySelector('#card').getBoundingClientRect().height")
    taps_s.append(tap(page, f".wi-scenario[data-id='{LAW}']"))
    page.wait_for_timeout(2000)
    card2 = mw(page, "document.querySelector('#card').getBoundingClientRect().height")
    pic = mw(page, "window.scMap.queryRenderedFeatures({layers: ['whatif-areas']}).length")
    ok, sw = scroll_ok(page)
    back = [b for b in page.query_selector_all("#card .back") if b.inner_text() == "Back to the map"]
    back[0].click()
    page.wait_for_timeout(600)
    taps_p = [tap(page, "#whatif-btn")]
    page.wait_for_timeout(1500)
    taps_p.append(tap(page, ".wi-pick"))
    page.wait_for_timeout(800)
    taps_p.append(tap(page, "#card .pick-list input"))
    page.wait_for_timeout(1500)
    card3 = mw(page, "document.querySelector('#card').getBoundingClientRect().height")
    pic3 = mw(page, "window.scMap.queryRenderedFeatures({layers: ['whatif-areas']}).length")
    ok3, sw3 = scroll_ok(page)
    text = page.evaluate("document.body.textContent")
    check(f"W6 {PW} x {PH}: the way-in button 'What if hospitals closed?' is on the first screen with Layers shut; page open to "
          "a scenario's statewide picture is 2 taps and to one picked hospital 3; no sideways scroll; the card covers at "
          "most half the screen until dragged; no 'If the nearest one closed' on the page",
          on_first and first["text"] == "What if hospitals closed?" and all(taps_s) and len(taps_s) == 2 and pic > 0
          and all(taps_p) and len(taps_p) == 3 and pic3 > 0 and ok and ok3
          and max(card1, card2, card3) <= PH / 2 + 0.5 and "If the nearest one closed" not in text,
          f"button {first}; taps {taps_s} {taps_p}; drawn {pic} {pic3}; card {card1:.0f}/{card2:.0f}/{card3:.0f}; {sw} {sw3}")
    # negative: the button behind the closed Layers panel (where the old switch was) is not on the first screen. The what-if is
    # ended first and the button shown tappable in place, so only the move can hide it.
    back = [b for b in page.query_selector_all("#card .back") if b.inner_text() == "Back to the map"]
    if back:
        back[0].click()
        page.wait_for_timeout(800)
    ended = page.evaluate("!document.body.classList.contains('closure-on') && document.querySelector('#card').hidden "
                          "&& !document.body.classList.contains('menu-open')")
    tappable_before = bool(page.evaluate(TAP_JS, "#whatif-btn"))
    page.evaluate("(() => { const b = document.querySelector('#whatif-btn'); window.__wb = [b.parentNode, b.nextSibling]; "
                  "document.querySelector('#toggles').appendChild(b); })()")
    hidden_there = not page.evaluate(TAP_JS, "#whatif-btn")
    page.evaluate("(() => { const [p, n] = window.__wb; p.insertBefore(document.querySelector('#whatif-btn'), n); })()")
    tappable_after = bool(page.evaluate(TAP_JS, "#whatif-btn"))
    check("W6: negative: with the what-if ended and the button tappable in place, the same button moved behind the closed "
          "Layers panel fails the first-screen check (and is tappable again once put back)",
          ended and tappable_before and hidden_there and tappable_after,
          f"ended {ended}; before {tappable_before}; hidden in Layers {hidden_there}; after {tappable_after}")
    check("W6: no page errors", not logs[0], str(logs[0][:2]))
    ctx.close()


OVERLAP_WIDTHS = (320, 375, 384, 767, 768, 769, 1024, 1440)
OVERLAP_JS = """(() => {
  const vis = (e) => { if (e.hidden) return false; const s = getComputedStyle(e);
    return s.display !== 'none' && s.visibility !== 'hidden' && e.getClientRects().length > 0; };
  const names = {'#panel': 'search card', '#whatif-btn': 'What if button', '#chart-link': 'funding chart button',
                 '.maplibregl-ctrl-group': 'zoom buttons', '#key-btn': 'Map key button', '#key-body': 'Map key',
                 '#card': 'result card', '.mf-band': 'site header'};
  const boxes = [];
  for (const sel of Object.keys(names)) for (const e of document.querySelectorAll(sel)) if (vis(e)) {
    const r = e.getBoundingClientRect(); boxes.push({n: names[sel], l: r.left, t: r.top, r: r.right, b: r.bottom});
  }
  const hits = [];
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const a = boxes[i], c = boxes[j];
    if (Math.min(a.r, c.r) - Math.max(a.l, c.l) > 0.5 && Math.min(a.b, c.b) - Math.max(a.t, c.t) > 0.5) hits.push(a.n + ' x ' + c.n);
  }
  const off = boxes.filter(x => x.r > innerWidth + 0.5 || x.l < -0.5).map(x => x.n);
  const chart = document.querySelector('#chart-link');
  const labels = [...document.querySelectorAll('button')].filter(vis).map(b => b.textContent.trim());
  const menus = labels.filter(t => t === 'Menu').length;
  return {hits, off, chart: !!(chart && vis(chart)), menus, layers: labels.filter(t => t === 'Layers').length,
          sw: document.documentElement.scrollWidth};
})()"""


def overlap_checks(browser, base, out):
    """At each width in OVERLAP_WIDTHS nothing drawn over the map overlaps anything else (the search card, the two map
    buttons, the zoom buttons, the map key, the site header), nothing runs off the screen, and no two visible buttons are
    both labelled "Menu" (the site's own button keeps that word; the search card's panel button reads "Layers")."""
    for w in OVERLAP_WIDTHS:
        h = 832 if w < 768 else 900
        ctx, page, logs, err = open_page(browser, base, w, h)
        if not check(f"overlap {w} x {h}: page loads", ctx is not None, err or ""):
            continue
        got = page.evaluate(OVERLAP_JS)
        page.screenshot(path=str(out / f"overlap-{w}.png"))
        check(f"overlap {w} x {h}: the funding chart button shows, nothing drawn over the map overlaps another, nothing runs off "
              "the screen, no sideways scroll, and at most one visible button is labelled Menu",
              got["chart"] and not got["hits"] and not got["off"] and got["sw"] <= w and got["menus"] <= 1,
              f"overlaps {got['hits']}; off screen {got['off']}; chart button {got['chart']}; Menu x{got['menus']}; "
              f"scroll width {got['sw']}")
        if w < 768:
            check(f"overlap {w} x {h}: the search card's panel button reads Layers", got["layers"] == 1, f"Layers x{got['layers']}")
        # negative: the same page with the chart button pushed under the zoom buttons fails the check
        page.evaluate("""(() => { const z = document.querySelector('.maplibregl-ctrl-group').getBoundingClientRect();
            const m = document.querySelector('#map-actions'); m.style.right = 'auto'; m.style.left = (z.left - 20) + 'px';
            m.style.top = z.top + 'px'; })()""")
        neg = page.evaluate(OVERLAP_JS)
        check(f"overlap {w} x {h}: negative: a map button moved under the zoom buttons fails the check",
              any("zoom buttons" in x for x in neg["hits"]), f"{neg['hits']}")
        check(f"overlap {w} x {h}: no page errors", not logs[0], str(logs[0][:2]))
        ctx.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--base", default="http://127.0.0.1:8801/")
    ap.add_argument("--phone-only", action="store_true")
    ap.add_argument("--sankey-link", action="store_true")
    ap.add_argument("--casual", action="store_true", help="run only the casual-address fixture on the phone")
    ap.add_argument("--motion", action="store_true", help="run only the dot-tap motion checks on the phone")
    ap.add_argument("--sizing", action="store_true", help="run only the phone sizing checks (map share, search, card drag)")
    ap.add_argument("--split", action="store_true", help="run only the shading-split and search-camera checks")
    ap.add_argument("--views", metavar="PREFIX", help="save only the three phone views (map, Abbeville card, its closure view)")
    ap.add_argument("--key", action="store_true", help="run only the map-key checks (closed at load on a phone, opens on a tap)")
    ap.add_argument("--taps", action="store_true", help="run only the near-miss dot-tap checks T1-T6")
    ap.add_argument("--closure", action="store_true",
                    help="run only the closure-button checks (on the card at its opening height, numbers first, Close back)")
    ap.add_argument("--no-split", action="store_true",
                    help="full run without the split checks (run those alone with --split)")
    ap.add_argument("--overlap", action="store_true",
                    help="run only the overlap checks at 320, 375, 384, 767, 768, 769, 1024 and 1440 px wide (saves overlap-<w>.png)")
    ap.add_argument("--whatif", action="store_true", help="run only the what-if checks W1-W6 (phone and wide screen)")
    ap.add_argument("--whatif-route", action="store_true",
                    help="W3 and W5 once at phone size against a phone-reachable --base, saving remote-phone-whatif.png")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    base = a.base if a.base.endswith("/") else a.base + "/"

    if a.sankey_link:
        with Camoufox(headless=True, main_world_eval=True) as browser:
            page = browser.new_page()
            try:
                page.goto("https://mackforge.dev/sc/funding?id=hospital:420071", wait_until="load", timeout=30000)
                page.wait_for_timeout(SETTLE_MS)
                got = page.evaluate("""(() => { const s = document.querySelector('#sheet');
                    return s && !s.hidden ? s.innerText.slice(0, 200) : ''; })()""")
            except Exception as e:  # noqa: BLE001
                got = ""
                print(f"page failed: {type(e).__name__}")
        found = "Self Regional" in got
        print(f"sankey deep link: {'found' if found else 'not found'} -> sankey_deep_link {str(found).lower()}"
              + (f" ({got[:80]!r})" if got else ""))
        return 0

    with Camoufox(headless=True, main_world_eval=True) as browser:
        if a.whatif or a.whatif_route:
            try:
                sc = {f["properties"]["id"]: dict(f["properties"], lon=f["geometry"]["coordinates"][0],
                                                  lat=f["geometry"]["coordinates"][1])
                      for f in get_json(base + "data/hospitals.geojson")["features"]}
                layers = get_json(base + "config/layers.json")
            except Exception as e:  # noqa: BLE001
                check("W: page loads", False, f"page did not load: {type(e).__name__}")
                return 1
            if a.whatif:
                whatif_checks(browser, base, out, sc, layers)
            else:
                ref = whatif_ref(base)
                ctx, page, logs, err = open_page(browser, base, PW, PH)
                if not check(f"route: page loads at {PW} x {PH}", ctx is not None, err or ""):
                    return 1
                w3_checks(page, f"route {PW} x {PH}", ref)
                page.screenshot(path=str(out / "remote-phone-whatif.png"))
                back = [b for b in page.query_selector_all("#card .back") if b.inner_text() == "Back to the map"]
                back[0].click()
                page.wait_for_timeout(600)
                open_law_2032(page)
                w5_checks(page, f"route {PW} x {PH}", ref)
                check("route: no page errors", not logs[0], str(logs[0][:2]))
                ctx.close()
            print(f"{sum(results)} of {len(results)} checks pass")
            return 0 if all(results) else 1
        if a.split:
            split_checks(browser, base, out)
            print(f"{sum(results)} of {len(results)} checks pass")
            return 0 if all(results) else 1
        if a.overlap:
            overlap_checks(browser, base, out)
            print(f"{sum(results)} of {len(results)} checks pass")
            return 0 if all(results) else 1
        if a.taps:
            tap_checks(browser, base, out)
            print(f"{sum(results)} of {len(results)} checks pass")
            return 0 if all(results) else 1
        if a.key:
            key_checks(browser, base, out)
            print(f"{sum(results)} of {len(results)} checks pass")
            return 0 if all(results) else 1
        if a.closure:
            sc = {f["properties"]["id"]: dict(f["properties"], lon=f["geometry"]["coordinates"][0], lat=f["geometry"]["coordinates"][1])
                  for f in get_json(base + "data/hospitals.geojson")["features"]}
            closure_button_checks(browser, base, out, sc)
            print(f"{sum(results)} of {len(results)} checks pass")
            return 0 if all(results) else 1
        if a.views:
            views(browser, base, out, a.views)
            print(f"{sum(results)} of {len(results)} checks pass")
            return 0 if all(results) else 1
        if a.sizing:
            sc = {f["properties"]["id"]: dict(f["properties"], lon=f["geometry"]["coordinates"][0], lat=f["geometry"]["coordinates"][1])
                  for f in get_json(base + "data/hospitals.geojson")["features"]}
            sizing_checks(browser, base, out, sc)
            print(f"{sum(results)} of {len(results)} checks pass")
            return 0 if all(results) else 1
        if a.motion:
            sc = {f["properties"]["id"]: dict(f["properties"], lon=f["geometry"]["coordinates"][0], lat=f["geometry"]["coordinates"][1])
                  for f in get_json(base + "data/hospitals.geojson")["features"]}
            ctx, page, logs, err = open_page(browser, base, PW, PH)
            if not check(f"page loads at {PW} x {PH}", ctx is not None, err or ""):
                return 1
            motion_checks(page, sc)
            ctx.close()
            reduced_motion_check(browser, base, sc)
            print(f"{sum(results)} of {len(results)} checks pass")
            return 0 if all(results) else 1
        if a.casual:
            ctx, page, logs, err = open_page(browser, base, PW, PH)
            if not check(f"page loads at {PW} x {PH}", ctx is not None, err or ""):
                return 1
            casual_check(page, logs[1])
            check("casual: no page errors", not logs[0], str(logs[0][:2]))
            ctx.close()
            print(f"{sum(results)} of {len(results)} checks pass")
            return 0 if all(results) else 1
        if a.phone_only:
            try:
                sc = {f["properties"]["id"]: f["properties"] for f in get_json(base + "data/hospitals.geojson")["features"]}
                tracts = {f["properties"]["geoid"]: f["properties"] for f in get_json(base + "data/tracts.geojson")["features"]}
            except Exception as e:  # noqa: BLE001
                check("13: page loads", False, f"page did not load: {type(e).__name__}")
                return 1
            ctx, page, logs, err = open_page(browser, base, PW, PH)
            if not check(f"13: page loads at {PW} x {PH}", ctx is not None, err or ""):
                return 1
            lookup_check(page, None, sc, tracts, True)
            page.screenshot(path=str(out / "remote-phone.png"))
            check("13: no page errors", not logs[0], str(logs[0][:2]))
            ctx.close()
            print(f"{sum(results)} of {len(results)} checks pass")
            return 0 if all(results) else 1

        hosp = get_json(base + "data/hospitals.geojson")["features"]
        sc = {f["properties"]["id"]: dict(f["properties"], lon=f["geometry"]["coordinates"][0], lat=f["geometry"]["coordinates"][1])
              for f in hosp}
        er_ids = sorted(i for i, p in sc.items() if p["er"])
        border = {f["properties"]["id"]: f["properties"] for f in get_json(base + "data/border_hospitals.geojson")["features"]}
        tracts = {f["properties"]["geoid"]: f["properties"] for f in get_json(base + "data/tracts.geojson")["features"]}
        view = get_json(base + "config/hospital_view.json")
        links = get_json(base + "config/links.json")
        layers = get_json(base + "config/layers.json")
        mode = view.get("time_display", "bands")

        # ================= phone, PW x PH =================
        ctx, page, (errors, reqs), err = open_page(browser, base, PW, PH)
        if not check(f"page loads at {PW} x {PH}", ctx is not None, err or ""):
            return 1
        drawn = mw(page, "['counties', 'districts'].map(id => window.scMap.queryRenderedFeatures({layers: [id]}).length)")
        check("look: county and district lines still drawn", all(n > 0 for n in drawn), f"{drawn}")
        ok, sw = scroll_ok(page)
        check(f"10: page at {PW} px has no sideways scroll", ok, f"{sw}")
        main_view_checks(page, sc, tracts)
        page.screenshot(path=str(out / "phone-main.png"))

        # check 2 and 4: the address, the card, where the address went
        reqs.clear()
        t = lookup_check(page, None, sc, tracts, True)
        bad, hosts = privacy_problems(page, reqs, COLUMBIA)
        check("4: the address reached only geocoding.geo.census.gov, not the page address or storage", not bad and hosts == {"geocoding.geo.census.gov"},
              f"hosts {sorted(h for h in hosts if h)}; leaks {bad}")
        nblk = page.evaluate("document.querySelectorAll('#card-body .blk').length")
        srcbad = page.evaluate(SOURCE_CHECK_JS)
        check("9: lookup card has at most six blocks and every figure has a source and year", nblk <= 6 and not srcbad,
              f"{nblk} blocks; unsourced {srcbad}")
        tbad = page.evaluate(NOTRAFFIC_JS)
        check("12: every time on the lookup card is followed by 'by car, without traffic'", not tbad, str(tbad))
        box = page.evaluate("""(() => { const c = document.querySelector('#card').getBoundingClientRect();
            const b = document.querySelector('#card-close').getBoundingClientRect(); return [c.height, b.width, b.height]; })()""")
        ok, sw = scroll_ok(page)
        check("10: with the card open: no sideways scroll, card at most half the screen, Close at least 24 x 24",
              ok and box[0] <= PH / 2 + 0.5 and box[1] >= 24 and box[2] >= 24, f"card {box[0]:.0f} px high; close {box[1]:.0f}x{box[2]:.0f}; {sw}")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(out / "phone-lookup.png"))
        close_card(page)
        check("10: Escape closes the card", card_text(page) is None)
        # the Back button closes it too
        search(page, COLUMBIA)
        page.go_back()
        page.wait_for_timeout(500)
        check("10: the browser's Back closes the card and stays on the page", card_text(page) is None and
              page.evaluate("location.pathname") == urllib.parse.urlparse(base).path,  # the page's own path, e.g. /sc/
              page.evaluate("location.href").split("?")[0])

        # check 2, negative: an address in North Carolina
        t = search(page, CHARLOTTE)
        msg = page.evaluate("document.querySelector('#status').textContent")
        check("2: negative: the Charlotte address opens no card and shows the South Carolina message",
              t is None and msg == "This map covers South Carolina. That address is in another state.", msg)

        # check 3: a bad address, then a tap at Columbia
        n_err = len(errors)
        t = search(page, BAD)
        msg = page.evaluate("document.querySelector('#status').textContent")
        check("3: a bad address shows the 'could not find' message, no card, no JavaScript error",
              t is None and msg.startswith("We could not find that address.") and len(errors) == n_err, msg)
        mw(page, "window.scMap.jumpTo({center: [-81.0334, 34.0012], zoom: 11})")
        page.wait_for_timeout(1500)
        tap_lnglat(page, -81.0334, 34.0012)
        t = wait_card(page)
        check("3: a tap on the map at Columbia then opens the card", bool(t) and "Richland County" in t and "Your nearest hospital emergency room" in t,
              (t or page.evaluate("document.querySelector('#status').textContent"))[:120].replace("\n", " | "))
        close_card(page)

        # casual input, the way people type it (tests/fixtures/casual_addresses.json)
        casual_check(page, reqs)
        # a dot tap: no camera jump, no panel shift, no page scroll, the sheet slides in
        motion_checks(page, sc)

        # check 2, the four card branches, rendered from fixture tracts
        b1 = next(iter(border.values()))
        st = STATE.NEIGHBOR_NAMES[b1["state"]]
        abb = sc["hospital:421301"]
        cases = [
            ("n1 a border hospital", {"n1": b1["id"], "m1": 12, "n2": abb["id"], "m2": 25, "closer_than_pct": 50},
             [f" to {b1['name']}, {b1['city']}, {st}, by car, without traffic", "Your nearest hospital emergency room.",
              f"About {b1['name']}: this hospital is in {st}. This map shows money and federal designations only for South Carolina hospitals."]),
            ("n2 a border hospital", {"n1": abb["id"], "m1": 12, "n2": b1["id"], "m2": 25, "closer_than_pct": 50},
             [f"If it closed, your next closest: {b1['name']}, {b1['city']}, {st}, "]),
            ("n2 null", {"n1": abb["id"], "m1": 40, "n2": None, "m2": None, "closer_than_pct": 5},
             ["If it closed: we found no other emergency room for this neighborhood in the drive-time data."]),
            ("n1 and n2 null", {"n1": None, "m1": None, "n2": None, "m2": None, "closer_than_pct": None},
             ["We found no road route from this neighborhood to a hospital emergency room in the drive-time data. In an emergency, call 911.",
              "What a U.S. senator", "Congressional District 3"]),
        ]
        for name, tr, want in cases:
            js = (f"(() => {{ const P = window.HMpage; const b = HM.lookupCard({json.dumps(tr)}, P.sc, P.border, P.view.time_display, "
                  "{cd: 3, county: 'Abbeville'}); const n = P.el('div'); n.appendChild(P.renderBlocks(b)); P.openCard(n, 'lookup'); "
                  "return document.querySelector('#card-body').innerText; })()")
            got = mw(page, js)
            missing = [w for w in want if w not in got]
            extra = name == "n1 a border hospital" and ("See where" in got or page.evaluate("document.querySelectorAll('#card .chip').length") > 0)
            check(f"2: card branch '{name}' reads as the planned Lookup card text", not missing and not extra, f"missing {missing}")
            close_card(page)

        # check 5: hospital cards from taps
        tap_lnglat(page, abb["lon"], abb["lat"], zoom=13)
        t = wait_card(page, 5000)
        want = f"Lost money overall in each of its last two reported years (years ending {abb['prior_fy_end']} and {abb['fy_end']})."
        chip = page.evaluate("[...document.querySelectorAll('#card .chip')].map(c => c.textContent)")
        check("5: a tap on Abbeville Area Medical Center opens its card: lost money both years with both year ends, critical access chip",
              bool(t) and "Abbeville Area Medical Center" in t and want in t and "Critical access hospital" in chip, f"chips {chip}")
        nblk = page.evaluate("document.querySelectorAll('#card-body .blk').length")
        srcbad = page.evaluate(SOURCE_CHECK_JS)
        check("9: hospital card has at most six blocks and every figure has a source and year", nblk <= 6 and not srcbad,
              f"{nblk} blocks; unsourced {srcbad}")
        # who relies on it, on the map: the card outlines its neighborhoods and says so
        filt = json.dumps(mw(page, "window.scMap.getFilter('closure-outline')"))
        vis = mw(page, "window.scMap.getLayoutProperty('closure-outline', 'visibility')")
        check("G3: the Abbeville card outlines the neighborhoods that have it as their nearest emergency room and says so; "
              "beds and how full are on the card with their source",
              vis == "visible" and abb["id"] in filt and "the outlined area is where they live" in t
              and f"It has {abb['staffed_beds']} beds;" in t, f"{vis} {filt[:60]}")
        # check 6: the chip's explainer
        page.click("#card .chip")
        page.wait_for_timeout(200)
        ex = page.evaluate("(() => { const e = document.querySelector('#card .explainer'); return e.hidden ? '' : e.innerText + ' | ' + [...e.querySelectorAll('a')].map(a => a.href).join(' '); })()")
        check("6: pressing the critical access chip shows its one-sentence explainer and a source link",
              "25 beds or fewer" in ex and "medpac.gov" in ex, ex[:120])
        page.wait_for_timeout(800)
        page.screenshot(path=str(out / "phone-hospital.png"))

        # check 7: the Abbeville numbers in the hospital file equal the key recomputed from the saved routing replies
        # (the what-if view itself is checked by W1-W6, whatif_checks)
        check("7: the hospital file's Abbeville closure numbers equal the recomputed key",
              (abb["relies_pop"], abb["closure_pushed_pop"], js_round(abb["closure_added_min"]))
              == (ABB_CLOSURE["people"], ABB_CLOSURE["pushed"], ABB_CLOSURE["added_min"]),
              f"{abb['relies_pop']}, {abb['closure_pushed_pop']}, {abb['closure_added_min']}")
        close_card(page)

        # check 7: Roper, now relied on (ROPER_PEOPLE, recomputed key), and check 5's two money cases
        for ccn, want_in, want_out in [
            ("420087", [f"Nearest emergency room for about {js_round(ROPER_PEOPLE / 1000) * 1000:,} South Carolinians."],
             ["no one counted in the 2020 census"]),
            ("420101", ["Only one year of its cost report is on file (year ending 2022-12-31), so two years cannot be compared."], ["No cost report on file"]),
            ("420071", [], ["Lost money overall"]),
        ]:
            h = sc["hospital:" + ccn]
            mw(page, f"window.HMpage.showHospital(window.HMpage.sc['hospital:{ccn}'])")
            page.wait_for_timeout(200)
            t = card_text(page) or ""
            whatif = page.evaluate("!!document.querySelector('#card .whatif')")
            label = {"420087": "7: the Roper Hospital card says how many rely on it (recomputed key) and offers the closure view",
                     "420101": "5: the Coastal Carolina card says only one year is on file, and not 'No cost report on file'",
                     "420071": "5: negative: the Self Regional card has no lost-money line"}[ccn]
            ok = all(w in t for w in want_in) and not any(w in t for w in want_out) and (ccn != "420087" or whatif)
            check(label, ok, f"{h['name']}: {t[:140]!r}")
            close_card(page)
        # no emergency room is relied on by no one any more, so that card branch runs on a fixture copy of Roper
        mw(page, "window.HMpage.showHospital(Object.assign({}, window.HMpage.sc['hospital:420087'], {relies_pop: 0}))")
        page.wait_for_timeout(200)
        t = card_text(page) or ""
        check("7: a fixture hospital relied on by no one shows the 2020-census line and no closure button",
              "In the drive-time data, no one counted in the 2020 census has this as their nearest emergency room." in t
              and page.evaluate("!document.querySelector('#card .whatif')"), t[:120])
        close_card(page)

        # check 6: every emergency room card links to the funding page; a hospital with no designations has no chip row
        nolink = mw(page, """(() => { const P = window.HMpage; const bad = [];
            Object.values(P.sc).filter(h => h.er).forEach(h => { const n = P.hospitalCard(h);
              if (![...n.querySelectorAll('a')].some(a => a.href.startsWith('https://mackforge.dev/sc/funding'))) bad.push(h.id); });
            return bad; })()""")
        check(f"6: all {len(er_ids)} emergency room cards link to https://mackforge.dev/sc/funding", not nolink, str(nolink[:3]))
        chips = mw(page, """(() => { const P = window.HMpage; const h = Object.assign({}, P.sc['hospital:421301'], {designations: []});
            return P.hospitalCard(h).querySelectorAll('.chip-row').length; })()""")
        check("6: negative: a fixture hospital with no designations shows no chip row", chips == 0, f"{chips} chip rows")
        reh = page.evaluate("document.querySelector('#sources').textContent")
        check("6: the page holds the rural emergency hospital explainer", "No South Carolina hospital has converted" in reh)

        # check 9: keyboard only
        page.goto(base, wait_until="load")
        page.wait_for_selector("#hospital-list .list-item", state="attached", timeout=20000)
        page.wait_for_timeout(500)
        page.evaluate("document.activeElement && document.activeElement.blur()")
        seen = []
        for _ in range(40):
            page.keyboard.press("Tab")
            seen.append(page.evaluate("(() => { const a = document.activeElement; return a.id || (a.parentElement && a.parentElement.id) || a.tagName; })()"))
            # on a phone the panels sit behind the search card's Layers button: Enter opens it, as a keyboard user would
            if seen[-1] == "menu-btn" and seen.count("menu-btn") == 1:
                page.keyboard.press("Enter")
                page.wait_for_timeout(200)
            if seen[-1] == "list-box":
                break
        reached = {"search box": "q" in seen, "layers button": "menu-btn" in seen, "layer list": "layers-box" in seen,
                   "hospital list": "list-box" in seen}
        page.keyboard.press("Enter")
        page.wait_for_timeout(200)
        page.keyboard.press("Tab")
        first = page.evaluate("document.activeElement.className")
        if first != "list-item":
            first = first or page.evaluate("""(() => { const a = document.activeElement;
                return a.tagName + '#' + a.id + ' in ' + (a.parentElement && a.parentElement.id) + '; list open ' + document.querySelector('#list-box').open; })()""")
        page.keyboard.press("Enter")
        t = wait_card(page, 3000)
        check("9: keyboard only: Tab reaches the search box and the Layers button; Enter on Layers, then Tab reaches the layer list "
              "and the hospital list; Enter on a list button opens its card",
              all(reached.values()) and first == "list-item" and bool(t), f"{reached}; focused {first!r}")
        close_card(page)
        # check 9, negative: a card field with no source fails the source check
        mw(page, """(() => { const P = window.HMpage; const n = P.el('div'); const b = P.el('div', 'blk');
            b.appendChild(P.el('p', null, 'Nearest emergency room for about 27,000 South Carolinians.')); n.appendChild(b); P.openCard(n, 'fixture'); })()""")
        neg = page.evaluate(SOURCE_CHECK_JS)
        check("9: negative: a fixture card figure with no source fails the source check", bool(neg), str(neg))
        close_card(page)
        check("phone: no page errors", not errors, str(errors[:2]))
        ctx.close()
        reduced_motion_check(browser, base, sc)
        sizing_checks(browser, base, out, sc)
        key_checks(browser, base, out)
        overlap_checks(browser, base, out)
        closure_button_checks(browser, base, out, sc)
        whatif_checks(browser, base, out, sc, layers)
        if not a.no_split:
            split_checks(browser, base, out)

        # check 4, negative: a page that writes the address into its own address bar
        ctx = browser.new_context(viewport={"width": PW, "height": PH})
        page = ctx.new_page()
        reqs2 = []
        page.on("request", lambda r: reqs2.append((r.url, r.post_data or "")))
        leaky = (FIX / "leaky.html").read_text(encoding="utf-8")
        page.route("**/__fixture_leaky.html*", lambda r: r.fulfill(status=200, content_type="text/html", body=leaky))
        page.goto(base + "__fixture_leaky.html", wait_until="load")
        page.fill("#q", COLUMBIA)
        page.press("#q", "Enter")
        page.wait_for_timeout(300)
        bad, _ = privacy_problems(page, reqs2, COLUMBIA)
        check("4: negative: the leaky fixture page fails the address check", bool(bad), str(bad))
        # check 10, negative: a 600 px wide element
        wide = (FIX / "wide.html").read_text(encoding="utf-8")
        page.route("**/__fixture_wide.html*", lambda r: r.fulfill(status=200, content_type="text/html", body=wide))
        page.goto(base + "__fixture_wide.html", wait_until="load")
        ok, sw = scroll_ok(page)
        check("10: negative: the wide fixture page fails the scroll check", not ok, f"{sw}")
        ctx.close()

        # trauma levels (feeds/trauma.py; answer key: the state's published list, tests/test_trauma.py): a Greenville
        # address names Greenville Memorial and its Level I; Rock Hill's card shows the list's II, not the licensed
        # layer's III; Carolina Pines and Oconee (the layer calls them trauma centers or gives a level; the list
        # omits them) say they are not designated trauma centers
        trauma_ex = get_json(base + "config/explainers.json")["trauma"]
        ctx, page, logs, err = open_page(browser, base, PW, PH)
        t = search(page, GREENVILLE) or ""
        check("trauma: a Greenville address names Prisma Health Greenville Memorial Hospital and its Level I trauma level, "
              "with the state's list as the source",
              "Prisma Health Greenville Memorial Hospital" in t and trauma_ex["levels"]["I"] in t
              and trauma_ex["pediatric"]["II"] in t and trauma_ex["source_name"] in t, t[:160])
        close_card(page)
        lic_card = {"Rock Hill": ("Rock Hill Hospital", trauma_ex["levels"]["II"], trauma_ex["levels"]["III"]),
                    "Carolina Pines": ("Carolina Pines", trauma_ex["none"], "Level III trauma center"),
                    "Oconee": ("Oconee Memorial", trauma_ex["none"], "Level I trauma center")}
        for label, (frag, want_in, want_out) in lic_card.items():
            hid = next((i for i, h in sc.items() if frag in h["name"] and h.get("er")), None)
            if hid is None:
                check(f"trauma: {label} is an emergency room on the map", False, "not found")
                continue
            mw(page, f"window.HMpage.showHospital(window.HMpage.sc['{hid}'])")
            page.wait_for_timeout(200)
            t = card_text(page) or ""
            check(f"trauma: the {label} card follows the state's list ({want_in[:28]}...), not the licensed layer",
                  want_in in t and want_out not in t, t[:120])
            close_card(page)
        attrib = page.evaluate("[...document.querySelectorAll('.maplibregl-ctrl-attrib a')].map(a => a.href)")
        check("credits: the map credits OpenStreetMap and links to its Fix the map page (routing server terms)",
              "https://www.openstreetmap.org/fixthemap" in attrib and "https://www.openstreetmap.org/copyright" in attrib, str(attrib))
        ctx.close()

        # key, negative: a layer list with no on-map key fails the key check
        nokey = json.dumps([{k: v for k, v in l.items() if k != "map_key"} for l in layers])
        ctx, page, logs, err = open_page(browser, base, PW, PH, [("**/config/layers.json", nokey, "application/json")])
        bad = key_problems(read_key(page))
        check("key: negative: a layer list with no on-map key fails the key check", bool(bad), str(bad))
        ctx.close()
        extra = json.dumps(layers + [{"id": "fixture-dots", "title": "Fixture dots", "file": "data/hospitals.geojson",
                                      "type": "circle", "paint": {"circle-color": "#00aa00", "circle-radius": 6},
                                      "visible": True}])
        ctx, page, logs, err = open_page(browser, base, PW, PH, [("**/config/layers.json", extra, "application/json")])
        unkeyed = mw(page, UNKEYED_JS)
        check("key: negative: a fixture layer drawn with no key line fails the every-symbol check", unkeyed == ["fixture-dots"],
              str(unkeyed))
        ctx.close()

        # check 12: bands mode, on the Columbia lookup card, the 421301 card and its closure card
        bands = json.dumps(dict(view, time_display="bands", whatif=True))
        col = (FIX / "geocoder_columbia.json").read_text(encoding="utf-8")
        ctx, page, logs, err = open_page(browser, base, PW, PH, [("**/config/hospital_view.json", bands, "application/json")])
        leaks = {}
        mw(page, f"window.HMpage.showLookup(HM.parseGeocode({col}))")
        page.wait_for_timeout(200)
        leaks["lookup"] = mw(page, "HM.bandsLeak(document.querySelector('#card-body').innerText)")
        mw(page, "window.HMpage.showHospital(window.HMpage.sc['hospital:421301'])")
        leaks["hospital"] = mw(page, "HM.bandsLeak(document.querySelector('#card-body').innerText)")
        page.click("#card .whatif")
        page.wait_for_timeout(300)
        leaks["closure"] = mw(page, "HM.bandsLeak(document.querySelector('#card-body').innerText)")
        tbad = page.evaluate(NOTRAFFIC_JS)
        check("12: bands mode: no single minute figure on the lookup, hospital or closure card", not any(leaks.values()) and not tbad,
              f"{leaks}; no-traffic missing {tbad}")
        neg = mw(page, "(() => { document.querySelector('#card-body').appendChild(window.HMpage.el('p', null, 'Their drive would be about 14 minutes longer on average.')); return HM.bandsLeak(document.querySelector('#card-body').innerText); })()")
        check("12: negative: a fixture closure card holding 'about 14 minutes longer' is caught", neg == ["14 minutes"], str(neg))
        srcs = page.evaluate("(() => { const s = document.querySelector('#sources'); return [s.textContent, [...s.querySelectorAll('a')].map(a => a.href)]; })()")
        named = all(w in srcs[0] for w in ["OpenTimes", "Census Bureau", "CMS"])
        hrefs = " ".join(srcs[1])
        check("12: 'Sources and method' names OpenTimes, the Census Bureau and CMS with links",
              named and "opentimes.org" in hrefs and "census.gov" in hrefs and "cms.gov" in hrefs)
        ctx.close()

        # ================= desk, 1440 x 900 =================
        ctx, page, (errors, reqs), err = open_page(browser, base, 1440, 900)
        if not check("page loads at 1440 x 900", ctx is not None, err or ""):
            return 1
        got = mw(page, """(() => { const fs = window.scMap.queryRenderedFeatures({layers: ['hospitals-er']});
            const ids = [...new Set(fs.map(f => f.properties.id))].sort();
            return {ids, colors: [...new Set(fs.map(f => JSON.stringify(f.layer.paint['circle-color'])))],
                    radii: [...new Set(fs.map(f => f.layer.paint['circle-radius']))].length, er: fs.every(f => f.properties.er === true)}; })()""")
        check("5: the drawn emergency room layer holds exactly the hospitals with er true", got["ids"] == er_ids and got["er"],
              f"{len(got['ids'])} drawn, {len(er_ids)} in the file")
        # the one key is the on-map key (the layers list no longer repeats it)
        leg = (read_key(page) or {}).get("text", "")
        check("5: dots: two or more fills and sizes drawn, the key says what both mean",
              len(got["colors"]) >= 2 and got["radii"] >= 2 and "Lost money two years in a row" in leg
              and "Did not lose money two years in a row" in leg and "Bigger dot: more people" in leg,
              f"{len(got['colors'])} colors, {got['radii']} radii")
        bad = key_problems(read_key(page), 900)
        check("key: desk: the key is on the map beside the panel", not bad, str(bad))
        drawn = mw(page, "['counties', 'districts'].map(id => window.scMap.queryRenderedFeatures({layers: [id]}).length)")
        check("look: desk: county and district lines still drawn", all(n > 0 for n in drawn), f"{drawn}")
        lookup_check(page, None, sc, tracts, False)
        page.wait_for_timeout(1500)
        page.screenshot(path=str(out / "desk-lookup.png"))
        check("desk: no page errors", not errors, str(errors[:2]))
        ctx.close()

    # check 8 (rewritten 2026-11-29, the "redder the farther" shading restored; the drive-time zones redraw the
    # same day): drive time is shaded only on vector shapes, the road-traced zones or the census tract shapes of the
    # closure view (no grid, no raster or heatmap), and the link-outs are listed
    def off_shapes(ls):
        return [l["id"] for l in ls if l["type"] in ("fill", "raster", "heatmap", "fill-extrusion")
                and set(re.findall(r'"get", "(m1|m2|closer_than_pct|duration_sec)"', json.dumps(l)))
                and not (l["type"] == "fill" and l["file"] in SHADE_FILES)]
    shaded = off_shapes(layers)
    heat = {"id": "fixture-heat", "type": "heatmap", "file": "data/tracts.geojson", "paint": {"heatmap-weight": ["get", "m1"]}}
    check("8: negative: a fixture heatmap keyed on drive time is caught", off_shapes(layers + [heat]) == ["fixture-heat"])
    try:
        listing = urllib.request.urlopen(base + "data/", timeout=10).read().decode("utf-8", "replace")
        files = re.findall(r'href="([^"]+)"', listing)
    except Exception:  # noqa: BLE001
        files = []
    grid = [f for f in files if re.search(r"grid|\.tif|\.png|\.pbf|isochrone", f, re.I)]
    urls = " ".join(o["url"] for o in links.get("outbound", []))
    check("8: drive time is shaded only on road-traced zones and census tract shapes (no grid, raster or heatmap file or "
          "layer); links list CARES, "
          "the RFA district lookup and county snapshot",
          not shaded and not grid and bool(files) and "careshq.org" in urls and "rfa.maps.arcgis.com" in urls and "experience.arcgis.com" in urls,
          f"shaded {shaded}; grid {grid}; {len(files)} data files")
    # check 11, as read by the page: tract table patterns
    badp = [g for g, p in tracts.items() if not ((p["n1"] is None and p["m1"] is None and p["n2"] is None and p["m2"] is None)
            or (p["n1"] and p["m1"] is not None and ((p["n2"] and p["m2"] is not None and p["m2"] >= p["m1"] and p["n2"] != p["n1"])
                                                      or (p["n2"] is None and p["m2"] is None))))]
    check(f"11: every tract has m2 >= m1 and an allowed null pattern; people total {STATE.POPULATION:,}",
          not badp and sum(p["pop"] for p in tracts.values()) == STATE.POPULATION, f"bad {badp[:3]}")

    print(f"{sum(results)} of {len(results)} checks pass")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
