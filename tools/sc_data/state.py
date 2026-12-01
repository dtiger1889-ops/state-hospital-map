"""The state the map is built for, read from tools/federal_map/config/state.json.

Every feed that used to hard-code South Carolina reads it here: the FIPS code and postal abbreviation, the
neighbor states whose border emergency rooms count, the 2020 population and the published comparison figure, and the
latitude the area and distance constants come from. Replace the values in state.json to build another state.
"""
import json
import math
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "federal_map" / "config" / "state.json"
_STATE = json.loads(PATH.read_text(encoding="utf-8"))

NAME = _STATE["name"]
DEMONYM = _STATE["demonym"]  # the people, plural: "in 10 South Carolinians"; the page's card text uses it
POSTAL = _STATE["postal"]
FIPS = _STATE["fips"]
NEIGHBORS = tuple(n["postal"] for n in _STATE["neighbors"])
NEIGHBOR_NAMES = {n["postal"]: n["name"] for n in _STATE["neighbors"]}
POPULATION = _STATE["population"]
PUBLISHED_OVER_30 = _STATE.get("published_over_30_minutes")
ZIP_PREFIXES = tuple(_STATE["zip_prefixes"])
CCN_PREFIX = _STATE["ccn_prefix"]  # the first two digits of a Medicare number name the state
BOUNDS = _STATE["bounds"]
ROAD_BBOX = (_STATE["road_bbox"]["south"], _STATE["road_bbox"]["west"],
             _STATE["road_bbox"]["north"], _STATE["road_bbox"]["east"])  # south, west, north, east
OVERPASS_AREA = _STATE["overpass_area"]
LOWER = POSTAL.lower()

# saved-file names that carry the state's code
CENPOP_NAME = f"CenPop2020_Mean_TR{FIPS}.txt"
CENPOP_URL = "https://www2.census.gov/geo/docs/reference/cenpop2020/tract/" + CENPOP_NAME
CUT_NAME = f"opentimes_cut_{LOWER}_tract_to_er_tract.csv"

# the middle latitude of the state's box: the area and distance scale constants use it
MID_LAT = (BOUNDS["south"] + BOUNDS["north"]) / 2
KM_PER_DEG_LAT = 111.32
KM_PER_DEG_LON = KM_PER_DEG_LAT * math.cos(math.radians(MID_LAT))
KM2_PER_DEG2 = KM_PER_DEG_LAT * KM_PER_DEG_LON
