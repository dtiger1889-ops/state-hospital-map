"""build_site.py: the map's public copy, with its negative cases."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import build_site as bs  # noqa: E402

LAYERS = [{"id": "counties", "file": "data/counties.geojson"},
          {"id": "secret", "file": "data/secret.geojson", "public": False},
          {"id": "example", "file": "data/area_demo.json", "demo": True},
          {"id": "shared-off", "file": "data/counties.geojson", "public": False}]
HTML = "<html><head><!--SITE_HEAD--></head><body><!--SITE_NAV--><div id='menu-sheet'></div></body></html>"
NAV = '<header class="nav"><a class="brand" href="{root}">m</a><a class="sc" href="{root}sc/"{sc_current}>sc</a></header>'


def make_page(tmp_path, extra=None, html=HTML):
    page = tmp_path / "page"
    (page / "data").mkdir(parents=True)
    (page / "config").mkdir()
    (page / "index.html").write_text(html)
    (page / "app.js").write_text("fetch('config/layers.json');")
    (page / "config" / "layers.json").write_text(json.dumps(LAYERS))
    for name in ("counties.geojson", "secret.geojson", "area_demo.json"):
        (page / "data" / name).write_text("{}")
    for name, text in (extra or {}).items():
        (page / name).write_text(text)
    icon = tmp_path / "sc-palmetto.svg"
    icon.write_text("<svg></svg>")
    tpl = tmp_path / "site_tpl"
    tpl.mkdir()
    (tpl / "head.html").write_text('<meta property="og:title" content="t">')
    (tpl / "site.css").write_text("#map{}")
    (tpl / "preview.png").write_bytes(b"png")
    share = tmp_path / "share.js"
    share.write_text("// share")
    nav = tmp_path / "site_nav"
    nav.mkdir()
    (nav / "nav.html").write_text(NAV)
    (nav / "site-nav.css").write_text(".mf-nav{}")
    (nav / "site-nav.js").write_text("// nav")
    return page, {"icon": icon, "template": tpl, "share_js": share, "nav_dir": nav}


def args(kw):
    return ["--icon", str(kw["icon"]), "--template", str(kw["template"]), "--share-js", str(kw["share_js"]),
            "--nav-dir", str(kw["nav_dir"])]


def test_public_copy_drops_private_and_example_entries_and_only_their_files(tmp_path):
    page, kw = make_page(tmp_path)
    out = tmp_path / "site"
    hits, dropped, gone = bs.build(out, page, **kw)
    assert hits == []
    assert dropped == ["secret", "example", "shared-off"]
    assert gone == ["data/area_demo.json", "data/secret.geojson"]
    kept = json.loads((out / "sc" / "config" / "layers.json").read_text(encoding="utf-8"))
    assert [e["id"] for e in kept] == ["counties"]
    assert (out / "sc" / "data" / "counties.geojson").is_file(), "a file a kept entry reads stays"
    assert not (out / "sc" / "data" / "secret.geojson").exists() and not (out / "sc" / "data" / "area_demo.json").exists()
    assert (out / "assets" / "icons" / "sc-palmetto.svg").is_file()
    assert json.loads((page / "config" / "layers.json").read_text()) == LAYERS, "page/ is never written"


def test_site_pieces_fill_the_markers_and_land_beside_the_page(tmp_path):
    page, kw = make_page(tmp_path)
    out = tmp_path / "site"
    bs.build(out, page, **kw)
    html = (out / "sc" / "index.html").read_text()
    assert "og:title" in html and 'class="nav"' in html and "<!--SITE_" not in html
    # the site header's links point one folder up, and its South Carolina icon marks this page as the current one
    assert 'class="brand" href="../"' in html and 'href="../sc/" aria-current="page"' in html and "{root}" not in html
    for rel in ("site.css", "share.js", "site-nav.css", "site-nav.js", "assets/preview.png"):
        assert (out / "sc" / rel).is_file()
    assert (page / "index.html").read_text() == HTML, "page/index.html keeps its markers"


def test_local_css_and_js_links_get_a_content_hash_that_changes_with_the_file(tmp_path):
    import hashlib
    html = ('<html><head><!--SITE_HEAD--><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter">'
            '<link rel="stylesheet" href="map.css"><link rel="stylesheet" href="vendor/v.css?old=1"></head><body><!--SITE_NAV-->'
            '<script src="vendor/v.js"></script><script src="app.js"></script><script src="//cdn.example.org/x.js"></script>'
            '<script src="missing.js"></script><a href="other.html">x</a></body></html>')
    page, kw = make_page(tmp_path, {"map.css": "a{}", "vendor_note.txt": "n"}, html=html)
    (page / "vendor").mkdir()
    (page / "vendor" / "v.css").write_text("v{}")
    (page / "vendor" / "v.js").write_text("var v;")

    def h(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()[:10]
    out = tmp_path / "site"
    bs.build(out, page, **kw)
    built = (out / "sc" / "index.html").read_text()
    assert f'href="map.css?v={h(out / "sc" / "map.css")}"' in built
    assert f'src="app.js?v={h(out / "sc" / "app.js")}"' in built
    assert f'src="vendor/v.js?v={h(out / "sc" / "vendor" / "v.js")}"' in built
    assert f'href="vendor/v.css?v={h(out / "sc" / "vendor" / "v.css")}"' in built and "old=1" not in built
    assert f'href="site-nav.css' not in built or "?v=" in built  # nav pieces are referenced by the nav, if at all
    # external URLs, a missing file and a non-asset link are untouched
    assert 'href="https://fonts.googleapis.com/css2?family=Inter"' in built
    assert 'src="//cdn.example.org/x.js"' in built and 'src="missing.js"' in built and 'href="other.html"' in built
    assert (page / "index.html").read_text() == html, "page/index.html is never stamped"
    # a changed file gets a different hash
    (page / "app.js").write_text("fetch('config/layers.json'); // changed")
    bs.build(out, page, **kw)
    built2 = (out / "sc" / "index.html").read_text()
    assert f'src="app.js?v={h(out / "sc" / "app.js")}"' in built2
    assert built2 != built and f'href="map.css?v={h(out / "sc" / "map.css")}"' in built2


def test_a_missing_marker_or_piece_stops_the_build_and_writes_nothing(tmp_path, capsys):
    page, kw = make_page(tmp_path, html="<html><head></head><body></body></html>")
    out = tmp_path / "site"
    assert bs.main(["--target", "site", "--no-copy", "--out", str(out), "--page", str(page)] + args(kw)) == 1
    assert "no <!--SITE_HEAD--> marker" in capsys.readouterr().out and not out.exists()
    page2, kw2 = make_page(tmp_path / "b")
    (kw2["template"] / "site.css").unlink()
    assert bs.main(["--target", "site", "--no-copy", "--out", str(out), "--page", str(page2)] + args(kw2)) == 1
    assert "site piece site.css missing" in capsys.readouterr().out and not out.exists()
    page3, kw3 = make_page(tmp_path / "c", html="<html><head><!--SITE_HEAD--></head><body></body></html>")
    assert bs.main(["--target", "site", "--no-copy", "--out", str(out), "--page", str(page3)] + args(kw3)) == 1
    assert "no <!--SITE_NAV--> marker" in capsys.readouterr().out and not out.exists()
    page4, kw4 = make_page(tmp_path / "d")
    (kw4["nav_dir"] / "site-nav.js").unlink()
    assert bs.main(["--target", "site", "--no-copy", "--out", str(out), "--page", str(page4)] + args(kw4)) == 1
    assert "site piece site-nav.js missing" in capsys.readouterr().out and not out.exists()


def test_negative_a_page_with_a_local_path_or_address_fails_the_scan(tmp_path, capsys):
    page, kw = make_page(tmp_path, {"notes.html": "<p>see C:/Users/x/file.csv</p>",
                                    "more.js": "// archive/hospital-map.md\nvar u = 'http://100.101.102.103:8801/';"})
    hits, _, _ = bs.build(tmp_path / "site", page, **kw)
    found = {(f, label) for f, label, _ in hits}
    assert ("sc/notes.html", "a drive path") in found
    assert ("sc/more.js", "archive/") in found and ("sc/more.js", "a tailnet address") in found
    rc = bs.main(["--target", "site", "--no-copy", "--out", str(tmp_path / "site2"), "--page", str(page)] + args(kw))
    assert rc == 1 and "local path or build note hits" in capsys.readouterr().out


def test_a_public_address_in_the_100_range_outside_the_tailnet_block_passes(tmp_path):
    page, kw = make_page(tmp_path, {"ok.js": "var a = '100.200.1.1'; var b = 'v100.64.1';"})
    hits, _, _ = bs.build(tmp_path / "site", page, **kw)
    assert hits == []


def labels_found(tmp_path, text, suffix=".js"):
    page, kw = make_page(tmp_path, {"probe" + suffix: text})
    hits, _, _ = bs.build(tmp_path / "site", page, **kw)
    return {label for f, label, _ in hits if f == "sc/probe" + suffix}


def test_negative_home_network_addresses_and_names_fail_the_scan(tmp_path):
    # made-up addresses only: a LAN preview URL, the other private ranges, a tailnet address and name, loopback
    cases = {
        "a home-network address": ["var u = 'http://192.168.1.10:8801/';", "// 10.1.2.3", "host 172.16.0.5.", "host 172.31.9.9",
                                   "x 169.254.7.7"],
        "a tailnet address": ["see 100.64.1.2.", "see 100.127.255.254"],
        "a tailnet name": ["fetch('http://box-1.tail1234.ts.net:8801/')", "// Laptop.TS.NET"],
        "a local address": ["fetch('http://127.0.0.2:8801/')", "// 127.0.0.1", "// localhost"],
        "a network share path": ["// \\\\fileserver\\users\\someone"],
    }
    for n, (label, texts) in enumerate(cases.items()):
        for m, text in enumerate(texts):
            assert label in labels_found(tmp_path / f"a{n}_{m}", text), (label, text)


def test_negative_spec_audit_checkpoint_and_dev_file_pointers_fail_the_scan(tmp_path):
    pointers = ["// see specs/federal-data-map.md", "// see audits/review.md", "// CHECKPOINT.md has the state",
                "// CHECKPOINT", "// THREADS.md", "// FILES.md", "// CLAUDE.md", "// changelog.jsonl"]
    for n, text in enumerate(pointers):
        assert "a spec, audit or checkpoint pointer" in labels_found(tmp_path / f"p{n}", text), text
    dev = ["// tests/js/test_logic.mjs", "// see test_logic.mjs", "// feeds/access.py", "// feeds/pull_door_times.py",
           "// run pull_door_times.py", "// test/fixtures"]
    for n, text in enumerate(dev):
        assert "a dev file pointer" in labels_found(tmp_path / f"d{n}", text), text


def test_ordinary_public_text_passes_the_scan(tmp_path):
    text = ("<p>Data version 10.2.3 and 1.2.3.4.5. Public addresses 8.8.8.8, 172.32.0.1, 172.15.0.1, 192.169.1.1, "
            "100.63.1.1, 100.128.1.1, 11.1.2.3. Hours 10.30. The hospital's specs and audit of beds; a checkpoint "
            "at the border; ts.net is not a name here. Read https://example.org/specs/page. Feeds from hospitals; "
            "the tests of time; a regex \\\\d\\\\w in a string. Latest news: python is a language.</p>")
    page, kw = make_page(tmp_path, {"ok.html": text})
    hits, _, _ = bs.build(tmp_path / "site", page, **kw)
    assert hits == []


def test_builds_without_the_site_icon_and_says_how_to_supply_one(tmp_path, capsys):
    page, kw = make_page(tmp_path)
    kw["icon"] = tmp_path / "none.svg"
    out = tmp_path / "site"
    rc = bs.main(["--target", "site", "--no-copy", "--out", str(out), "--page", str(page)] + args(kw))
    text = capsys.readouterr().out
    assert rc == 0 and "no site icon" in text and "--icon <your.svg>" in text
    assert (out / "sc" / "index.html").is_file()
    assert not (out / "assets" / "icons").exists()


def test_builds_without_the_link_preview_image_and_says_how_to_make_one(tmp_path, capsys):
    page, kw = make_page(tmp_path)
    (kw["template"] / "preview.png").unlink()
    out = tmp_path / "site"
    rc = bs.main(["--target", "site", "--no-copy", "--out", str(out), "--page", str(page)] + args(kw))
    text = capsys.readouterr().out
    assert rc == 0 and "no link preview image" in text and "make_site_preview.py" in text
    assert (out / "sc" / "index.html").is_file()
    assert not (out / "sc" / "assets" / "preview.png").exists()
    # an empty file counts as absent, and a real one is copied with no note (negative)
    (kw["template"] / "preview.png").write_bytes(b"")
    assert bs.preview_missing(kw["template"]) is not None
    (kw["template"] / "preview.png").write_bytes(b"png")
    assert bs.preview_missing(kw["template"]) is None
    out2 = tmp_path / "site2"
    assert bs.main(["--target", "site", "--no-copy", "--out", str(out2), "--page", str(page)] + args(kw)) == 0
    assert "no link preview image" not in capsys.readouterr().out
    assert (out2 / "sc" / "assets" / "preview.png").read_bytes() == b"png"


def test_with_no_site_clone_given_it_builds_only(tmp_path, capsys, monkeypatch):
    page, kw = make_page(tmp_path)
    out = tmp_path / "site"
    monkeypatch.setattr(bs, "SITE_REPO", None)
    rc = bs.main(["--target", "site", "--out", str(out), "--page", str(page)] + args(kw))
    text = capsys.readouterr().out
    assert rc == 0 and "no site clone given" in text and (out / "sc" / "index.html").is_file()


def test_copy_into_the_clone_never_touches_funding(tmp_path):
    page, kw = make_page(tmp_path)
    out = tmp_path / "site"
    bs.build(out, page, **kw)
    clone = tmp_path / "clone"
    (clone / "sc" / "funding" / "data").mkdir(parents=True)
    (clone / "sc" / "funding" / "index.html").write_text("funding")
    (clone / "sc" / "funding" / "data" / "flows.json").write_text("{}")
    files, removed = bs.copy_to_site(out, clone)
    assert "sc/index.html" in files and "assets/icons/sc-palmetto.svg" in files
    assert removed == []
    assert (clone / "sc" / "funding" / "index.html").read_text() == "funding"
    assert (clone / "sc" / "funding" / "data" / "flows.json").exists()


def test_a_layer_withdrawn_after_publishing_loses_its_files_in_the_clone(tmp_path, capsys):
    # first publish: the layer is public and its data goes to the clone
    page, kw = make_page(tmp_path)
    layers = json.loads((page / "config" / "layers.json").read_text())
    layers[1]["public"] = True  # "secret" is public for the first publish
    (page / "config" / "layers.json").write_text(json.dumps(layers))
    clone = tmp_path / "clone"
    out = tmp_path / "site"
    bs.build(out, page, **kw)
    bs.copy_to_site(out, clone)
    assert (clone / "sc" / "data" / "secret.geojson").is_file()
    # outside the map's own output: the funding chart and files elsewhere in the clone
    (clone / "sc" / "funding").mkdir()
    (clone / "sc" / "funding" / "index.html").write_text("funding")
    (clone / "index.html").write_text("site home")
    (clone / "guides.html").write_text("guides")
    (clone / "assets" / "icons").mkdir(parents=True, exist_ok=True)
    (clone / "assets" / "icons" / "other.svg").write_text("<svg/>")
    # the layer is then withdrawn: the next publish drops its entry, and its old file must go from the clone
    layers[1]["public"] = False
    (page / "config" / "layers.json").write_text(json.dumps(layers))
    rc = bs.main(["--target", "site", "--site-dir", str(clone), "--out", str(out), "--page", str(page)] + args(kw))
    assert rc == 0 and "removed: sc/data/secret.geojson" in capsys.readouterr().out
    assert not (clone / "sc" / "data" / "secret.geojson").exists()
    assert (clone / "sc" / "data" / "counties.geojson").is_file() and (clone / "sc" / "index.html").is_file()
    assert (clone / "sc" / "funding" / "index.html").read_text() == "funding"
    assert (clone / "index.html").read_text() == "site home" and (clone / "guides.html").read_text() == "guides"
    assert (clone / "assets" / "icons" / "other.svg").exists()


def test_stale_files_anywhere_under_the_clones_sc_go_but_nothing_outside_it(tmp_path):
    page, kw = make_page(tmp_path)
    out = tmp_path / "site"
    bs.build(out, page, **kw)
    clone = tmp_path / "clone"
    (clone / "sc" / "deep" / "er").mkdir(parents=True)
    (clone / "sc" / "old.js").write_text("old")
    (clone / "sc" / "deep" / "er" / "old.json").write_text("{}")
    (clone / "scx").mkdir()
    (clone / "scx" / "keep.txt").write_text("a sibling folder that only starts with sc")
    (clone / "sc-notes.txt").write_text("a sibling file that only starts with sc")
    _, removed = bs.copy_to_site(out, clone)
    assert removed == ["sc/deep/er/old.json", "sc/old.js"]
    assert not (clone / "sc" / "old.js").exists() and not (clone / "sc" / "deep" / "er" / "old.json").exists()
    assert (clone / "scx" / "keep.txt").exists() and (clone / "sc-notes.txt").exists()


def test_the_site_folder_and_the_kept_out_folder_come_from_the_states_postal_code(tmp_path, monkeypatch):
    import importlib
    from sc_data import state
    assert bs.SITE_PAGE == "sc" and bs.KEEP_OUT == ("sc/funding/",)  # South Carolina: the live build is unchanged
    monkeypatch.setattr(state, "POSTAL", "DE")
    try:
        importlib.reload(bs)
        assert bs.SITE_PAGE == "de" and bs.KEEP_OUT == ("de/funding/",)
        page, kw = make_page(tmp_path)
        out = tmp_path / "site"
        bs.build(out, page, **kw)
        assert (out / "de" / "index.html").is_file() and not (out / "sc").exists()  # negative: nothing goes under sc/
        clone = tmp_path / "clone"
        (clone / "de" / "funding").mkdir(parents=True)
        (clone / "de" / "funding" / "index.html").write_text("funding")
        (clone / "de" / "old.js").write_text("old")
        files, removed = bs.copy_to_site(out, clone)
        assert "de/index.html" in files and removed == ["de/old.js"]
        assert (clone / "de" / "funding" / "index.html").read_text() == "funding"
    finally:
        monkeypatch.undo()
        importlib.reload(bs)
    assert bs.SITE_PAGE == "sc"
