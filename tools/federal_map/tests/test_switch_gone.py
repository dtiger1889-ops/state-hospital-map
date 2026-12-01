"""The next-closest drive switch is gone from the map (ba91541): no text a visitor reads, and no source row that the
page lists, still says the shading shows the drive to the next closest emergency room (session gaps audit finding 2).
The address card's own "If it closed, your next closest" line comes from the door routes, not the shading, so only
the shading's own source row and the layer list are checked here."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FM = ROOT / "tools" / "federal_map"
PAGE = FM / "page"
sys.path.insert(0, str(FM / "feeds"))

OLD = ("next closest one", "if the nearest one closed", "second-nearest", "second nearest")


def stale(text):
    t = text.lower()
    return [w for w in OLD if w in t]


def shading_rows(rows):
    return [r for r in rows if r["used_for"].startswith("the shading")]


def test_page_source_list_shading_row_names_no_second_drive():
    rows = shading_rows(json.loads((PAGE / "data" / "sources.json").read_text(encoding="utf-8")))
    assert rows, "the shading's source row is missing from sources.json"
    for r in rows:
        assert stale(r["used_for"]) == [], r["used_for"]


def test_builder_writes_the_same_shading_row():
    import hospitals
    rows = shading_rows(hospitals.read_sources())
    assert rows
    for r in rows:
        assert stale(r["used_for"]) == [], r["used_for"]


def test_negative_the_old_wording_is_caught():
    old = ("the shading: shortest paths along the main roads from every emergency room at OSRM's car speeds, the "
           "drive to the nearest one (and to the next closest one) in 3-minute steps, by car, without traffic")
    assert stale(old) == ["next closest one"]
    assert stale('the "If the nearest one closed" switch') == ["if the nearest one closed"]
