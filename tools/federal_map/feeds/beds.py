"""Beds and how full each hospital ran, from its latest Medicare cost report.

Read from CMS's own published table, the Hospital Provider Cost Report dataset
(https://data.cms.gov/provider-compliance/cost-reports/hospital-provider-cost-report), whose South Carolina rows
are saved in raw/sc-hospitals-2026-11-15/cms_hospital_cost_report_<year>_SC.json. CMS fills its
columns from worksheet S-3 line 14, so nothing is parsed from the raw report files here:
  "Number of Beds"                           beds available for use by patients (CMS data dictionary)
  "Total Bed Days Available"                 bed days available in the year
  "Total Days (V + XVIII + XIX + Unknown)"   inpatient days
How full = inpatient days / bed days available, a yearly average. No network.
"""
import json
import sys
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
from sc_data import paths  # noqa: E402

PATTERN = "cms_hospital_cost_report_20*_SC.json"
BEDS, BED_DAYS, DAYS = "Number of Beds", "Total Bed Days Available", "Total Days (V + XVIII + XIX + Unknown)"


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def occupancy(s3):
    """(beds, occupancy_avg) for one report's numbers; occupancy is None when bed days are 0 or missing."""
    if not s3:
        return None, None
    beds = s3.get("beds")
    days, inpatient = s3.get("bed_days"), s3.get("inpatient_days")
    occ = round(inpatient / days, 4) if days and inpatient is not None else None
    return (int(round(beds)) if beds else None), occ


def read_public(files):
    """{(ccn, fiscal year end as YYYY-MM-DD): {beds, bed_days, inpatient_days}} from the CMS table files."""
    out = {}
    for path in files:
        for r in json.loads(Path(path).read_text(encoding="utf-8")):
            out[(r["Provider CCN"], r.get("Fiscal Year End Date"))] = {
                "beds": _num(r.get(BEDS)), "bed_days": _num(r.get(BED_DAYS)), "inpatient_days": _num(r.get(DAYS))}
    return out


def for_rows(rows, files=None):
    """{ccn: (beds, occupancy_avg)} for loader rows, matched on hospital and fiscal year end; a hospital whose year
    is not in the CMS table is left out (the hospital file then shows no beds line)."""
    files = files if files is not None else sorted(paths.HOSPITAL_RAW.glob(PATTERN))
    table = read_public(files)
    return {r["ccn"]: occupancy(table[(r["ccn"], r.get("fy_end"))]) for r in rows
            if (r["ccn"], r.get("fy_end")) in table}
