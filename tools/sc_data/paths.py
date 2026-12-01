"""Paths shared by the map and its data feeds.

Two data roots, each set in one place:
  RAW_ROOT  saved source pulls (small files, one folder per pull, each with a manifest)
  BULK      large downloads kept outside the repo (tract shapes, road networks, drive-time tables)
Defaults are `raw/` and `bulk/` at the repo root. An optional `tools/sc_data/local_paths.json`,
{"raw_root": "<folder>", "bulk": "<folder>", "site_dir": "<folder>"} (absolute, or relative to the repo root), overrides
them; the environment variables MAP_RAW_DIR, MAP_BULK_DIR and MAP_SITE_DIR override that file. site_dir is the
static-site clone build_site.py copies into; with none set it only builds.
"""
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # the repo root
LOCAL_PATHS = HERE / "local_paths.json"


def _root(env_name, key, default):
    value = os.environ.get(env_name)
    if not value and LOCAL_PATHS.is_file():
        value = json.loads(LOCAL_PATHS.read_text(encoding="utf-8")).get(key)
    if not value:
        return default
    p = Path(value)
    return p if p.is_absolute() else ROOT / p


RAW_ROOT = _root("MAP_RAW_DIR", "raw_root", ROOT / "raw")
BULK = _root("MAP_BULK_DIR", "bulk", ROOT / "bulk")
# the static-site folder build_site.py copies the built map into; None (build only) unless set the same two ways
SITE_DIR = _root("MAP_SITE_DIR", "site_dir", None)
HOSPITAL_RAW = RAW_ROOT / "sc-hospitals-2026-11-15"
MASTER_CSV = HOSPITAL_RAW / "sc_hospitals_master.csv"
MAP_RAW = RAW_ROOT / "sc-federal-map-2026-11"
FUNDING_RAW = RAW_ROOT / "sc-hospital-funding-2026-11"
ACCESS_RAW = RAW_ROOT / "sc-hospital-access-2026-11"
OPENTIMES = BULK / "opentimes"
DATA = HERE / "data"
PLACES_JSON = DATA / "hospital_places.json"
CONFIG = HERE / "config"
CARD_FIELDS_JSON = CONFIG / "hospital_card_fields.json"
