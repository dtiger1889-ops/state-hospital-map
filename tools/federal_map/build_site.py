"""Build the hospital map's public copy for a static site (mackforge.dev serves the South Carolina one).

    PY tools/federal_map/build_site.py --target site [--site-dir <static-site clone>] [--no-copy]

It writes build/site/ in a static site's layout. The site icon (tools/sc_data/icon/sc-palmetto.svg, or --icon <svg>) is
optional: without one the build still runs and prints how to supply one (the header's icon and the tab icon then stay
empty). With no --site-dir and no `site_dir` in tools/sc_data/local_paths.json (or MAP_SITE_DIR), it only builds; copy
build/site/ to your host yourself. The layout (sc/ is the state's postal code in lowercase, SITE_PAGE, read from config/state.json; the funding chart's
folder beside it, KEEP_OUT, follows):
  sc/                         a copy of page/, less every config/layers.json entry with "public": false or "demo": true
                               (example data, shown only with ?demo=1) and each file only those entries used, plus the
                               site pieces: the link preview tags (site/head.html) at the page's <!--SITE_HEAD--> marker,
                               and mackforge.dev's own header with its main navigation and share menu (the shared
                               tools/sc_data/site_nav/nav.html, its links pointed one folder up) at <!--SITE_NAV-->, with
                               site/site.css, site-nav.css, site-nav.js and the Funding chart's share.js beside the page
  sc/assets/preview.png        the link preview image (site/preview.png, made by make_site_preview.py; without it the build
                               still runs, prints a note and leaves this file out)
  assets/icons/sc-palmetto.svg the shared icon, which the site header links to
A missing site piece or marker stops the build before anything is written. Then it searches every text file under build/site/
for a local path, a local, home-network or tailnet address, or a build note (a drive or network share path, `archive/`,
`tools/`, `research_raw`, `localhost`, a 127.x, 10.x, 172.16-31.x, 192.168.x or 169.254.x address, a 100.64.0.0/10 address,
a `*.ts.net` name, a pointer to specs/, audits/, CHECKPOINT, THREADS.md, FILES.md, CLAUDE.md or changelog.jsonl, or a dev file
such as tests/, a .py script or feeds/); a hit stops the build with exit 1, naming file and text, and nothing is copied. Then
it copies the build into the site clone (unless --no-copy). The clone's sc/funding/ (the funding chart, built by
build_page.py) is never written or listed. Files in the clone's sc/ that the build no longer produces (a layer withdrawn after
publishing) are removed, so they stop being public after the next publish; nothing outside sc/ is touched. The header's icon link on the site's own pages (index.html, guides.html, sites.html) is
hand-written there, not written here.
"""
import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
from sc_data import paths, state  # noqa: E402

PAGE = HERE / "page"
OUT = HERE / "build" / "site"
ICON = HERE.parent / "sc_data" / "icon" / "sc-palmetto.svg"
SITE_TEMPLATE = HERE / "site"
SHARE_JS = HERE.parent / "funding_sankey" / "site" / "share.js"  # one share menu script for both pages
NAV_DIR = HERE.parent / "sc_data" / "site_nav"  # the site header, shared with the Funding chart
NAV_PIECES = ("nav.html", "site-nav.css", "site-nav.js")
NAV_MARKER = "<!--SITE_NAV-->"
NAV_ROOT = "../"  # sc/ is one folder below the site root
NAV_CURRENT = ' aria-current="page"'  # the header's South Carolina icon links to this page
MARKERS = {"<!--SITE_HEAD-->": "head.html"}
SITE_PIECES = ("head.html", "site.css")  # required; site/preview.png is optional (see preview_missing)
SITE_REPO = paths.SITE_DIR  # None unless local_paths.json or MAP_SITE_DIR names a static-site clone
SITE_PAGE = state.POSTAL.lower()  # the map's folder on the site: the state's postal code ("sc" for South Carolina)
KEEP_OUT = (SITE_PAGE + "/funding/",)  # the clone's folders this build never writes or lists
TEXT_SUFFIXES = (".html", ".js", ".mjs", ".css", ".json", ".geojson", ".md", ".txt", ".svg")
# a local path, a local, home-network or tailnet address, or a build note in a built file. An address must not sit inside a
# longer dotted number (a version string); a closing full stop after it is fine.
_ADDR_START = r"(?<!\d)(?<!\d\.)"
_ADDR_END = r"(?!\d)(?!\.\d)"
_OCTET = r"\d{1,3}"
FORBIDDEN = [("a drive path", re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]")),
             ("a network share path", re.compile(r"(?<!\\)\\\\(?!\\)[A-Za-z0-9_.-]{2,}\\[A-Za-z0-9$_.-]{2,}")),
             ("archive/", re.compile(r"archive/")),
             ("tools/", re.compile(r"tools/")), ("research_raw", re.compile(r"research_raw")),
             ("a local address", re.compile(r"localhost|" + _ADDR_START + r"127\.%s\.%s\.%s" % (_OCTET, _OCTET, _OCTET)
                                            + _ADDR_END)),
             ("a home-network address", re.compile(
                 _ADDR_START + r"(?:10\.%s\.%s\.%s|172\.(?:1[6-9]|2\d|3[01])\.%s\.%s|192\.168\.%s\.%s|169\.254\.%s\.%s)"
                 % (_OCTET, _OCTET, _OCTET, _OCTET, _OCTET, _OCTET, _OCTET, _OCTET, _OCTET) + _ADDR_END)),
             ("a tailnet address", re.compile(
                 _ADDR_START + r"100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.%s\.%s" % (_OCTET, _OCTET) + _ADDR_END)),
             ("a tailnet name", re.compile(r"[A-Za-z0-9-]+\.ts\.net\b", re.I)),
             ("a spec, audit or checkpoint pointer", re.compile(
                 r"(?<![\w./-])(?:specs|audits)/|\bCHECKPOINT(?:\.md)?\b|\b(?:THREADS|FILES|CLAUDE)\.md\b|changelog\.jsonl")),
             ("a dev file pointer", re.compile(r"(?<![\w./-])tests?/|\b[\w-]+\.py\b|\btest_[\w-]+\.mjs\b|\bfeeds/"))]


class BuildError(Exception):
    """A build input is missing or wrong; the message names it."""


def local_path_hits(root):
    """[(relative file, label, the text around the hit)] for every text file under root that carries a local path, a local
    or tailnet address, or a build note."""
    hits = []
    root = Path(root)
    for f in sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in TEXT_SUFFIXES):
        text = f.read_text(encoding="utf-8", errors="replace")
        for label, rx in FORBIDDEN:
            m = rx.search(text)
            if m:
                a = max(0, m.start() - 30)
                hits.append((str(f.relative_to(root)).replace("\\", "/"), label, text[a:m.end() + 30].replace("\n", " ")))
    return hits


def entry_files(e):
    """The page files one layers.json entry reads."""
    files = [e.get("file")]
    if isinstance(e.get("values"), dict):
        files.append(e["values"].get("file"))
    return {f for f in files if f}


def split_layers(layers):
    """(kept entries, dropped entries): an entry with "public": false or "demo": true is dropped."""
    kept = [e for e in layers if e.get("public", True) is not False and e.get("demo") is not True]
    dropped = [e for e in layers if e not in kept]
    return kept, dropped


def nav_html(nav_dir=NAV_DIR, root=NAV_ROOT, current=NAV_CURRENT):
    """The site header for a page `root` below the site root; `current` marks its South Carolina icon as this page."""
    return (Path(nav_dir) / "nav.html").read_text(encoding="utf-8").strip().replace("{root}", root).replace("{sc_current}", current)


_ASSET_REF = re.compile(r'''(\b(?:src|href)\s*=\s*)(["'])([^"'?#]+\.(?:css|js))(?:\?[^"'#]*)?(#[^"']*)?\2''', re.I)


def stamp_assets(root):
    """In every built .html page under root, add ?v=<first 10 hex of the file's sha256> to each local .css/.js reference, so a
    browser fetches a changed file fresh after a publish (the host caches for 10 minutes). External URLs (a scheme or //) and
    references to files that are not there are left alone. Returns the number of references stamped."""
    root = Path(root)
    n = 0
    for page in sorted(root.rglob("*.html")):
        def one(m):
            nonlocal n
            ref = m.group(3)
            if re.match(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:|//)", ref):
                return m.group(0)
            f = (page.parent / ref.lstrip("/")) if not ref.startswith("/") else (root / ref.lstrip("/"))
            if not f.is_file():
                return m.group(0)
            n += 1
            return f"{m.group(1)}{m.group(2)}{ref}?v={hashlib.sha256(f.read_bytes()).hexdigest()[:10]}{m.group(4) or ''}{m.group(2)}"
        text = page.read_text(encoding="utf-8")
        new = _ASSET_REF.sub(one, text)
        if new != text:
            page.write_text(new, encoding="utf-8")
    return n


def build(out=OUT,page=PAGE, icon=ICON, template=SITE_TEMPLATE, share_js=SHARE_JS, nav_dir=NAV_DIR):
    """Write the public copy under out. Raises BuildError before writing anything when a site piece or page marker is
    missing, or config/layers.json cannot be read. A missing or empty icon is not an error: the copy is built without it
    (see icon_missing). Returns (hits, dropped entry ids, dropped files)."""
    out, page, icon, template, share_js, nav_dir = (Path(out), Path(page), Path(icon), Path(template), Path(share_js),
                                                    Path(nav_dir))
    has_icon = icon.is_file() and icon.stat().st_size > 0
    for p in [template / n for n in SITE_PIECES] + [share_js] + [nav_dir / n for n in NAV_PIECES]:
        if not p.is_file() or p.stat().st_size == 0:
            raise BuildError(f"site piece {p.name} missing from {p.parent.name}/")
    html = (page / "index.html").read_text(encoding="utf-8")
    for m in list(MARKERS) + [NAV_MARKER]:
        if m not in html:
            raise BuildError(f"page/index.html has no {m} marker")
    for m, f in MARKERS.items():
        html = html.replace(m, (template / f).read_text(encoding="utf-8").strip().replace("{root}", NAV_ROOT))
    html = html.replace(NAV_MARKER, nav_html(nav_dir))
    try:
        layers = json.loads((page / "config" / "layers.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise BuildError(f"config/layers.json could not be read: {e}")
    kept, dropped = split_layers(layers)
    used = set().union(*(entry_files(e) for e in kept)) if kept else set()
    scripts = " ".join(p.read_text(encoding="utf-8", errors="replace") for p in page.glob("*.js"))
    # a file a dropped entry read goes too, unless a kept entry or a page script reads it
    gone = sorted(f for e in dropped for f in entry_files(e) if f not in used and f not in scripts)
    if out.exists():
        # this script's own output folder only; files go, folders stay (Windows can hold a folder open)
        for f in sorted(out.rglob("*"), reverse=True):
            if f.is_file():
                f.unlink()
    dest = out / SITE_PAGE
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copytree(page, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    for rel in gone:
        p = dest / rel
        if p.is_file():
            p.unlink()
    if dropped:
        (dest / "config" / "layers.json").write_text(json.dumps(kept, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (dest / "index.html").write_text(html, encoding="utf-8")
    shutil.copy2(template / "site.css", dest / "site.css")
    shutil.copy2(share_js, dest / "share.js")
    for name in NAV_PIECES[1:]:
        shutil.copy2(nav_dir / name, dest / name)
    (dest / "assets").mkdir(exist_ok=True)
    if preview_missing(template) is None:
        shutil.copy2(template / "preview.png", dest / "assets" / "preview.png")
    if has_icon:
        (out / "assets" / "icons").mkdir(parents=True, exist_ok=True)
        shutil.copy2(icon, out / "assets" / "icons" / icon.name)
    stamp_assets(dest)
    return local_path_hits(out), [e.get("id") for e in dropped], gone


def preview_missing(template):
    """The note to print when the link preview image (site/preview.png) is absent or empty, else None. The build still runs
    without it; the copy then has no assets/preview.png, but site/head.html's og:image and twitter:image tags still name
    an image address until they are changed or deleted."""
    png = Path(template) / "preview.png"
    if png.is_file() and png.stat().st_size > 0:
        return None
    return (f"no link preview image at {png}: the copy has no assets/preview.png, but site/head.html's og:image and "
            "twitter:image tags still name an image. Make one with tools/federal_map/make_site_preview.py (needs the "
            "camoufox package and the map served locally, see its docstring), or delete the og:image* and twitter:image "
            "lines in site/head.html (or point them at a picture you host)")


def icon_missing(icon):
    """The note to print when the site icon is absent or empty, else None."""
    icon = Path(icon)
    if icon.is_file() and icon.stat().st_size > 0:
        return None
    return (f"no site icon at {icon}: the header's icon and the tab icon will not load. Supply one by saving an SVG as "
            f"tools/sc_data/icon/{icon.name} (tools/sc_data/icon/build_sc_icon.py draws this map's, from a state outline "
            f"you provide) or by passing --icon <your.svg>; the file lands at assets/icons/{icon.name}")


def copy_to_site(out, site_dir):
    """Copy every built file into the site clone at the same place, then remove from the clone's sc/ every file the build no
    longer produces (a withdrawn layer's data, a dropped script), so nothing withdrawn stays public. Only files under the
    clone's sc/ go: sc/funding/ is never listed or touched, nothing outside sc/ is, and folders stay. Returns (copied,
    removed)."""
    out, site_dir = Path(out), Path(site_dir)
    files = sorted(f.relative_to(out) for f in out.rglob("*") if f.is_file())
    for rel in files:
        if any(rel.as_posix().startswith(k) for k in KEEP_OUT):
            raise BuildError(f"build holds {rel.as_posix()}, inside a folder this build never writes")
    for rel in files:
        (site_dir / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out / rel, site_dir / rel)
    built = {r.as_posix() for r in files}
    page_dir = site_dir / SITE_PAGE
    stale = sorted(r for r in (f.relative_to(site_dir).as_posix() for f in page_dir.rglob("*") if f.is_file())
                   if r not in built and not any(r.startswith(k) for k in KEEP_OUT))
    root = page_dir.resolve()
    for r in stale:
        p = site_dir / r
        # a file that resolves outside the clone's sc/ (a link) is never removed
        if root not in p.resolve().parents:
            raise BuildError(f"{r} resolves outside {SITE_PAGE}/; not removed")
        p.unlink()
    return [r.as_posix() for r in files], stale


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", required=True, choices=["site"])
    ap.add_argument("--site-dir", default=str(SITE_REPO) if SITE_REPO else None,
                    help="the static-site clone the copy goes into (default: site_dir in local_paths.json; none = build only)")
    ap.add_argument("--no-copy", action="store_true", help="build build/site/ only")
    ap.add_argument("--out", default=str(OUT), help=argparse.SUPPRESS)
    ap.add_argument("--page", default=str(PAGE), help=argparse.SUPPRESS)
    ap.add_argument("--icon", default=str(ICON), help=argparse.SUPPRESS)
    ap.add_argument("--template", default=str(SITE_TEMPLATE), help=argparse.SUPPRESS)
    ap.add_argument("--share-js", default=str(SHARE_JS), help=argparse.SUPPRESS)
    ap.add_argument("--nav-dir", default=str(NAV_DIR), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        hits, dropped, gone = build(out=a.out, page=a.page, icon=a.icon, template=a.template, share_js=a.share_js,
                                    nav_dir=a.nav_dir)
    except BuildError as e:
        print(f"build_site: {e}")
        return 1
    if hits:
        print(f"build_site: {len(hits)} local path or build note hits in {a.out}:")
        for f, label, ctx in hits:
            print(f"   {f}: {label}: ...{ctx}...")
        return 1
    print(f"wrote build/site/{SITE_PAGE}; no local path or build note found; entries dropped {len(dropped)}"
          + (f" ({', '.join(map(str, dropped))}; files dropped: {', '.join(gone) or 'none'})" if dropped else ""))
    for note in (icon_missing(a.icon), preview_missing(a.template)):
        if note:
            print(f"build_site: note: {note}")
    if not a.no_copy and not a.site_dir:
        print("build_site: no site clone given (--site-dir, or site_dir in tools/sc_data/local_paths.json): built "
              "build/site/ only; copy it to your host")
        return 0
    if not a.no_copy:
        try:
            files, removed = copy_to_site(a.out, a.site_dir)
        except BuildError as e:
            print(f"build_site: {e}")
            return 1
        print(f"build_site: copied {len(files)} files into {a.site_dir}")
        for r in removed:
            print(f"   in the site but no longer in the build, removed: {r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
