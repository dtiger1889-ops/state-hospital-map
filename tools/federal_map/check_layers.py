"""Check the map's layer list before the page is served.

    PY tools/federal_map/check_layers.py [--layers <layers.json>] [--page <page dir>]
    PY tools/federal_map/check_layers.py --links [--links-file <links.json>]

Layer check: every entry has id, title, file, type, paint, visible; its file exists; every property named in
`popup` and in a ["get", ...] inside `filter`, `paint`, `layout` or a `variants` paint exists in the file's first
feature; `card` is a name that a
page script registers in window.HM_CARDS. Prints `layers OK: <n> entries` or one line per problem and exits 1.
--links: every address in links.json answers HTTP 200 (after redirects); one that does not is named and exits 1.
This is the only mode that uses the network.

    PY tools/federal_map/check_layers.py --scenarios [--scenarios-file <scenarios.json>]

--scenarios: every scenario has a title, a `what`, an `origin` line and at least one
source with a label and an https address, and every dollar figure on a hospital row names its report year (fy_end).
Prints `scenarios OK: <n>` or one line per problem and exits 1. No network.

    PY tools/federal_map/check_layers.py --reuse [--reuse-file <reuse.json>] [--layers <layers.json>] [--root <dir>]

--reuse (the reuse gate: no layer is built from scratch when a maintained public source already publishes it): every layers.json entry, the stage 1 hospital
layers included (no exemption), has a row in FM/config/reuse.json naming the maintained public sources it reads (each with its address, the saved
raw copy under raw/ and what the source already publishes) and the public map it improves on.
Fails, naming the layer, when: the row is missing; a source has no address or no raw copy on disk (a non-empty
file, not a folder); the raw copy's folder has no SOURCES.md or that SOURCES.md does not name the address or the file; the public map has no name, address or
sentence on what this layer adds; a source's `publishes` or the row's `computes` list is left out (or `publishes`
is empty); the row `computes` something a named source already `publishes`; or, once the layer
has a layers.json entry, the row names no `feed` under tools/federal_map/feeds/ whose text reads each named source.
Prints `reuse OK: <n> rows` or one line per problem (the stage 1 layers still missing a row on one line, named)
and exits 1. No network.
"""
import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
from sc_data import paths  # noqa: E402

PAGE = HERE / "page"
REQUIRED = ("id", "title", "file", "type", "paint", "visible")
UA = "sc-atlas-build/1.0"


def gets(expr):
    """Every property name read by a ["get", name] anywhere inside a MapLibre expression."""
    out = []
    if isinstance(expr, list):
        if len(expr) >= 2 and expr[0] == "get" and isinstance(expr[1], str):
            out.append(expr[1])
        for x in expr:
            out.extend(gets(x))
    elif isinstance(expr, dict):
        for v in expr.values():
            out.extend(gets(v))
    return out


def registered_cards(page):
    names = set()
    for js in page.glob("*.js"):
        for m in re.finditer(r"HM_CARDS\s*=\s*\[([^\]]*)\]", js.read_text(encoding="utf-8")):
            names.update(re.findall(r"['\"]([\w-]+)['\"]", m.group(1)))
    return names


def first_props(path, cache={}):
    if path not in cache:
        feats = json.loads(path.read_text(encoding="utf-8")).get("features") or [{}]
        cache[path] = feats[0].get("properties") or {}
    return cache[path]


def check_layers(layers_path, page):
    layers = json.loads(Path(layers_path).read_text(encoding="utf-8"))
    cards = registered_cards(page)
    problems = []
    for i, l in enumerate(layers):
        name = l.get("id", f"entry {i + 1}")
        missing = [k for k in REQUIRED if k not in l]
        if missing:
            problems.append(f"{name}: missing key(s) {', '.join(missing)}")
            continue
        f = page / l["file"]
        if not f.is_file():
            problems.append(f"{name}: file {l['file']} not found")
            continue
        props = first_props(f)
        # an empty FeatureCollection the page fills at run time (data/whatif_empty.geojson, written by feeds/scenarios.py): no property to check yet
        empty = f.stat().st_size < 200 and not json.loads(f.read_text(encoding="utf-8")).get("features")
        wanted = [] if empty else (list((l.get("popup") or {}).keys()) + gets(l.get("filter")) + gets(l["paint"]) + gets(l.get("layout"))
                  + [p for v in l.get("variants") or [] for p in gets(v.get("paint"))])
        for p in dict.fromkeys(wanted):
            if p not in props:
                problems.append(f"{name}: property {p} not in {l['file']}")
        if "card" in l and l["card"] not in cards:
            problems.append(f"{name}: card {l['card']} is not registered by a page script ({sorted(cards)})")
        problems += [f"{name}: {m}" for m in unexplained_colors(l, f)]
    return layers, problems


def _passes(filt, props):
    """The filters the layer list uses: none, or ["==", ["get", key], value]."""
    if not filt:
        return True
    if filt[0] == "==" and isinstance(filt[1], list) and filt[1][0] == "get":
        return props.get(filt[1][1]) == filt[2]
    return True


def unexplained_colors(l, path):
    """A layer with a legend whose circle color is a ["match", ["get", key], ...] must name every color it draws."""
    expr = (l.get("paint") or {}).get("circle-color")
    if not l.get("legend") or not (isinstance(expr, list) and expr and expr[0] == "match"
                                   and isinstance(expr[1], list) and expr[1][0] == "get"):
        return []
    key, pairs, fallback = expr[1][1], expr[2:-1], expr[-1]
    color_of = dict(zip(pairs[0::2], pairs[1::2]))
    keyed = {i.get("color") for i in l["legend"] if not i.get("hollow") and not i.get("layers")}
    drawn = {}
    for feat in json.loads(Path(path).read_text(encoding="utf-8")).get("features") or []:
        p = feat.get("properties") or {}
        if _passes(l.get("filter"), p):
            c = color_of.get(p.get(key), fallback)
            drawn.setdefault(c, p.get(key))
    return [f"color {c} (for {key} {v!r}) is drawn but has no legend line" for c, v in drawn.items() if c not in keyed]


def link_addresses(links):
    out = []
    if links.get("sankey"):
        out.append(links["sankey"])
    if links.get("directions"):
        out.append(links["directions"])
    out.extend(o["url"] for o in links.get("outbound", []))
    return out


def check_links(links_path):
    links = json.loads(Path(links_path).read_text(encoding="utf-8"))
    bad = []
    for url in link_addresses(links):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        except Exception as e:  # noqa: BLE001 - any failure to answer is a failed link
            code = type(e).__name__
        print(f"{code} {url}")
        if code != 200:
            bad.append(url)
    return bad


# Layer gate G-reuse. The stage 1 hospital layers, built before the gate (2026-11-29) and being rebuilt. They are NOT
# exempt: each fails --reuse like any other layer until its reuse.json row names a maintained source. This list only
# labels their failure lines; nothing reads it to skip a check.
STAGE1_LAYERS = frozenset({
    "counties-area", "districts-area", "drive-areas", "closure-areas", "counties", "districts", "closure-outline",
    "closure-routes", "border-er", "hospitals-other", "hospitals-er", "hospital-names", "closure-route-minutes",
    "closure-destinations",
})
try:  # the saved-pulls folder, relative to the repo root (sc_data/paths.py RAW_ROOT)
    RAW_DIR = paths.RAW_ROOT.relative_to(paths.ROOT).as_posix()
except ValueError:
    RAW_DIR = paths.RAW_ROOT.as_posix()


def _norm(s):
    return " ".join(str(s).lower().split())


def _sources_md(raw_path, root):
    """The SOURCES.md of the research_raw folder a saved pull sits in (the folder directly under research_raw)."""
    base = (root / RAW_DIR).resolve()
    try:
        rel = raw_path.resolve().relative_to(base)
    except ValueError:
        return None
    if not rel.parts:
        return None
    return base / rel.parts[0] / "SOURCES.md"


def _lists(text, name):
    """`name` appears in `text` as a whole file or folder name: `reply.json` is not listed by `old_reply.json`."""
    if re.search(r"(?<![\w.\-])" + re.escape(name) + r"(?![\w\-]|\.\w)", text):
        return True
    # The manifests' shorthand for one document saved in two forms: "`report.pdf` / `.txt`" lists report.txt.
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem or "/" in ext:
        return False
    other = re.compile(r"(?<![\w.\-])" + re.escape(stem) + r"\.\w+")
    own = re.compile(r"(?<![\w.])\." + re.escape(ext) + r"(?!\w)")
    return any(other.search(line) and own.search(line) for line in text.splitlines())


FEEDS_DIR = "tools/federal_map/feeds"


def _feed_problems(lid, row, srcs, root):
    """Once a layer has a layers.json entry, its row names the feed script(s) that build it, and every named source is
    read by one of them: a feed's text holds the source's address, its raw file's name or its pull folder's name.
    A tripwire, not proof; a reviewer reads the feed against the source."""
    feeds = row.get("feed")
    feeds = [feeds] if isinstance(feeds, str) else (feeds or [])
    if not feeds:
        return [f"{lid}: names no feed (\"feed\": \"{FEEDS_DIR}/<file>.py\") that builds it from its sources"]
    out, texts = [], []
    for f in feeds:
        p = (root / f).resolve()
        if not p.is_relative_to((root / FEEDS_DIR).resolve()) or not p.is_file():
            out.append(f"{lid}: feed {f} is not a file under {FEEDS_DIR}/")
        else:
            texts.append(p.read_text(encoding="utf-8"))
    if out:
        return out
    for i, s in enumerate(srcs):
        raw = Path((s.get("raw") or "").replace("\\", "/"))
        marks = [m for m in (s.get("url"), raw.name, raw.parent.name if raw.parent.name != paths.RAW_ROOT.name else "") if m]
        if not any(m in t for m in marks for t in texts):
            out.append(f"{lid}: no named feed reads {s.get('name') or f'source {i + 1}'} (none of its address, raw file "
                       f"name or pull folder appears in {', '.join(feeds)})")
    return out


def check_reuse(reuse_path, layers_path, root):
    reuse = json.loads(Path(reuse_path).read_text(encoding="utf-8"))
    rows = reuse.get("layers") or {}
    ids = [l.get("id") for l in json.loads(Path(layers_path).read_text(encoding="utf-8"))]
    problems = []
    stage1_missing = []
    for lid in ids:
        if lid in rows:
            continue
        if lid in STAGE1_LAYERS:
            stage1_missing.append(lid)
        else:
            problems.append(f"{lid}: no row in reuse.json (Layer gate G-reuse: name the public source and map first)")
    if stage1_missing:
        problems.append(f"stage 1 hospital layers with no reuse.json row ({len(stage1_missing)}; built from scratch "
                        f"before the gate, each fails until its row names the maintained source it reads): "
                        f"{', '.join(stage1_missing)}")
    for lid, row in rows.items():
        srcs = row.get("sources") or []
        if not srcs:
            problems.append(f"{lid}: names no public source it reads")
        published = {}
        for i, s in enumerate(srcs):
            sname = s.get("name") or f"source {i + 1}"
            url = s.get("url") or ""
            if not url.startswith(("http://", "https://")):
                problems.append(f"{lid}: {sname} has no web address")
            raw = s.get("raw") or ""
            raw_path = (root / raw).resolve()
            if (not raw or not raw_path.is_relative_to((root / RAW_DIR).resolve()) or not raw_path.is_file()
                    or raw_path.stat().st_size == 0):
                problems.append(f"{lid}: {sname} has no saved raw copy under {RAW_DIR}/ ({raw or 'none named'}; "
                                f"it must be a saved reply file, not a folder or an empty file)")
            else:
                md = _sources_md(raw_path, root)
                if md is None or not md.is_file():
                    problems.append(f"{lid}: {sname}: no SOURCES.md beside its raw copy {raw}")
                else:
                    text = md.read_text(encoding="utf-8")
                    where = md.relative_to(root).as_posix()
                    if url and url not in text:
                        problems.append(f"{lid}: {sname}: {where} does not name {url}")
                    # The saved file itself must be listed: its path inside the pull folder, or a sub-folder holding it.
                    inner = raw_path.resolve().relative_to(md.parent.resolve()).parts
                    names = ["/".join(inner)] + ["/".join(inner[:k]) + "/" for k in range(1, len(inner))]
                    if not any(_lists(text, n) for n in names):
                        problems.append(f"{lid}: {sname}: {where} does not list the raw file {'/'.join(inner)}")
            if not isinstance(s.get("publishes"), list) or not [p for p in s["publishes"] if str(p).strip()]:
                problems.append(f"{lid}: {sname} does not list what it already publishes (\"publishes\": [...], "
                                f"at least one line)")
            for p in s.get("publishes") or []:
                published.setdefault(_norm(p), sname)
        if lid in ids:
            problems += _feed_problems(lid, row, srcs, root)
        pm = row.get("public_map") or {}
        for k in ("name", "url", "improves"):
            if not str(pm.get(k) or "").strip():
                problems.append(f"{lid}: public map it improves on has no {k}")
        if not isinstance(row.get("computes"), list):
            problems.append(f"{lid}: does not say what our code works out itself (\"computes\": [...], "
                            f"an empty list only if it computes nothing)")
        for c in row.get("computes") or []:
            if _norm(c) in published:
                problems.append(f"{lid}: computes \"{c}\", which {published[_norm(c)]} already publishes: read it instead")
    waiting = sorted(set(rows) - set(ids))
    return rows, problems, waiting


def check_scenarios(scenarios_path):
    """Every scenario has a title, a `what`, an `origin` line and at least one source
    with a label and an https address, and every figure on a hospital row names its report year."""
    data = json.loads(Path(scenarios_path).read_text(encoding="utf-8"))
    entries = data.get("scenarios") or []
    problems = []
    if not entries:
        problems.append("no scenarios in the file")
    for e in entries:
        sid = e.get("id") or "(no id)"
        for k in ("title", "what", "origin"):
            if not str(e.get(k) or "").strip():
                problems.append(f"{sid}: has no {k}")
        srcs = e.get("sources") or []
        if not srcs:
            problems.append(f"{sid}: names no source")
        for s in srcs:
            if not str(s.get("label") or "").strip():
                problems.append(f"{sid}: a source has no label ({s.get('url')})")
            if not str(s.get("url") or "").startswith("https://"):
                problems.append(f"{sid}: source {s.get('label')!r} has no https address")
        for h in e.get("hospitals") or []:
            if (h.get("net_income") is not None or h.get("extra_medicaid") is not None) and not h.get("fy_end"):
                problems.append(f"{sid}: {h.get('id')} shows a dollar figure with no report year")
    return entries, problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenarios", action="store_true")
    ap.add_argument("--scenarios-file", default=str(PAGE / "data" / "scenarios.json"))
    ap.add_argument("--layers", default=str(PAGE / "config" / "layers.json"))
    ap.add_argument("--page", default=str(PAGE))
    ap.add_argument("--links", action="store_true")
    ap.add_argument("--links-file", default=str(PAGE / "config" / "links.json"))
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--reuse-file", default=str(HERE / "config" / "reuse.json"))
    ap.add_argument("--root", default=str(HERE.parents[1]))
    a = ap.parse_args(argv)
    if a.reuse:
        rows, problems, waiting = check_reuse(a.reuse_file, a.layers, Path(a.root))
        for p in problems:
            print(p)
        if problems:
            return 1
        print(f"reuse OK: {len(rows)} rows")
        if waiting:
            print(f"rows written before their layer entry: {', '.join(waiting)}")
        return 0
    if a.scenarios:
        entries, problems = check_scenarios(a.scenarios_file)
        for p in problems:
            print(p)
        if problems:
            return 1
        print(f"scenarios OK: {len(entries)}")
        return 0
    if a.links:
        bad = check_links(a.links_file)
        for url in bad:
            print(f"link failed: {url}")
        if bad:
            return 1
        print("links OK")
        return 0
    layers, problems = check_layers(a.layers, Path(a.page))
    for p in problems:
        print(p)
    if problems:
        return 1
    print(f"layers OK: {len(layers)} entries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
