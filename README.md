# State hospital map

A map of every hospital emergency room in a US state, how far each neighborhood is from one, and what happens if hospitals close. This repo holds the code that built the South Carolina map. It is meant for developers who use AI coding agents and want to build the same map for their own state.

![The South Carolina hospital map on a phone and a desktop](assets/preview.png)

The map shows every hospital with a public emergency room, sized by how many people rely on it, plus emergency rooms just across the state line that are someone's nearest. The shading is the drive from each neighborhood (census tract) to its nearest emergency room door, traced along the roads in 3-minute steps, green near and dark red far. Typing an address or tapping the map gives the nearest and second-nearest emergency rooms by car, without traffic.

Tapping a hospital opens its card with beds, how full it ran, trauma level, and its congressional district and county. A "What if hospitals closed?" panel closes one hospital, or a group named by a scenario (a 2025 federal law's Medicaid payment limits, a published list of at-risk rural hospitals), and shows where those neighborhoods would drive instead and how much longer. The working example is the [live South Carolina map](https://mackforge.dev/sc/).

## Build it for your state

The repo includes `lessons/map-building-playbook.md`, which records every mistake made building the South Carolina map, the rule each one produced, the check that proves it, and in section 8, the list of pieces to swap for another state. Give your AI coding agent the prompt below. Replace `<STATE>` with your state's name before pasting.

```text
Build a hospital emergency room access map for <STATE> using this repo,
like the South Carolina map at https://mackforge.dev/sc/.

First read lessons/map-building-playbook.md in full, then work through
section 8's swap list in order. Start with the hospital master table the
loader reads (README, Limits), since most feeds read it. Read each feed's docstring for its inputs
and outputs before running it. Save every download in raw/ with its
manifest and never download the same file twice. Respect each public
server's usage terms (one request a second, a user agent naming the
application).

Get the hospital list from both CMS and the state's own licensed-facility
list and check the count against the state's own published number. Cite
the agency that owns each fact, never Wikipedia. Every layer gets truth
tests against an answer key from outside the code, with a negative case.

Check the page at 384 x 832 (a phone) and at desktop width and look at
the screenshots. Run the tests after each step. Do not publish, push or
deploy anything without asking me first. Report what you changed and
anything you had to guess.
```

The agent does the work itself: it reads the code and the lessons, runs the feeds, edits the config and writes tests. No skill or plugin is shipped or needed. It needs to read and write files in the repo, run Python and Node, and reach the public data servers the feeds call. The South Carolina map was built with Claude Code. Other agents with the same abilities should work but have not been tried. The work costs your agent's tokens, and the feeds download public data only.

## What changes for each state

Section 8 of `lessons/map-building-playbook.md` is the one full list. It starts with `tools/federal_map/config/state.json`, where the state's name, FIPS code, neighbors, population and bounds are set, and goes on to the inputs no script fetches (`inputs/README.md`), the hand-written scenarios, trauma list, map settings and page copy, and the South Carolina only configs to empty or replace.

The South Carolina answer-key tests, test fixtures and probe addresses are not fixed values. Replace them with your state's own, checked against sources outside the code.

## Run it

Requirements: Python 3.11 or newer and Node.js 20 or newer.

```sh
pip install -r requirements.txt
```

The Python dependencies include shapely, numpy, and scipy for the road model. The browser probe also needs camoufox.

Saved downloads go to `raw/` and large ones to `bulk/` at the repo root, both git-ignored. To put them elsewhere, set `MAP_RAW_DIR` and `MAP_BULK_DIR`, or write `tools/sc_data/local_paths.json` as `{"raw_root": "...", "bulk": "...", "site_dir": "..."}` (the format is in `tools/sc_data/paths.py`).

Run the feeds in this order. Each script's docstring names what it reads and writes.

```sh
python -I tools/federal_map/feeds/boundaries.py
python -I tools/federal_map/feeds/pull_access.py
python -I tools/federal_map/feeds/pull_door_times.py
python -I tools/federal_map/feeds/access.py
python -I tools/federal_map/feeds/hospitals.py
python -I tools/federal_map/feeds/areas.py
python -I tools/federal_map/feeds/inside_points.py
python -I tools/federal_map/feeds/pull_isochrones.py
python -I tools/federal_map/feeds/zones.py
python -I tools/federal_map/feeds/pull_roads.py
python -I tools/federal_map/feeds/roads.py --draw
python -I tools/federal_map/feeds/check_times.py
python -I tools/federal_map/feeds/shading_check.py
python -I tools/federal_map/feeds/ranked.py
python -I tools/federal_map/feeds/scenarios.py
python -I tools/federal_map/feeds/places.py
```

`scenarios.py` also writes `page/data/whatif_empty.geojson`, an empty map layer that three what-if layers and `whatif.js` load; no other script makes it, and the page's data folder is not in this repo, so a build without that step fails the layer check. `pull_roads.py` saves the main roads from OpenStreetMap, and `roads.py --draw` runs the road model over them and writes the shading file (`drive_zones.geojson`). The live South Carolina map's shading comes from this pair. `pull_isochrones.py` and `zones.py` are an earlier route to the same file, so use one pair or the other. `check_times.py` compares ten random neighborhoods against a second router and sets whether times show as minutes or bands. `shading_check.py` prints counts and the first problems it finds in the drawn shading, so read its line before you trust the shading.

Check the layers:

```sh
python -I tools/federal_map/check_layers.py
python -I tools/federal_map/check_layers.py --reuse
```

Run the tests:

```sh
cd tools
python -I -m pytest -q federal_map/tests sc_data/tests
```

```sh
node --test tools/federal_map/tests/js/test_logic.mjs
```

Tests that read the built map data or the raw downloads skip until the feeds have run, and each skip says which file it waits for.

Preview the map locally:

```sh
python -m http.server 8801 --bind 127.0.0.1 --directory tools/federal_map/page
```

Then open `http://127.0.0.1:8801/` in a browser.

The browser probe (optional, needs camoufox):

```sh
python -I tools/federal_map/probe_map.py <output folder> --base http://127.0.0.1:8801/
```

Build a public copy:

```sh
python -I tools/federal_map/build_site.py --target site --no-copy
```

This writes `tools/federal_map/build/site/`. It refuses to build if any built file holds a local path, a home-network address, or a pointer to a development file. The site header and share menu are the ones from mackforge.dev (`tools/sc_data/site_nav/`), so swap them for your own site's.

The link preview picture, `tools/federal_map/site/preview.png`, is a screenshot of the South Carolina map and the build copies it to `<state folder>/assets/preview.png`. For your state, remake it before you build: serve the page (`python -m http.server 8803 --bind 127.0.0.1 --directory tools/federal_map/page`), then run `python -I tools/federal_map/make_site_preview.py` (needs the `camoufox` package; it writes a 1200 by 630 image of the map). Or go without a picture: delete `site/preview.png` and also delete the `og:image`, `og:image:width`, `og:image:height` and `twitter:image` lines in `site/head.html` (and set `twitter:card` to `summary`). Deleting the file alone leaves those tags pointing at South Carolina's picture.

The site icon is optional. Without `tools/sc_data/icon/sc-palmetto.svg` (or `--icon <your.svg>`) the build still runs and prints how to supply one. With no `--site-dir` and no `site_dir` in `local_paths.json` it only builds, and you copy `build/site/` to your host yourself.

## Limits

- No South Carolina data ships in the repo. A fresh clone has no map data to show until the feeds run.
- Drive times are by car without traffic, from public routers (OSRM and Valhalla servers run by FOSSGIS). The map shows them in bands where single-minute figures are not proven.
- The hospital master table the loader reads (`raw/sc-hospitals-2026-11-15/sc_hospitals_master.csv`, one row per Medicare hospital, read by `tools/sc_data/hospitals.py`) was assembled from CMS and state files in a research step that is not part of this repo. `inputs/README.md` lists its columns and `inputs/hospital_master_template.csv` is its header row. Your agent builds that table for your state first, along with the other inputs that page covers.
- The folder names under `raw/` still carry their South Carolina names and dates. They are just folder names, set in `tools/sc_data/paths.py` and the feeds.

Questions and problems go to this repo's GitHub Issues.

## Credit

Inspired by Andrej Karpathy's [usaciv map of the United States](https://x.com/karpathy/status/2125779541952246039) and the versions other people then built for their own countries.

## License

MIT. See [LICENSE](LICENSE).
