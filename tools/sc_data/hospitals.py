"""The one hospital loader for the map and the funding chart.

    PY tools/sc_data/hospitals.py --summary [--csv <master csv>]

load() returns one dict per row of the hospital master CSV: numbers as numbers, blank as None,
plus the derived fields in DERIVED. The rural rule is location only: the FORHP approximation, a nonmetro county,
or critical access; blank for federal hospitals (any_rural below).
It stops on a repeated or malformed CCN.

The master CSV is an input no feed fetches: you build it for your state. inputs/README.md lists its columns and
their allowed values; inputs/hospital_master_template.csv is the header row to start from.
"""
import csv
import errno
import re
import sys
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parent.parent)
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from sc_data import paths  # noqa: E402

# Identifier and code columns stay text even though their values look like numbers.
TEXT_COLUMNS = {"ccn", "zip", "county_fips", "ruca_2020_tract", "ruca_2020_tract_code",
                "ruca_2020_zip_code", "rucc_2023", "ipps_provider_type_code", "dph_license_number"}
DERIVED = ("id", "any_rural", "rural_general_cah", "has_cost_report", "latest_rpt_rec_num")
GENERAL_TYPES = {"Short-term acute care", "Critical access"}
CCN_RE = re.compile(r"^[0-9]{2}[0-9A-Z]{4}$")
RPT_RE = re.compile(r"rpt_rec_num (\d+)")
INT_RE = re.compile(r"^-?\d+$")


class LoaderError(ValueError):
    pass


def _number(v):
    if INT_RE.match(v):
        return int(v)
    return float(v)


def _is_number(v):
    try:
        float(v)
        return True
    except ValueError:
        return False


def read_rows(csv_path=None):
    """The master CSV as a header list and a list of raw string dicts."""
    p = Path(csv_path) if csv_path else paths.MASTER_CSV
    if not p.is_file():
        raise FileNotFoundError(errno.ENOENT, "the hospital master CSV is missing and no feed makes it: build it from "
                                "the columns in inputs/README.md (header row: inputs/hospital_master_template.csv)", str(p))
    with open(p, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), list(reader)


def any_rural(r):
    """True when the FORHP approximation, a nonmetro county or critical access says rural; None for a federal hospital
    that none of them marks; else False."""
    rural = [r.get("forhp_rural_approx") == "yes", r.get("county_nonmetro") == "yes",
             (r.get("critical_access") or "").startswith("yes")]
    if any(rural):
        return True
    if (r.get("facility_type") or "").startswith("Federal"):
        return None
    return False


def load(csv_path=None):
    header, raw = read_rows(csv_path)
    numeric = set()
    for col in header:
        if col in TEXT_COLUMNS:
            continue
        vals = [r[col] for r in raw if r[col] != ""]
        if vals and all(_is_number(v) for v in vals):
            numeric.add(col)
    seen = set()
    out = []
    for i, r in enumerate(raw, start=2):
        ccn = r.get("ccn", "")
        if not CCN_RE.match(ccn):
            raise LoaderError(f"malformed CCN {ccn!r} on line {i}")
        if ccn in seen:
            raise LoaderError(f"repeated CCN {ccn} on line {i}")
        seen.add(ccn)
        rec = {}
        for col in header:
            v = r[col]
            rec[col] = None if v == "" else (_number(v) if col in numeric else v)
        rec["id"] = f"hospital:{ccn}"
        rec["any_rural"] = any_rural(r)
        rec["rural_general_cah"] = bool(rec["any_rural"]) and r.get("facility_type") in GENERAL_TYPES
        rec["has_cost_report"] = rec.get("net_patient_revenue") is not None
        m = RPT_RE.search(r.get("src_finances") or "")
        rec["latest_rpt_rec_num"] = int(m.group(1)) if m else None
        out.append(rec)
    return out


def by_ccn(rows=None):
    rows = load() if rows is None else rows
    return {r["ccn"]: r for r in rows}


def summary(rows):
    n = len(rows)
    rural = sum(1 for r in rows if r["any_rural"])
    gen = sum(1 for r in rows if r["rural_general_cah"])
    cr = sum(1 for r in rows if r["has_cost_report"])
    nocoord = sum(1 for r in rows if r.get("latitude") is None or r.get("longitude") is None)
    return (f"{n} hospitals; {rural} rural by location; {gen} rural general or critical access; "
            f"{cr} with cost-report revenue; {nocoord} without coordinates")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    csv_path = None
    if "--csv" in argv:
        csv_path = argv[argv.index("--csv") + 1]
    if "--summary" not in argv:
        print(__doc__)
        return 2
    try:
        rows = load(csv_path)
    except LoaderError as e:
        print(f"STOP: {e}")
        return 1
    print(summary(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
