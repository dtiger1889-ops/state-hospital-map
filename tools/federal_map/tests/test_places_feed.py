"""feeds/places.py: the gazetteer manifest is written even when its raw folder does not exist yet."""
import hashlib
import json
import sys
from pathlib import Path

FM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FM / "feeds"))
sys.path.insert(0, str(FM.parents[0]))
import places as P  # noqa: E402


def fake_bulk(tmp_path):
    bulk = tmp_path / "bulk"
    bulk.mkdir()
    for k in P.KINDS:
        (bulk / f"2026_Gaz_{k}_national.zip").write_bytes(f"zip {k}".encode())
    return bulk


def test_manifest_makes_its_raw_folder_and_hashes_each_zip(tmp_path):
    raw = tmp_path / "raw" / "not" / "made" / "yet"  # does not exist
    P.manifest(raw, fake_bulk(tmp_path))
    rows = json.loads((raw / "gazetteer_manifest.json").read_text(encoding="utf-8"))
    assert [r["url"] for r in rows] == [P.URL.format(k) for k in P.KINDS]
    assert rows[0]["sha256"] == hashlib.sha256(b"zip place").hexdigest() and rows[0]["bytes"] == len(b"zip place")


def test_an_existing_manifest_is_left_alone(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "gazetteer_manifest.json").write_text("[]", encoding="utf-8")
    P.manifest(raw, tmp_path / "no-bulk-folder")  # would raise if it tried to hash the missing zips
    assert (raw / "gazetteer_manifest.json").read_text(encoding="utf-8") == "[]"
