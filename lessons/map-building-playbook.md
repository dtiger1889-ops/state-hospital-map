# Map building playbook: what worked, what broke, and how to check it

Read this before you build this map for another state or add a new kind of layer. Every rule here came from a real
mistake made while building the South Carolina hospital map between 2026-11-28 and 2026-11-30. Each one gives the
rule, what went wrong, and the check that proves the rule still holds. Section 8 is the list of pieces you swap for a
new state.

## 1. Before building anything

1. Link to the maps that already exist and build only what they don't have. The state's own revenue and fiscal
   affairs office (rfa.sc.gov in South Carolina) already publishes detailed maps, so this one points to them instead
   of rebuilding them. Every layer names its maintained public source in `tools/federal_map/config/reuse.json`, and
   `check_layers.py --reuse` fails a layer that has none.
   Linking to them does not mean keeping the link list open on screen. A reviewer read the note that way and the list
   opened expanded on every visit, which was rejected on sight. It is now a closed section, "Related maps and
   sources". Read a note for what it asks, not for the most literal rule you can pull out of it.
2. Never cut or narrow something the person you are building for asked for unless they say so in their own words.
   The first plan dropped the drive-time shading because of a model's reading of a different note, and it had to be
   rebuilt. Keep their requests in one list and mark a cut only with their words beside it.
3. Settled facts are not researched again. Who won an election, who represents a district and a hospital's address
   have well-known answers. Use the answer and cite a proper source once. Checking the 2026 House winners across
   several searches and page fetches was wasted work that had to be stopped.
4. Cite the authority that owns the fact, never Wikipedia, on anything public. Elections come from the state election
   commission's certified results, hospitals from CMS and the state health department, and districts from the Census
   Bureau. The district card first shipped citing Wikipedia and then cited an index page nobody had read. It now links
   the election commission's own results page, and a test in `tools/federal_map/tests/js/test_logic.mjs` fails any
   Wikipedia source.
   Before searching the web, look in what you have already saved. The commission's results page had been saved weeks
   earlier and was missed both times.
5. Make each new request its own small change. Piling new work onto a change already in progress mixed unrelated
   edits together and made each one harder to check.

## 2. Data truth

1. Compare against answers from outside your own code. The first version had about 180 checks, and only 4 of them
   compared the map with a real-world answer, so it told people wrong things. Every layer needs truth tests with an
   outside answer key, a statewide or random sample, and a negative case that a broken method fails.
2. Get the full list of facilities from the licensing authority, not from one federal file. Ten 24-hour emergency
   rooms were missing at first, and Orangeburg County was told its nearest emergency room was 50 minutes away. Use the
   CMS list plus the state's licensed list, and check the count against the state's own published number.
3. Say what a category includes, and check that the words match the data. Freestanding emergency rooms were left out
   while the page still said "emergency room" without saying so.
4. A dataset's "location" for an area may be a population average, not a point inside the area. 17 of South
   Carolina's 1,323 census tract population centers lie outside their own tract. Anything drawn "in" an area, such as
   the start of a line or a label, uses a point guaranteed to be inside it: shapely's `representative_point()`, in
   `tools/federal_map/feeds/inside_points.py`, which checks every point. A group's weighted middle can fall between its
   areas too, so it snaps to the nearest member. Dashed lines once started over no outlined neighborhood at all.
5. Show only the precision the data has. Drive times were off by up to 22 minutes in places, so the page shows bands
   ("under 10 minutes") unless single-minute figures are proven, and every time says "by car, without traffic".

## 3. Drive times and geometry

1. Route to the hospital's real door, not to the middle of the census tract it stands in. Tract-center to
   tract-center times (OpenTimes) put every hospital's own tract at 0 minutes and ignored lakes with no bridge. Times
   now come from a road router to each emergency room's geocoded location. A missing times file stops the build, and
   it never falls back to tract centers.
2. Shade by real areas (tract shapes), never a grid, a raster or a heat map blob.
3. Public routers have usage terms, so batch the requests, cache them and keep the raw replies in `raw/`. Don't
   multiply router pairs without need. Routing 16 doors per tract was considered and rejected for this reason.
4. Rebuilt drive-time zones drift a little on each run. Keep the committed file, and let a rebuild replace it only
   after it passes the barrier test.

## 4. Phone first (tested at 384 x 832 CSS pixels, a large phone)

1. Every tap target is at least 44 px, and small map dots get a finger's reach. A dot is 12 to 24 px, and a tap once
   tested only the exact pixel, so a near miss ran the drive-time lookup instead of opening the hospital. On a phone
   (a coarse pointer) a tap within 22 px of a dot's center opens it, and so does its label. Mouse clicks stay exact
   (`HM.pickNearest`, `scHitAt`, and the probe's `--taps` checks, which include the reach-0 negative).
2. Use `(pointer: coarse)`, which tests the main pointer, not `(any-pointer: coarse)`, so a touchscreen laptop used
   with a mouse keeps exact clicks.
3. Never move the camera or the page on a tap unless the target is hidden. Recentering on every tapped dot jerked
   the page 73 px and collapsed the panel in one frame. Panels count as camera padding, the camera eases for 300 ms
   only when the dot is hidden, and reduced motion is honored. The probe's `--motion` check measures every frame.
4. The map keeps the screen. On a phone the key starts as a small button, and cards open short and drag up to half
   the screen. Measure the map's share of the screen at load.
5. Anything shown only in a panel that a card covers is invisible on a phone. The key hides while any card is open,
   so the dashed-line explanation also appears in the what-if card. When you add a key row, ask where a phone user
   will see it.
6. Search takes what people actually type. It assumes the state when none is typed, drops a mismatched town and
   retries, accepts a town, county or ZIP code alone, and offers "Did you mean". An ordinary home address typed
   casually was once refused. The answer key is `tools/federal_map/tests/fixtures/casual_addresses.json`.

## 5. Keys, labels and words

1. Every mark on the map is in the key, drawn the way the map draws it, with the same color, size, ring and dash.
   The dashed route lines first shipped with no explanation.
2. Key rows go inside the section's `.legend` element, or the CSS does not lay out the mark beside its words. The
   "Closed in this what-if" row rendered without its dot for this reason. Look at the rendered key, not at the text in
   the page's DOM.
3. Use plain words a stranger understands, and no "X, not Y" constructions. "A what-if, not a forecast" read as
   filler and was cut. Check every word on the page for this.
4. Headings must not undersell or mislead. "More detailed maps" read as "other maps are better than this one", "All
   your districts" is not something people say, and link text names where the link goes ("More information on your
   voting district").
5. Name the generic office, not one person's office, unless the map is about that person: "a congressional office".
   Name the actual representative ("Your U.S. representative from January 3, 2027: ...") instead of linking to a
   "find your representative" page.
6. A closed or what-if hospital changes color only, never size, because size already means "people who rely on it".
7. Anything true of one state is a value in a config file or the STATE block, never a word in the code: the state's
   people ("South Carolinians"), its neighbor states, its source names, its site address. A one-seat state's district
   is 00 (the page reads it as the at-large seat), and a state name's first two letters are not its postal code
   (Georgia is GA). `tests/js/test_logic.mjs` runs `logic.js` with a Delaware STATE block to check this.
8. A switch that says "empty it and it stays off" is tested at every place it is read, with the empty case and the
   South Carolina case: the funding chart (`sankey`), the voting-district link (`district_lookup`), the trauma list
   (no trauma line, source or Sources row without one) and the link preview picture.

## 6. Testing and the probe (`tools/federal_map/probe_map.py`)

1. Every check has a negative case that the old, broken behavior fails. For taps, a reach of 0 must fall through to
   the lookup.
2. Camoufox randomizes its browser fingerprint per page and sometimes reports a touch screen at 1440 px wide, so a
   desktop check reopens the page until it reports a mouse.
3. Labels fade in and shift after the map settles. A spot that looked clear can gain a label, so test a small box
   (6 px each way), not one pixel, or hide the label layer while testing something else.
4. After any check that opens a card or runs a lookup, the camera may have moved. Restore it or recompute screen
   positions before the next tap.
5. A live site with its own header bar leaves the map shorter than on localhost, so run the key checks against the
   live address after publishing.
6. Look at the rendered page (a screenshot) for anything visual. The text being present in the DOM proved nothing for
   the missing key dot.

## 7. Publishing

1. Build the public copy with `python -I tools/federal_map/build_site.py --target site`. Its scan refuses local paths,
   home-network addresses and dev-file names, even in code comments, so a comment names the data file, not the script.
2. Commit every built file the site needs. A hold on one page's files outlived the reason for it and left the site
   behind. A hold ends when the thing it held is already public.
3. When a publish scan flags a public name (a hospital or a town, say), allow that exact text in the scan and publish
   in the same run, rather than leaving the publish blocked.
4. After a push, wait until the live files carry the change, then probe the live address. Visitors who already have
   the page open keep the old version until they reload.

## 8. Taking this to another state or another kind of map

This is the one full swap list, and the README points here. Work through it in order. Everything not named is generic
and driven by config (`config/layers.json` lists the layers, and `app.js` names none of them). Paths are under
`tools/federal_map/` unless they start with `tools/` or `inputs/`.

The state's own values:
1. `config/state.json`: the state's name, `demonym` (its people, plural: "7 in 10 South Carolinians"), postal code, FIPS code, neighbor states, 2020 population, the published
   over 30 minute figure (or null when there is none), ZIP prefixes, the two digit Medicare number prefix, the
   state's bounding box, the road query box with its margin, and the Overpass area code. Every feed reads it through
   `tools/sc_data/state.py`, and the latitude behind the area and distance constants is the middle of its bounds.
2. The STATE block at the top of `page/logic.js` is the page's copy of the same values. Edit both. A test in
   `tests/js/test_logic.mjs` fails when they differ. The page builds its address rules (the state and its neighbors by
   name and code, the state's own route word) and its card wording from the block, so nothing else in `logic.js`
   names the state.

Inputs no script fetches. `inputs/README.md` gives each one's columns and where South Carolina's came from:
3. The hospital master CSV (`inputs/hospital_master_template.csv` is its header row).
4. The licensed hospital layer, with its field names in `DPH_FIELDS` in `feeds/er_campuses.py`, the census tract of each
   licensed point, and the OpenStreetMap emergency room answer (`er_campuses.osm_query()` is the query).
5. The cost report rows for beds (`feeds/beds.py`) and `hospital_amounts.csv` (`feeds/scenarios.py`). Without the
   second, the scenarios build with nothing compared.

Pulled by the feeds from the state values:
6. Boundaries: Census TIGERweb counties and congressional districts (`feeds/boundaries.py`).
7. Facilities: the CMS list plus the state's licensed-facility list, with the count checked against the state's own
   number.
8. Border facilities in the neighbor states that are someone's nearest (`feeds/pull_access.py`). They count for drive
   times.
9. Drive times: router replies to each facility's geocoded door, cached, with the raw replies kept
   (`feeds/pull_door_times.py`). The road model for the shading is `feeds/pull_roads.py` then `feeds/roads.py --draw`,
   and `feeds/drive_model.json` holds its speeds. Its optional `posted_limit` profile falls back to South Carolina's
   speed law defaults for untagged roads, so replace those if you use it.
10. Tracts: population, population center and inside points (`feeds/inside_points.py`).
11. Address search: the page assumes the STATE block's state when none is typed, and `feeds/places.py` builds the
    state's Census Gazetteer places.

Written by hand for the state:
12. `config/scenarios_src.json`: the what-if scenarios (a law's payment limits, a published list of at-risk
    hospitals), each with its sources.
13. `feeds/trauma.py` and `config/trauma_crosswalk.json`: the state's published trauma center list (its address is in
    the script) and which licensed campus each listed name means. The saved page and the headings `read_list` expects
    are described in `inputs/README.md`. A state with no published list saves no page and sets `trauma_list` to `{}`
    in `config/state_sources.json`: the build skips trauma marks, and the page (which reads the built data, where no
    hospital has a level) then shows no trauma line, no trauma source and no trauma paragraph, with no edit to
    `explainers.json`. A state with a list replaces the `trauma` entry's source names and links there.
14. `page/config/map.json`: the map's center, zoom, bounds, attribution and base map style.
15. `page/config/links.json` (the state's own map sites, the equivalent of rfa.sc.gov) and
    `page/config/representatives.json` (from the state's certified election results). A state with one representative
    (an at-large seat: the Census numbers it district 00, which the page reads as 0) keys `members` by `"0"`, and the
    page says "the at-large congressional district" instead of a district number; the map's click popup already says
    "District: At-large seat" for 0 (`popup_values` on the `districts-area` entry in `config/layers.json`), so a
    one-seat state edits nothing there. `links.json` also holds `district_lookup`, the state's own page that looks up
    every voting district for an address (the card's "More information on your voting district" link; South
    Carolina's is RFA's): replace it, or set it to `""` and the card shows no link. Replace the same address in the
    `outbound` list beside it.
16. Page copy that names South Carolina: the title in `page/index.html`, the descriptions in `site/head.html`, the
    rural emergency hospital text, its Act 181 label and link, and the trauma source line in
    `page/config/explainers.json`, and `sankey_label` in `links.json`. `site/head.html` also holds the page's canonical
    address, its `og:url` and its preview image address (all `https://mackforge.dev/sc/...`) and the icon file name
    (`sc-palmetto.svg`): point them at your own site. `build_site.py` takes the site folder (`sc/`) from the postal
    code in `state.json` and keeps `<folder>/funding/` out of its copy. The STATE block's `name` and `demonym` already
    supply the state's name to the address messages and its people to the card text ("7 in 10 South Carolinians"),
    so those need no edit. `site/preview.png` is a screenshot of the South Carolina map, and `build_site.py` copies it to
    `<folder>/assets/preview.png`: remake it with `tools/federal_map/make_site_preview.py` (it needs the `camoufox`
    package and your map served locally, `python -m http.server 8803 --bind 127.0.0.1 --directory
    tools/federal_map/page`), or delete `site/preview.png` AND the `og:image*` and `twitter:image` lines in
    `site/head.html` (the file alone leaves those tags pointing at South Carolina's picture). Never ship South
    Carolina's picture under another state's name.
17. Empty or replace these South Carolina only configs: the funding chart address (`sankey`) in `links.json` (empty
    it and the chart button and both "where its money comes from" links stay off), `config/er_overrides.json`, `config/display_names.json`,
    `config/trauma_crosswalk.json`, `config/reuse.json`, and the four name tables in `tools/sc_data/names.py`.
    `config/state_sources.json` holds the state's licensed list name and link (on campus cards), its trauma list row
    and the what-if papers; replace each entry.
18. The answer keys are South Carolina's. The tests, the fixtures under `tests/fixtures/` and the probe's addresses and
    hospital numbers get replaced with your state's own, checked against sources outside the code. They are not
    fixed values to keep. The phone and desktop probe sizes stay as they are.

A new kind of layer passes these gates before it is called done:
1. It names a maintained public source (`config/reuse.json`, checked by `check_layers.py --reuse`).
2. It has tests against an answer key from outside the code, each with a negative case.
3. What the person asked for is checked against what the code does.
4. It works at 384 x 832, a phone.
5. Its page copy is in plain words.
6. Someone who did not build it reads it before it goes out.
