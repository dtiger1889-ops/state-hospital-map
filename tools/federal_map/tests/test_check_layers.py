"""check_layers.py: the real layer list passes; a missing file or a property the file lacks fails, named."""
import importlib.util
import json

import pytest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


def load():
    spec = importlib.util.spec_from_file_location("check_layers", HERE / "check_layers.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def page_dir(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "pts.geojson").write_text(json.dumps(
        {"features": [{"properties": {"name": "A", "er": True}, "geometry": None}]}), encoding="utf-8")
    (tmp_path / "cards.js").write_text("window.HM_CARDS = ['hospital'];", encoding="utf-8")
    return tmp_path


def entry(**kw):
    e = {"id": "pts", "title": "Points", "file": "data/pts.geojson", "type": "circle",
         "paint": {"circle-color": "#000"}, "visible": True}
    e.update(kw)
    return e


def run(mod, tmp_path, layers):
    p = tmp_path / "layers.json"
    p.write_text(json.dumps(layers), encoding="utf-8")
    return mod.main(["--layers", str(p), "--page", str(tmp_path)])


@pytest.mark.skipif(not (HERE / "page" / "data").is_dir(),
                    reason="needs tools/federal_map/page/data/: run the feeds first")
def test_real_layers_pass(capsys):
    mod = load()
    assert mod.main([]) == 0
    assert "layers OK: 16 entries" in capsys.readouterr().out


def test_layout_and_variant_properties_are_checked(tmp_path, capsys):
    """negative: a label or a variant paint reading a property the file lacks is named"""
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data" / "x.geojson").write_text(json.dumps(
        {"features": [{"properties": {"name": "A"}, "geometry": None}]}), encoding="utf-8")
    mod = load()
    p = tmp_path / "layers.json"
    p.write_text(json.dumps([{"id": "lab", "title": "t", "file": "data/x.geojson", "type": "symbol", "paint": {},
                              "visible": True, "layout": {"text-field": ["get", "label"]},
                              "variants": [{"label": "v", "paint": {"fill-color": ["get", "m9"]}}]}]), encoding="utf-8")
    assert mod.main(["--layers", str(p), "--page", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "property label" in out and "property m9" in out


def test_fixture_passes(tmp_path, capsys):
    mod = load()
    page = page_dir(tmp_path)
    ok = entry(filter=["==", ["get", "er"], True], popup={"name": "Name"}, card="hospital")
    assert run(mod, page, [ok]) == 0


def test_missing_file_names_the_entry(tmp_path, capsys):
    mod = load()
    page = page_dir(tmp_path)
    assert run(mod, page, [entry(id="ghost", file="data/nope.geojson")]) == 1
    assert "ghost: file data/nope.geojson not found" in capsys.readouterr().out


def test_missing_property_names_the_property(tmp_path, capsys):
    mod = load()
    page = page_dir(tmp_path)
    bad = entry(paint={"circle-radius": ["get", "relies_pop"]})
    assert run(mod, page, [bad]) == 1
    assert "property relies_pop not in" in capsys.readouterr().out


def test_drawn_color_without_a_legend_line_fails(tmp_path, capsys):
    mod = load()
    page = page_dir(tmp_path)
    paint = {"circle-color": ["match", ["get", "name"], "A", "#9a9a9a", "#ffffff"]}
    bad = entry(paint=paint, legend=[{"color": "#ffffff", "label": "Other"}])
    assert run(mod, page, [bad]) == 1
    assert "color #9a9a9a (for name 'A') is drawn but has no legend line" in capsys.readouterr().out
    good = entry(paint=paint, legend=[{"color": "#ffffff", "label": "Other"}, {"color": "#9a9a9a", "label": "A"}])
    assert run(mod, page, [good]) == 0


REUSE_BAD = HERE / "tests" / "fixtures" / "reuse_bad"


def reuse_run(mod, layers, reuse, root):
    return mod.main(["--reuse", "--layers", str(layers), "--reuse-file", str(reuse), "--root", str(root)])


def test_reuse_real_config_fails_on_stage1_layers_without_rows(capsys):
    """the stage 1 hospital layers have no exemption: every one in the real layer list with no reuse.json row is named
    and the gate fails, until its row names a maintained source"""
    mod = load()
    layers = json.loads((HERE / "page" / "config" / "layers.json").read_text(encoding="utf-8"))
    rows = json.loads((HERE / "config" / "reuse.json").read_text(encoding="utf-8")).get("layers") or {}
    missing = [l["id"] for l in layers if l["id"] in mod.STAGE1_LAYERS and l["id"] not in rows]
    code = mod.main(["--reuse"])
    out = capsys.readouterr().out
    if missing:
        assert code == 1
        line = next(x for x in out.splitlines() if x.startswith("stage 1 hospital layers with no reuse.json row"))
        assert all(lid in line for lid in missing)
    assert "not checked" not in out


def test_reuse_stage1_id_has_no_exemption(tmp_path, capsys):
    """negative: a rebuilt stage 1 layer (same id) with no row fails; the same id with a good row passes"""
    mod = load()
    root = write_good(tmp_path)
    (root / "layers.json").write_text(json.dumps([{"id": "hospitals-er"}]), encoding="utf-8")
    assert reuse_run(mod, root / "layers.json", root / "reuse.json", root) == 1
    assert "stage 1 hospital layers with no reuse.json row (1;" in capsys.readouterr().out
    reuse = json.loads((root / "reuse.json").read_text(encoding="utf-8"))
    reuse["layers"] = {"hospitals-er": reuse["layers"]["money"]}
    (root / "reuse.json").write_text(json.dumps(reuse), encoding="utf-8")
    assert reuse_run(mod, root / "layers.json", root / "reuse.json", root) == 0


@pytest.mark.skipif(not REUSE_BAD.is_dir(), reason="the planted bad reuse fixture is not shipped")
def test_reuse_negative_fixture_fails_on_each_rule(capsys):
    """negative: the stage 1 mistake (an ER list computed although CMS publishes it) and its companions are named"""
    mod = load()
    assert reuse_run(mod, REUSE_BAD / "layers.json", REUSE_BAD / "reuse.json", REUSE_BAD) == 1
    out = capsys.readouterr().out
    assert "no-row: no row in reuse.json" in out
    assert 'er-list: computes "hospitals with emergency services", which CMS Hospital General Information already publishes' in out
    assert "er-list: Unsaved source has no saved raw copy" in out
    assert "er-list: public map it improves on has no improves" in out


def write_good(tmp_path, url="https://data.example.gov/a", md_url=None):
    raw = tmp_path / "raw/pull-2026-12"
    raw.mkdir(parents=True)
    (raw / "reply.json").write_text("{}", encoding="utf-8")
    (raw / "SOURCES.md").write_text(f"- {md_url or url} -> reply.json\n", encoding="utf-8")
    (tmp_path / "layers.json").write_text(json.dumps([{"id": "money"}]), encoding="utf-8")
    feeds = tmp_path / "tools" / "federal_map" / "feeds"
    feeds.mkdir(parents=True)
    (feeds / "money.py").write_text('RAW = "raw/pull-2026-12/reply.json"\n', encoding="utf-8")
    row = {"sources": [{"name": "Awards API", "url": url, "raw": "raw/pull-2026-12/reply.json",
                        "publishes": ["obligations by county"]}],
           "feed": "tools/federal_map/feeds/money.py",
           "public_map": {"name": "State page", "url": "https://example.gov/state", "improves": "Answers from an address."},
           "computes": ["obligations per person"]}
    (tmp_path / "reuse.json").write_text(json.dumps({"layers": {"money": row}}), encoding="utf-8")
    return tmp_path


def test_reuse_good_row_passes(tmp_path, capsys):
    mod = load()
    root = write_good(tmp_path)
    assert reuse_run(mod, root / "layers.json", root / "reuse.json", root) == 0
    assert "reuse OK: 1 rows" in capsys.readouterr().out


def test_reuse_sources_md_must_name_the_address(tmp_path, capsys):
    """negative: a raw copy whose SOURCES.md does not name the source's address fails"""
    mod = load()
    root = write_good(tmp_path, md_url="https://somewhere.else/b")
    assert reuse_run(mod, root / "layers.json", root / "reuse.json", root) == 1
    assert "does not name https://data.example.gov/a" in capsys.readouterr().out


def test_reuse_raw_must_be_a_listed_saved_file(tmp_path, capsys):
    """negative: the pull folder itself, an empty file, or a file SOURCES.md does not list cannot stand in for a reply"""
    mod = load()
    root = write_good(tmp_path)
    reuse = json.loads((root / "reuse.json").read_text(encoding="utf-8"))
    src = reuse["layers"]["money"]["sources"][0]
    pull = root / "raw/pull-2026-12"
    for raw, msg in (("raw/pull-2026-12", "not a folder or an empty file"),
                     ("raw/pull-2026-12/empty.json", "not a folder or an empty file"),
                     ("raw/pull-2026-12/other.json", "does not list the raw file other.json"),
                     ("raw/pull-2026-12/eply.json", "does not list the raw file eply.json"),
                     ("raw/pull-2026-12/reply.js", "does not list the raw file reply.js")):
        (pull / "empty.json").write_text("", encoding="utf-8")
        (pull / "other.json").write_text("{}", encoding="utf-8")
        (pull / "eply.json").write_text("{}", encoding="utf-8")  # only inside the listed name reply.json
        (pull / "reply.js").write_text("{}", encoding="utf-8")  # only a prefix of the listed name reply.json
        src["raw"] = raw
        (root / "reuse.json").write_text(json.dumps(reuse), encoding="utf-8")
        assert reuse_run(mod, root / "layers.json", root / "reuse.json", root) == 1, raw
        assert msg in capsys.readouterr().out, raw


def test_reuse_row_must_name_a_feed_that_reads_its_source(tmp_path, capsys):
    """negative: a built layer whose row names no feed, a missing feed, or a feed that never reads the named source
    (values made up in our code) fails; a row written before its layer entry needs no feed yet"""
    mod = load()
    root = write_good(tmp_path)
    reuse = json.loads((root / "reuse.json").read_text(encoding="utf-8"))
    row = reuse["layers"]["money"]
    feed = root / "tools" / "federal_map" / "feeds" / "money.py"
    for setup, msg in ((lambda: row.pop("feed"), "money: names no feed"),
                       (lambda: row.update(feed="tools/federal_map/feeds/gone.py"), "feed tools/federal_map/feeds/gone.py is not a file"),
                       (lambda: row.update(feed="tools/federal_map/feeds/../../../raw/pull-2026-12/SOURCES.md"),
                        "is not a file under tools/federal_map/feeds/"),
                       (lambda: (row.update(feed="tools/federal_map/feeds/money.py"),
                                 feed.write_text("VALUES = {'45001': 12.5}\n", encoding="utf-8")),
                        "no named feed reads Awards API")):
        setup()
        (root / "reuse.json").write_text(json.dumps(reuse), encoding="utf-8")
        assert reuse_run(mod, root / "layers.json", root / "reuse.json", root) == 1, msg
        assert msg in capsys.readouterr().out
    (root / "layers.json").write_text(json.dumps([]), encoding="utf-8")
    row.pop("feed")
    (root / "reuse.json").write_text(json.dumps(reuse), encoding="utf-8")
    assert reuse_run(mod, root / "layers.json", root / "reuse.json", root) == 0


def test_reuse_computes_and_publishes_cannot_be_left_out(tmp_path, capsys):
    """negative: leaving out `computes`, or an empty `publishes`, no longer slips past the computes-vs-publishes
    tripwire (a reworded line still can; the G-audit reviewer reads the feed for that)"""
    mod = load()
    root = write_good(tmp_path)
    reuse = json.loads((root / "reuse.json").read_text(encoding="utf-8"))
    row = reuse["layers"]["money"]
    row.pop("computes")
    (root / "reuse.json").write_text(json.dumps(reuse), encoding="utf-8")
    assert reuse_run(mod, root / "layers.json", root / "reuse.json", root) == 1
    assert "money: does not say what our code works out itself" in capsys.readouterr().out
    row["computes"] = []
    row["sources"][0]["publishes"] = []
    (root / "reuse.json").write_text(json.dumps(reuse), encoding="utf-8")
    assert reuse_run(mod, root / "layers.json", root / "reuse.json", root) == 1
    assert "Awards API does not list what it already publishes" in capsys.readouterr().out


def test_reuse_raw_listed_in_two_form_shorthand_passes(tmp_path, capsys):
    """the manifests' "`x.pdf` / `.txt`" shorthand lists x.txt (as in newberry-directed-payment-2026-11-29/SOURCES.md);
    negative: a .txt never named on that line still fails"""
    mod = load()
    root = write_good(tmp_path)
    pull = root / "raw/pull-2026-12"
    (pull / "fs_2025.txt").write_text("text", encoding="utf-8")
    md = pull / "SOURCES.md"
    reuse = json.loads((root / "reuse.json").read_text(encoding="utf-8"))
    reuse["layers"]["money"]["sources"][0]["raw"] = "raw/pull-2026-12/fs_2025.txt"
    (root / "reuse.json").write_text(json.dumps(reuse), encoding="utf-8")
    md.write_text("| `fs_2025.pdf` / `.txt` | https://data.example.gov/a | statements |\n", encoding="utf-8")
    assert reuse_run(mod, root / "layers.json", root / "reuse.json", root) == 0
    md.write_text("| `fs_2025.pdf` | https://data.example.gov/a | statements |\n| `.txt` copies of the rest |\n",
                  encoding="utf-8")
    assert reuse_run(mod, root / "layers.json", root / "reuse.json", root) == 1
    assert "does not list the raw file fs_2025.txt" in capsys.readouterr().out


def test_reuse_missing_sources_md_fails(tmp_path, capsys):
    mod = load()
    root = write_good(tmp_path)
    (root / "raw/pull-2026-12" / "SOURCES.md").rename(root / "moved.md")
    assert reuse_run(mod, root / "layers.json", root / "reuse.json", root) == 1
    assert "no SOURCES.md beside its raw copy" in capsys.readouterr().out


def test_unregistered_card_fails(tmp_path, capsys):
    mod = load()
    page = page_dir(tmp_path)
    assert run(mod, page, [entry(card="college")]) == 1
    assert "card college" in capsys.readouterr().out
