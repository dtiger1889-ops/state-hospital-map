"""A saved raw pull is read-only evidence: a rerun reads it and never downloads over it."""
import importlib.util
from pathlib import Path

FEED = Path(__file__).resolve().parents[1] / "feeds" / "boundaries.py"


def load_module():
    spec = importlib.util.spec_from_file_location("boundaries", FEED)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_saved_raw_is_read_not_refetched(tmp_path):
    mod = load_module()
    mod.RAW = tmp_path
    saved = tmp_path / "x.geojson"
    saved.write_bytes(b'{"features": []}')

    def must_not_fetch(path, where):
        raise AssertionError("fetched over a saved raw file")

    url, body, fetched = mod.load_raw("x.geojson", "S/MapServer/1", "STATE='45'", fetcher=must_not_fetch)
    assert body == b'{"features": []}'
    assert fetched is False
    assert saved.read_bytes() == b'{"features": []}'
    assert "STATE" in url


def test_missing_raw_is_fetched_and_saved(tmp_path):
    mod = load_module()
    mod.RAW = tmp_path
    url, body, fetched = mod.load_raw("y.geojson", "S/MapServer/1", "STATE='45'",
                                      fetcher=lambda p, w: ("u", b"new"))
    assert fetched is True
    assert (tmp_path / "y.geojson").read_bytes() == b"new"
