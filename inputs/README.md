# Inputs no script fetches

Most of what the map needs is pulled by the scripts in `tools/federal_map/feeds/`. A few inputs are not, because they come from a state's own sources or from a long spreadsheet job. This page lists each one, what it must contain and where South Carolina's came from, so your agent can make the same file for your state.

All of them live in the raw folders named in `tools/sc_data/paths.py`. By default that is `raw/` at the repo root. The state itself (code, neighbors, population, bounds) is set in `tools/federal_map/config/state.json`.

## The hospital master CSV

One row per hospital, saved as `raw/sc-hospitals-2026-11-15/sc_hospitals_master.csv` (the folder name is in `paths.py`, rename it for your state). `hospital_master_template.csv` next to this page is the header row to start from. `tools/sc_data/hospitals.py` reads it and stops on a repeated or malformed Medicare number.

A blank cell means "not known". Numbers are plain numbers with no commas or dollar signs. Dates are `YYYY-MM-DD`.

Columns the map cannot do without:

| Column | What it holds |
|---|---|
| `ccn` | The six character Medicare certification number. The first two digits are the state's code (42 for South Carolina, set as `ccn_prefix` in state.json). Must be unique. |
| `name` | The hospital's name. |
| `latitude`, `longitude` | Decimal degrees. A hospital with a blank here is listed as not drawn and left off the map. |
| `facility_type` | Free text, but three kinds are treated specially: `Short-term acute care` and `Critical access` count as general hospitals, `Psychiatric` is counted separately, and anything starting with `Federal` is a federal hospital. |
| `emergency_services` | `Yes` or `No`, from CMS Care Compare's Hospital General Information. This decides which hospitals get an emergency room dot. |

Columns that fill in the hospital card and the money line. All can be blank, and a blank leaves that line off the card:

| Column | Allowed values or meaning |
|---|---|
| `city`, `county`, `county_fips`, `zip`, `street_address` | Text. `county_fips` is the five digit code. |
| `coord_source` | Text saying where the coordinates came from. |
| `ownership_category` | `for-profit`, `government`, `nonprofit`, or `nonprofit or government`. |
| `health_system_ahrq_2023` | The health system name from the AHRQ hospital linkage file. Used to group hospitals in the what-if view. |
| `dph_license_number` | The state license number of the campus, matching `LICENSE_NBR` in the licensed hospital layer below. |
| `beds_pos_certified` | Whole number, from the CMS Provider of Services file. |
| `county_nonmetro`, `forhp_rural_approx`, `sole_community_hospital`, `medicare_dependent_hospital_fy2025`, `rural_referral_center` | `yes` or `no`. |
| `critical_access` | `no`, or text starting with `yes`. |
| `ruca_2020_tract` | The 11 digit census tract the hospital stands in. |
| `fy_begin`, `fy_end`, `prior_fy_end` | The fiscal year of the latest cost report, and the year end of the one before it. |
| `net_patient_revenue`, `total_other_income`, `net_income` | Whole dollars from the latest cost report. A blank `net_patient_revenue` means the hospital has no cost report on the map. |
| `operating_margin`, `total_margin`, `medicare_days_share`, `medicaid_days_share` | Fractions, for example `0.0415`. |
| `negative_operating_margin_both_years`, `negative_net_income_both_years` | `yes` or `no`. A blank here with a filled `prior_fy_end` stops the build. |
| `src_finances` | Text containing `rpt_rec_num <number>`, the cost report record the money came from. |

Any other columns you add are passed through untouched. South Carolina's file has about 70 columns because the research behind it kept every source's fields.

## The licensed hospital layer

`feeds/er_campuses.py` decides which licensed hospital campuses run an emergency room. It reads the state's own list of licensed hospitals, saved whole as `scdph_licensed_hospitals_arcgis.json` in the hospital raw folder. South Carolina's comes from an ArcGIS feature layer (the address is `DPH_URL` in that file), queried with `where=1=1`, `outFields=*`, `outSR=4326` and `f=json`, so the points come back as longitude and latitude.

Your state needs an equivalent list: one row per licensed campus, with a point. Open `DPH_FIELDS` at the top of `er_campuses.py` and point each entry at your layer's field name:

| Key in DPH_FIELDS | What it is | South Carolina's field |
|---|---|---|
| `license` | The unique license number | `LICENSE_NBR` |
| `name` | The campus name | `LF_NAME` |
| `street`, `city`, `county` | Street address, town and county | `LF_STREET_ADDR1`, `LF_STREET_CITY`, `LF_STREET_COUNTY` |
| `general_beds` | General (not only psychiatric or rehabilitation) beds, a number | `HSP_NBR_GENERAL_BEDS` |
| `trauma` | `Y` when the state names the campus a trauma center | `HSP_TRAUMA_CENTER_IND` |
| `licensee` | The licensee's name | `LE_NAME` |

The point is taken from each feature's geometry, not from any X and Y attributes, because a layer's typed in coordinates can be in the wrong units. If your state has no such layer, build the same JSON shape yourself from a hospital list with coordinates, or change `read_dph()` to read your format. The rest of the file only needs the dictionaries `read_dph()` returns.

## The census tract of each licensed point

`feeds/er_campuses.py` reads `census_tract_lookup_scdph_points.json` from the hospital raw folder. Nothing in this repo makes it. It is one Census Geocoder answer per licensed point, saved whole, in one JSON object keyed by license number:

```
{"HTL-0015": {"result": {"geographies": {"Census Tracts": [{"GEOID": "45..."}]}}}, ...}
```

Each answer comes from one request, with the point's longitude as `x` and latitude as `y`:

```
https://geocoding.geo.census.gov/geocoder/geographies/coordinates?x=<lon>&y=<lat>&benchmark=Public_AR_Current&vintage=Census2020_Current&layers=Census%20Tracts&format=json
```

This looks up the tract a point lies in. It does not geocode an address. Wait a fraction of a second between requests, save failures as `{"error": "..."}`, and rerun for the points that failed. The build stops on any campus left without a tract.

## The OpenStreetMap emergency room tags

`feeds/er_campuses.py` also reads an Overpass answer, saved as `er-campuses-2026-11-29/osm_overpass_sc_hospitals_emergency.json` under the raw root. `er_campuses.osm_query()` returns the query. Send it once by POST to `https://overpass-api.de/api/interpreter` as the form field `data`, with a User-Agent that names your project, and save the reply as it comes back.

## Cost report beds

`feeds/beds.py` reads `cms_hospital_cost_report_<year>_<postal code>.json` files from the hospital raw folder, one per fiscal year. Each is a JSON list holding your state's rows of CMS's Hospital Provider Cost Report table (https://data.cms.gov/provider-compliance/cost-reports/hospital-provider-cost-report), with the columns `Provider CCN`, `Fiscal Year End Date`, `Number of Beds`, `Total Bed Days Available` and `Total Days (V + XVIII + XIX + Unknown)`. When no file matches, the script prints a message and the hospital file simply shows no beds line.

## hospital_amounts.csv

`feeds/scenarios.py` joins each hospital to the Medicaid supplemental and disproportionate share payments it reported, from `hospital_amounts.csv` in the funding raw folder. No script here makes it. When the file is absent, the script prints `SKIP`, marks no hospital as compared, and the what-if scenarios that depend on the comparison show nothing to compare.

One row per hospital with a cost report. The columns the scenarios read:

| Column | What it holds |
|---|---|
| `ccn` | The Medicare number, matching the master CSV. |
| `fy_end` | The fiscal year end of the report, which must equal the master CSV's `fy_end` for the hospital to count as compared. |
| `medicaid_s10_line5` | Whole dollars. Worksheet S-10, line 5 of the hospital's cost report: the total Medicaid disproportionate share or supplemental payments it received. The worksheet is `S100001` for fiscal years starting on or after 2022-10-01 and `S100000` before that. A negative amount is kept as reported. |

The source is the CMS Hospital Provider Cost Report numeric files, which hold every worksheet line as its own row.

## The research source table

`feeds/hospitals.py` copies some rows of a table of sources into the page's Sources and method list. The table is a Markdown file called `SOURCES.md` in the hospital raw folder, the one that holds the hospital master CSV. Nothing here makes it, and the map builds without it: when it is absent the script prints `SKIP`, adds none of those rows, and still writes `page/data/sources.json` with the rest.

Each row of the table has six cells:

```
| # | Title | Publisher | URL | Data year | Fields taken |
| 2 | Hospital General Information | CMS Care Compare | https://data.cms.gov/provider-data/dataset/xubh-q36u (filter state = SC) | Released 2026-11-12 | name, address, county |
```

Only the rows numbered 1, 2, 5, 7, 8 and 10 are read, and they mean the same things as in South Carolina's table: 1 the CMS cost report, 2 CMS Hospital General Information, 5 the CMS Provider of Services file, 7 the CMS inpatient payment rule impact file, 8 the critical access hospital list, 10 the state's licensed facility list. The first web address in the URL cell becomes the link. The page's "Used for" words come from `RESEARCH_USED_FOR` in `hospitals.py`, so the sixth cell is not shown for those numbers. If your table is numbered differently, change `want` in `research_rows()` and the keys of `RESEARCH_USED_FOR` together.

## The state's own source names and links

`config/state_sources.json` holds the source names and web addresses that belong to one state: the state's licensed hospital list (named on the card of a campus that shares another hospital's Medicare number), the row for the state's trauma center list, and the laws, rules and papers behind the what-if scenarios. Replace each entry with your state's own. Set `trauma_list` to `{}` when your state publishes no trauma list.

## The trauma center list

`feeds/trauma.py` reads the state's published list of trauma centers, saved as the web page itself, `dph_sc_trauma_system.html` (the name is `TRAUMA_HTML` in the script, the address `TRAUMA_URL`), in the `trauma-levels-2026-11-29` folder under the raw root. Save your state's page whole, as it came back.

The reader takes every `h2` or `h3` heading that reads like `Adult Level I Trauma Center`, `Adult Level III Trauma Centers` or `Pediatric Level II Trauma Centers` (adult or pediatric, level I to IV, singular or plural; the pattern is `HEADING` in `trauma.py`), and every `li` item after it as one hospital at that level. A region in brackets at the end of an item, such as `(Upstate Region)`, is dropped. It stops when no heading matches, when a heading has no hospitals under it, or when one hospital is listed twice at the same age group.

If your state's page words these differently (a table, a PDF, other headings), change `HEADING` and `_ListParser` in `trauma.py` so `read_list()` still returns `{hospital name: {"adult": level or None, "pediatric": level or None}}`, or write that file by hand from the state's list. `config/trauma_crosswalk.json` then says which licensed campus each listed name means (names only, never levels).

If no trauma list is saved at all, `hospitals.py` prints `SKIP` and no hospital shows a trauma level. The page reads that from the built data (no hospital has a level), so it also shows no trauma line, no trauma source and no trauma paragraph in the Sources panel, with no edit to `page/config/explainers.json`. Do set `trauma_list` to `{}` in `config/state_sources.json` so the Sources list names no trauma list either. A saved list the reader cannot parse is a hard stop, so a changed page never passes unnoticed.

## Scenarios and the other hand written files

These are written by hand for the state and are listed in section 8 of `lessons/map-building-playbook.md`: `config/scenarios_src.json`, `config/er_overrides.json`, `config/display_names.json`, `config/trauma_crosswalk.json`, `config/state_sources.json` and `config/reuse.json`.
