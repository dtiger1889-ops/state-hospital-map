// The hospital map's rules, run without a browser.
// Run: node --test tools/federal_map/tests/js/test_logic.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(here, "..", "..");
const page = path.join(root, "page");
const fix = path.join(root, "tests", "fixtures");
const read = (p) => JSON.parse(fs.readFileSync(p, "utf8"));
// the built map data (page/data/) is made by the feeds; in a fresh copy without it, the tests that read it skip
const dataDir = path.join(page, "data");
const NEEDS_DATA = fs.existsSync(dataDir) && fs.readdirSync(dataDir).length
  ? false : "needs tools/federal_map/page/data/: run the feeds first";

function loadHM() {
  const ctx = vm.createContext({ window: {} });
  vm.runInContext(fs.readFileSync(path.join(page, "logic.js"), "utf8"), ctx, { filename: "logic.js" });
  return ctx.window.HM;
}
const HM = loadHM();
const plain = (x) => JSON.parse(JSON.stringify(x));

test("Columbia address answer -> tract, county, district", () => {
  const g = HM.parseGeocode(read(path.join(fix, "geocoder_columbia.json")));
  assert.equal(g.ok, true);
  assert.equal(g.tract, "45079003100");
  assert.equal(g.county_fips, "45079");
  assert.equal(g.county, "Richland");
  assert.equal(g.cd, 6);
  assert.ok(g.matched && g.matched.includes("GERVAIS"));
});

test("coordinates answer -> the same place, no matched address", () => {
  const g = HM.parseGeocode(read(path.join(fix, "geocoder_coordinates.json")));
  assert.deepEqual([g.ok, g.tract, g.county_fips, g.cd, g.lon, g.lat, g.matched],
    [true, "45079003100", "45079", 6, -81.0334, 34.0012, null]);
});

test("Charlotte -> outside_sc; empty matches and neither key -> no_match", () => {
  assert.equal(HM.parseGeocode(read(path.join(fix, "geocoder_charlotte.json"))).reason, "outside_sc");
  const empty = HM.parseGeocode({ result: { input: {}, addressMatches: [] } });
  assert.deepEqual([empty.ok, empty.reason], [false, "no_match"]);
  const neither = HM.parseGeocode({ result: { input: {} } });
  assert.deepEqual([neither.ok, neither.reason], [false, "no_match"]);
});

test("a South Carolina answer with no tract -> no_tract", () => {
  const j = read(path.join(fix, "geocoder_columbia.json"));
  j.result.addressMatches[0].geographies["Census Tracts"] = [];
  assert.equal(HM.parseGeocode(j).reason, "no_tract");
});

test("time wording in both modes", () => {
  assert.equal(HM.timeText(null, "minutes"), "no road route found");
  assert.equal(HM.timeText(3.3, "minutes"), "under 10 minutes");
  assert.equal(HM.timeText(13.4, "minutes"), "about 15 minutes");
  assert.equal(HM.timeText(12.4, "minutes"), "about 10 minutes");
  const b = [[9.9, "under 10 minutes"], [10, "10 to 20 minutes"], [19.9, "10 to 20 minutes"], [20, "20 to 30 minutes"],
    [30, "30 to 45 minutes"], [45, "30 to 45 minutes"], [45.1, "over 45 minutes"]];
  for (const [m, t] of b) assert.equal(HM.timeText(m, "bands"), t, String(m));
});

test("rank wording", () => {
  assert.equal(HM.rankText(68), "closer to an emergency room than about 7 in 10 South Carolinians are");
  assert.equal(HM.rankText(0), "among the farthest from an emergency room in the state");
  assert.equal(HM.rankText(97), "among the closest to an emergency room in the state");
  assert.equal(HM.rankText(null), "");
});

// four tracts: three rely on hospital:1, one on hospital:2
const H = "hospital:1";
const FOUR = [
  { geoid: "A", pop: 1000, n1: H, m1: 5, n2: "hospital:9", m2: 15, closer_than_pct: 90 },
  { geoid: "B", pop: 2000, n1: H, m1: 20, n2: "hospital:9", m2: 40, closer_than_pct: 40 },
  { geoid: "C", pop: 500, n1: H, m1: 12, n2: null, m2: null, closer_than_pct: 60 },
  { geoid: "D", pop: 3000, n1: "hospital:2", m1: 8, n2: H, m2: 9, closer_than_pct: 80 },
];

test("closure sums on the four-tract fixture (hand-worked)", () => {
  // people 1000+2000+500; pushed B (20 -> 40) and C (no other, m1 12); added (1000*10 + 2000*20) / 3000 = 16.7
  assert.deepEqual(plain(HM.closure(FOUR, H)),
    { people: 3500, pushed: 2500, no_other: 500, added_min: 16.7, far_min: 40, tracts: ["A", "B", "C"] });
});

test("closure for a hospital no one relies on", () => {
  assert.deepEqual(plain(HM.closure(FOUR, "hospital:7")),
    { people: 0, pushed: 0, no_other: 0, added_min: null, far_min: null, tracts: [] });
});

test("an n2-null tract counts as pushed and no-other, and is left out of added minutes", () => {
  const t = [{ geoid: "X", pop: 500, n1: H, m1: 12, n2: null, m2: null }];
  const s = HM.closure(t, H);
  assert.deepEqual([s.pushed, s.no_other, s.added_min, s.far_min], [500, 500, null, null]);
});

test("closure lines, minutes mode", () => {
  assert.deepEqual(plain(HM.closureLines(HM.closure(FOUR, H), "minutes")), [
    "3,500 people would have a different nearest emergency room.",
    "Their drive would be about 17 minutes longer on average, up to about 40 minutes for the farthest neighborhood (by car, without traffic).",
    "2,500 more people would be over 30 minutes from an emergency room.",
    "500 of them would have no other emergency room in the drive-time data.",
  ]);
});

test("closure lines, bands mode, leak nothing", () => {
  const lines = HM.closureLines(HM.closure(FOUR, H), "bands");
  assert.equal(lines[1], "Their drive would be longer; the farthest neighborhood would be 30 to 45 minutes away (by car, without traffic).");
  assert.deepEqual(plain(HM.bandsLeak(lines.join(" "))), []);
});

test("closure lines: about the same, no one pushed, no no-other line", () => {
  const lines = HM.closureLines({ people: 1200, pushed: 0, no_other: 0, added_min: 0.3, far_min: 6 }, "minutes");
  assert.deepEqual(plain(lines), [
    "1,200 people would have a different nearest emergency room.",
    "For most of them the drive would be about the same: another emergency room is about as close.",
    "No one would end up over 30 minutes from an emergency room.",
  ]);
});

test("closure lines: no one newly pushed, but the farthest neighborhood is already over 30 minutes", () => {
  const lines = HM.closureLines({ people: 9000, pushed: 0, no_other: 0, added_min: 4, far_min: 33.4 }, "minutes");
  assert.equal(lines[2], "No one new would be pushed over 30 minutes from an emergency room; the farthest neighborhood is already over 30.");
  assert.ok(!lines.join(" ").includes("No one would end up over 30"));
});

test("latestOnly: an older lookup's answer is dropped once a newer one starts", () => {
  const l = HM.latestOnly();
  const first = l.start();
  assert.equal(first(), true);
  const second = l.start();
  assert.equal(first(), false);
  assert.equal(second(), true);
});

test("the leak check finds single minute figures", () => {
  assert.equal(HM.bandsLeak("about 14 minutes longer").length, 1);
  assert.equal(HM.bandsLeak("up to 38 minutes").length, 1);
  assert.equal(HM.bandsLeak("10 to 20 minutes; over 30 minutes; 2,500 people; 7 in 10").length, 0);
  // a band opening the lookup lead is still a band; a figure opening a sentence still leaks
  assert.equal(HM.bandsLeak("Under 10 minutes to Prisma Health Richland, Columbia, by car, without traffic").length, 0);
  assert.equal(HM.bandsLeak("About 15 minutes to Prisma Health Richland").length, 1);
});

const SC = { "hospital:1": { id: "hospital:1", name: "Alpha Hospital", city: "Alpha", money: "lost_two_years", fy_end: "2024-09-30",
  prior_fy_end: "2023-09-30", designations: ["cah"], in_sankey: true } };
const BORDER = { "hospital:110001": { id: "hospital:110001", name: "Augusta Medical", city: "Augusta", state: "GA" },
  "hospital:340001": { id: "hospital:340001", name: "Charlotte Medical", city: "Charlotte", state: "NC" } };
const PLACE = { cd: 2, county: "Aiken" };
const keys = (blocks) => plain(blocks.map((x) => x.key));
const text = (blocks) => blocks.map((b) => (b.lines || []).join(" ")).join(" | ");

test("lookup card: South Carolina nearest, border next", () => {
  const b = HM.lookupCard({ n1: "hospital:1", m1: 12.2, n2: "hospital:110001", m2: 25, closer_than_pct: 40 }, SC, BORDER, "minutes", PLACE);
  assert.deepEqual(keys(b), ["nearest", "next", "rank", "about", "district", "senator"]);
  // the minutes first (a long hospital name once pushed the drive time below the fold)
  assert.equal(b[0].lines[0], "About 10 minutes to Alpha Hospital, Alpha, by car, without traffic");
  assert.equal(b[0].lines[1], "Your nearest hospital emergency room.");
  // negative: the old lead put the name first and the drive time on the next line
  assert.notEqual(b[0].lines[0], "Your nearest hospital emergency room: Alpha Hospital, Alpha");
  assert.equal(b[1].lines[0], "If it closed, your next closest: Augusta Medical, Augusta, Georgia, about 25 minutes by car, without traffic");
  assert.equal(b[2].lines[0], "Your neighborhood is closer to an emergency room than about 4 in 10 South Carolinians are.");
  assert.equal(b[3].title, "About Alpha Hospital");
  assert.equal(b[3].lines[0], "Lost money overall in each of its last two reported years (years ending 2023-09-30 and 2024-09-30).");
  assert.deepEqual(plain(b[3].chips), ["cah"]);
  assert.equal(b[4].lines[0], "You are in Congressional District 2, Aiken County.");
});

test("lookup card: border nearest", () => {
  const b = HM.lookupCard({ n1: "hospital:340001", m1: 8, n2: "hospital:1", m2: 22, closer_than_pct: 70 }, SC, BORDER, "minutes", PLACE);
  assert.equal(b[0].lines[0], "Under 10 minutes to Charlotte Medical, Charlotte, North Carolina, by car, without traffic");
  assert.equal(b[1].lines[0], "If it closed, your next closest: Alpha Hospital, Alpha, about 20 minutes by car, without traffic");
  assert.equal(b[3].lines[0], "About Charlotte Medical: this hospital is in North Carolina. This map shows money and federal designations only for South Carolina hospitals.");
  assert.equal(b[3].chips, undefined);
  assert.equal(b[3].hospital, undefined);
});

test("lookup card: only one emergency room reachable", () => {
  const b = HM.lookupCard({ n1: "hospital:1", m1: 40, n2: null, m2: null, closer_than_pct: 5 }, SC, BORDER, "minutes", PLACE);
  assert.equal(b[1].lines[0], "If it closed: we found no other emergency room for this neighborhood in the drive-time data.");
  assert.equal(b[2].lines[0], "Your neighborhood is closer to an emergency room than about 1 in 10 South Carolinians are.");
});

test("lookup card: no road route", () => {
  const b = HM.lookupCard({ n1: null, m1: null, n2: null, m2: null, closer_than_pct: null }, SC, BORDER, "minutes", PLACE);
  assert.deepEqual(keys(b), ["noroute", "district", "senator"]);
  assert.equal(b[0].lines[0], "We found no road route from this neighborhood to a hospital emergency room in the drive-time data. In an emergency, call 911.");
});

test("lookup card: a tract the table lacks shows only the district and senator blocks", () => {
  const b = HM.lookupCard(null, SC, BORDER, "minutes", PLACE);
  assert.deepEqual(keys(b), ["district", "senator"]);
});

test("lookup card in bands mode leaks no minute figure", () => {
  const b = HM.lookupCard({ n1: "hospital:1", m1: 12.2, n2: "hospital:110001", m2: 25, closer_than_pct: 40 }, SC, BORDER, "bands", PLACE);
  assert.deepEqual(plain(HM.bandsLeak(text(b))), []);
});

test("funding link and money wording", () => {
  const links = { sankey: "https://mackforge.dev/sc/funding", sankey_deep_link: true };
  assert.equal(HM.fundingLink(SC["hospital:1"], links), "https://mackforge.dev/sc/funding?id=hospital:1");
  assert.equal(HM.fundingLink(SC["hospital:1"], { ...links, sankey_deep_link: false }), "https://mackforge.dev/sc/funding");
  assert.equal(HM.fundingLink({ ...SC["hospital:1"], in_sankey: false }, links), "https://mackforge.dev/sc/funding");
  assert.equal(HM.cents(-0.2576), "lost 26 cents");
  assert.equal(HM.cents(0.0946), "kept 9 cents");
  assert.equal(HM.cents(0.004), "about broke even");
  assert.equal(HM.reliesLine(26826), "Nearest emergency room for about 27,000 South Carolinians.");
  assert.equal(HM.reliesLine(400), "Nearest emergency room for fewer than 1,000 South Carolinians.");
  assert.equal(HM.moneyLine({ money: "one_year_only", fy_end: "2022-12-31" }),
    "Only one year of its cost report is on file (year ending 2022-12-31), so two years cannot be compared.");
});

test("the page's closure sums equal the hospital file for every emergency room", { skip: NEEDS_DATA }, () => {
  const tracts = read(path.join(page, "data", "tracts.geojson")).features;
  const hosp = read(path.join(page, "data", "hospitals.geojson")).features.map((f) => f.properties).filter((p) => p.er);
  assert.ok(hosp.length > 40);
  for (const p of hosp) {
    const s = HM.closure(tracts, p.id);
    assert.deepEqual([s.people, s.pushed, s.no_other, s.added_min, s.far_min],
      [p.relies_pop, p.closure_pushed_pop, p.closure_no_other_pop, p.closure_added_min, p.closure_far_tract_min], p.id);
  }
});

// ---- casual address input (tests/fixtures/casual_addresses.json is the live answer key; these are the rules) ----
const places = NEEDS_DATA ? null : read(path.join(page, "data", "places.json"));
const pq = (s) => plain(HM.parseQuery(s));
const plan = (s) => plain(HM.planQuery(HM.parseQuery(s), places));

test("cleanQuery: periods, stray spaces and doubled commas go; case stays", () => {
  assert.equal(HM.cleanQuery("  100 J.W. Yonce Rd.,, Johnston  "), "100 J W Yonce Rd, Johnston");
  assert.equal(HM.cleanQuery("1100 Gervais St (state house)"), "1100 Gervais St state house");
  assert.equal(HM.cleanQuery(""), "");
});

test("parseQuery: a rural address typed with no town, state or ZIP", () => {
  const p = pq("100 jw yonce rd");
  assert.equal(p.kind, "address");
  assert.equal(p.street, "100 jw yonce rd");
  assert.equal(p.city, "");
  assert.equal(p.state, null);
  assert.equal(p.zip, null);
});

test("parseQuery: town after the street, with or without commas", () => {
  assert.deepEqual([pq("100 JW Yonce Road Edgefield").street, pq("100 JW Yonce Road Edgefield").city], ["100 jw yonce road", "edgefield"]);
  assert.deepEqual([pq("1100 gervais street columbia sc").city, pq("1100 gervais street columbia sc").state], ["columbia", "SC"]);
  assert.deepEqual([pq("1100 Gervais St, Columbia, SC 29201").city, pq("1100 Gervais St, Columbia, SC 29201").zip], ["columbia", "29201"]);
  assert.equal(pq("1100 Gervais St Apt 4 Columbia").street, "1100 gervais st apt 4");
  assert.equal(pq("1100 Gervais St #4 Columbia").city, "columbia");
  assert.deepEqual([pq("1530 hwy 72 greenwood").street, pq("1530 hwy 72 greenwood").city], ["1530 hwy 72", "greenwood"]);
  assert.equal(pq("600 e hwy 72 bypass ninety six").street, "600 e hwy 72 bypass");
  assert.equal(pq("12 Oak Ct").state, null, "Ct is Court here, not Connecticut");
  assert.equal(pq("600 E 4th St, Charlotte, NC").state, "NC");
  assert.equal(pq("600 e 4th st charlotte north carolina").state, "NC");
});

test("parseQuery: ZIP alone, town alone, rural route, empty", () => {
  assert.deepEqual([pq("29646").kind, pq("29646").zip], ["zip", "29646"]);
  assert.deepEqual([pq(" 29646-1234 ").kind, pq(" 29646-1234 ").zip], ["zip", "29646"]);
  assert.deepEqual([pq("Abbeville").kind, pq("Abbeville").name], ["place", "abbeville"]);
  assert.deepEqual([pq("Abbeville, SC").kind, pq("Abbeville, SC").state], ["place", "SC"]);
  assert.equal(pq("RR 1 Box 100").kind, "route");
  assert.equal(pq("PO Box 12, Greenwood SC").kind, "route");
  assert.equal(pq("   ").kind, "empty");
});

test("planQuery: no state means South Carolina; an unmatched town is dropped and retried", { skip: NEEDS_DATA }, () => {
  assert.deepEqual(plan("100 jw yonce rd"), ["100 jw yonce rd, SC"]);
  assert.deepEqual(plan("100 JW Yonce Road Edgefield"), ["100 jw yonce road, edgefield, SC", "100 jw yonce road, SC"]);
  assert.deepEqual(plan("1100 Gervais St, SC 29201"), ["1100 gervais st, SC 29201", "1100 gervais st, SC"]);
});

test("planQuery: a town outside South Carolina is tried as typed; another state goes as typed", { skip: NEEDS_DATA }, () => {
  assert.deepEqual(plan("600 e 4th st charlotte"), ["600 e 4th st, charlotte, SC", "600 e 4th st charlotte", "600 e 4th st, SC"]);
  assert.deepEqual(plan("600 E 4th St, Charlotte, NC"), ["600 E 4th St, Charlotte, NC"]);
});

test("findPlace: towns, counties, a near miss, and nothing", { skip: NEEDS_DATA }, () => {
  assert.equal(HM.findPlace("abbeville", places).exact.kind, "town");
  assert.equal(HM.findPlace("Abbeville County", places).exact.label, "Abbeville County");
  assert.equal(HM.findPlace("ninety six", places).exact.name, "Ninety Six");
  const near = HM.findPlace("abbevile", places);
  assert.equal(near.exact, null);
  assert.ok(near.near.some((p) => p.label === "Abbeville"));
  assert.deepEqual(plain(HM.findPlace("asdfgh", places)), { exact: null, near: [] });
  assert.equal(HM.isScPlace("charlotte", places), false);
});

test("pickMatches: one match opens; the typed town picks among several; none in SC counts as other", () => {
  const m = (addr, county, st) => ({ matchedAddress: addr, coordinates: { x: -82, y: 34 },
    geographies: { States: [{ STATE: st }], Counties: [{ GEOID: st + "001", BASENAME: county }],
      "Census Tracts": [{ GEOID: st + "001000100" }], "119th Congressional Districts": [{ GEOID: st + "03" }] } });
  const three = { result: { addressMatches: [m("1530 STATE HWY 72, ABBEVILLE, SC, 29620", "Abbeville", "45"),
    m("1530 STATE HWY 72, GREENWOOD, SC, 29649", "Greenwood", "45"), m("1530 STATE HWY 72, WHITMIRE, SC, 29178", "Newberry", "45")] } };
  assert.equal(HM.pickMatches(three, "").pick, null);
  assert.equal(HM.pickMatches(three, "").matches.length, 3);
  assert.equal(HM.pickMatches(three, "greenwood").pick.county, "Greenwood");
  assert.equal(HM.pickMatches(three, "Newberry County").pick.county, "Newberry");
  const nc = HM.pickMatches({ result: { addressMatches: [m("600 E 4TH ST, CHARLOTTE, NC, 28202", "Mecklenburg", "37")] } }, "");
  assert.deepEqual([nc.matches.length, nc.other], [0, 1]);
  assert.equal(HM.pickMatches({ result: { addressMatches: [] } }, "").matches.length, 0);
});

test("shortAddress: the geocoder's capitals read as an address", () => {
  assert.equal(HM.shortAddress("100 J W YONCE RD, JOHNSTON, SC, 29832"), "100 J W Yonce Rd, Johnston");
});

test("bedsLine: beds and how full, as a share in 100; nothing when the report has no bed days", () => {
  assert.equal(HM.bedsLine({ staffed_beds: 290, occupancy_avg: 0.4501 }),
    "It has 290 beds; on an average day about 45 in 100 were in use.");
  assert.equal(HM.bedsLine({ staffed_beds: 25, occupancy_avg: null }), "");
  assert.equal(HM.bedsLine({ staffed_beds: null, occupancy_avg: null }), "");
});

test("marginLine: cents kept or lost on each dollar; broke even and not reported read as plain words", () => {
  assert.equal(HM.marginLine({ money: "lost_two_years", operating_margin: -0.052, total_margin: 0.021 }),
    "On patient care alone: lost 5 cents on each dollar. Counting all its income: kept 2 cents on each dollar.");
  assert.equal(HM.marginLine({ money: "not_lost_two_years", operating_margin: 0.001, total_margin: null }),
    "On patient care alone: about broke even. Counting all its income: not reported.");
  assert.equal(HM.marginLine({ money: "shared_number", operating_margin: 0.1, total_margin: 0.1 }), "");
});

const ROUTES = [
  { to_name: "AnMed Health", to_city: "Anderson", people: 4210, added_min: 21.4, rank: 1 },
  { to_name: "Self Regional Healthcare", to_city: "Greenwood", people: 18650, added_min: 12.6, rank: 0 },
];

test("destLines: biggest group first; minutes mode names the extra drive with the no-traffic words", () => {
  assert.deepEqual(plain(HM.destLines(ROUTES, "minutes")), [
    "Self Regional Healthcare, Greenwood: about 19,000 people, about 13 minutes farther on average (by car, without traffic).",
    "AnMed Health, Anderson: about 4,000 people, about 21 minutes farther on average (by car, without traffic).",
  ]);
});

// The closure view's map label for one destination, as MapLibre draws it (only the expression forms the layer uses;
// MapLibre's round rounds halves away from zero, the same as Math.round for these positive minutes).
const evalText = (e, p) => {
  if (!Array.isArray(e)) return e;
  const [op, ...a] = e;
  if (op === "concat") return a.map((x) => String(evalText(x, p))).join("");
  if (op === "get") return p[a[0]];
  if (op === "round") return Math.round(evalText(a[0], p));
  if (op === "to-string") return String(evalText(a[0], p));
  if (op === ">") return evalText(a[0], p) > evalText(a[1], p);
  if (op === "case") {
    for (let i = 0; i + 1 < a.length; i += 2) if (evalText(a[i], p)) return evalText(a[i + 1], p);
    return evalText(a[a.length - 1], p);
  }
  throw new Error("unknown expression " + op);
};

test("closure map labels say what the card's list says: each destination's name and 'about N minutes farther'", () => {
  const layers = read(path.join(page, "config", "layers.json"));
  const mins = layers.find((l) => l.id === "whatif-route-minutes");
  // on the destination point (always drawn), not along the dashed line (dropped on a phone when the line is short)
  assert.deepEqual(mins.filter, ["==", ["geometry-type"], "Point"]);
  assert.ok(!("symbol-placement" in mins.layout));
  const card = HM.destLines(ROUTES, "minutes");
  for (const r of ROUTES) {
    const r2 = Object.assign({ label: r.to_name }, r);
    const [name, extra] = evalText(mins.layout["text-field"], r2).split("\n");
    assert.equal(name, r.to_name);
    const line = card.find((t) => t.startsWith(r.to_name + ","));
    assert.ok(line.includes(extra + " on average"), extra + " vs " + line);
  }
  // an extra drive that rounds to 0 (Roper Hospital from hospital:420004 is 0.0): the card names no minutes, nor does the map
  const zero = { to_name: "Roper Hospital", to_city: "Charleston", people: 900, added_min: 0.4, rank: 0, label: "Roper Hospital" };
  assert.equal(HM.destLines([zero], "minutes")[0], "Roper Hospital, Charleston: about 900 people.");
  assert.equal(evalText(mins.layout["text-field"], zero), "Roper Hospital");
  // negative: the old line label ("+13 min") is not words the card uses
  const old = ["concat", "+", ["to-string", ["round", ["get", "added_min"]]], " min"];
  assert.ok(!card[0].includes(evalText(old, ROUTES[1]) + " on average"));
  // negative: the label without the zero case would print "about 0 minutes farther", which the card never says
  const noCase = mins.layout["text-field"][2];
  assert.ok(evalText(noCase, zero).includes("about 0 minutes farther"));
});

test("one minute reads '1 minute', on the card's list, its closure line and the map label alike", () => {
  const one = { to_name: "Wills Memorial Hospital", to_city: "Washington", people: 300, added_min: 1.2, rank: 0, label: "Wills Memorial Hospital" };
  const line = HM.destLines([one], "minutes")[0];
  assert.equal(line, "Wills Memorial Hospital, Washington: about 300 people, about 1 minute farther on average (by car, without traffic).");
  const layers = read(path.join(page, "config", "layers.json"));
  const tf = layers.find((l) => l.id === "whatif-route-minutes").layout["text-field"];
  assert.equal(evalText(tf, one), "Wills Memorial Hospital\nabout 1 minute farther");
  assert.ok(line.includes(evalText(tf, one).split("\n")[1] + " on average"));
  assert.equal(evalText(tf, Object.assign({}, one, { added_min: 2.4 })), "Wills Memorial Hospital\nabout 2 minutes farther");
  assert.ok(plain(HM.closureLines({ people: 500, pushed: 0, no_other: 0, added_min: 0.6, far_min: 25 }, "minutes"))
    .some((t) => t.startsWith("Their drive would be about 1 minute longer on average")));
  assert.equal(HM.mins(1.49), "1 minute");
  assert.equal(HM.mins(1.5), "2 minutes");
  // negative: the old wording ("about N minutes" for every N) gives the plural for one
  const old = (m) => "about " + Math.round(m) + " minutes farther";
  assert.equal(old(1.2), "about 1 minutes farther");
  assert.ok(!line.includes(old(1.2)));
  assert.ok(!evalText(tf, one).includes("1 minutes"));
});

test("destLines: negative: bands mode names no single minute figure", () => {
  const lines = HM.destLines(ROUTES, "bands");
  assert.deepEqual(plain(lines), ["Self Regional Healthcare, Greenwood: about 19,000 people.", "AnMed Health, Anderson: about 4,000 people."]);
  assert.deepEqual(plain(HM.bandsLeak(lines.join(" "))), []);
  assert.equal(HM.bandsLeak(HM.destLines(ROUTES, "minutes").join(" ")).length, 2);
});

test("the shading layers read the tract table's fields and share one ramp", () => {
  const layers = read(path.join(page, "config", "layers.json"));
  const drive = layers.find((l) => l.id === "drive-areas");
  const closure = layers.find((l) => l.id === "whatif-areas");
  const ramp = drive.legend.find((i) => i.ramp).ramp;
  const colorsIn = (e) => JSON.stringify(e).match(/#[0-9a-f]{6}/g);
  for (const c of ramp) {
    assert.ok(colorsIn(drive.paint["fill-color"]).includes(c));
    assert.ok(colorsIn(closure.paint["fill-color"]).includes(c));
  }
  assert.match(JSON.stringify(drive.paint), /"m1"/);
  // negative: no next-closest switch on the drive layer, and no text in the layer list that offers one
  assert.ok(!("variants" in drive));
  const layerText = JSON.stringify(layers);
  assert.ok(!layerText.includes("If the nearest one closed"));
  assert.ok(!layerText.includes("next closest one"));
  assert.equal(drive.visible, true);
  assert.equal(closure.visible, false);
  // it sits under the dots: drawn earlier in the list than every hospital layer
  const at = (id) => layers.findIndex((l) => l.id === id);
  assert.ok(at("drive-areas") < at("hospitals-er") && at("drive-areas") < at("border-er"));
});

test("the casual-address fixture has at least 15 cases with an answer each", () => {
  const cases = read(path.join(fix, "casual_addresses.json")).cases;
  assert.ok(cases.length >= 15);
  for (const c of cases) {
    assert.ok(["card", "choices", "message"].includes(c.outcome), c.q);
    assert.ok(c.outcome === "message" ? c.message : c.county, c.q);
  }
});

// ---- trauma center levels (feeds/trauma.py writes trauma_level / trauma_pediatric; config/explainers.json "trauma") ----
const TRAUMA = read(path.join(page, "config", "explainers.json")).trauma;

test("trauma lines: a level, a children's level, no level, not an emergency room", () => {
  assert.deepEqual(plain(HM.traumaLines({ er: true, trauma_level: "I", trauma_pediatric: "II" }, TRAUMA)),
    [TRAUMA.levels.I, TRAUMA.pediatric.II]);
  assert.match(HM.traumaLines({ er: true, trauma_level: "I" }, TRAUMA)[0], /^Level I trauma center: /);
  assert.deepEqual(plain(HM.traumaLines({ er: true, trauma_level: null, trauma_pediatric: null }, TRAUMA)), [TRAUMA.none]);
  assert.match(TRAUMA.none, /not a designated trauma center/);
  assert.deepEqual(plain(HM.traumaLines({ er: false, trauma_level: null }, TRAUMA)), []);
  assert.deepEqual(plain(HM.traumaLines({ er: true, trauma_level: "II" })), []);
});

test("lookup card: the nearest South Carolina emergency room's trauma level, after the drive", () => {
  const sc = { "hospital:1": { ...SC["hospital:1"], er: true, trauma_level: "II", trauma_pediatric: null } };
  const b = HM.lookupCard({ n1: "hospital:1", m1: 12.2, n2: "hospital:110001", m2: 25, closer_than_pct: 40 }, sc, BORDER, "minutes", PLACE, TRAUMA);
  // still six blocks before the senator's (the spec's card limit): the level rides in the nearest block
  assert.deepEqual(keys(b), ["nearest", "next", "rank", "about", "district", "senator"]);
  assert.deepEqual(plain(b[0].lines.slice(2)), [TRAUMA.levels.II]);
  assert.equal(b[0].trauma_src.url, TRAUMA.source_url);
  const none = HM.lookupCard({ n1: "hospital:1", m1: 12.2, n2: null, m2: null, closer_than_pct: 40 },
    { "hospital:1": { ...sc["hospital:1"], trauma_level: null } }, BORDER, "minutes", PLACE, TRAUMA);
  assert.deepEqual(plain(none[0].lines.slice(2)), [TRAUMA.none]);
});

test("lookup card: a border emergency room gets no trauma line (the state's list is South Carolina only)", () => {
  const b = HM.lookupCard({ n1: "hospital:340001", m1: 8, n2: "hospital:1", m2: 22, closer_than_pct: 70 }, SC, BORDER, "minutes", PLACE, TRAUMA);
  assert.equal(b[0].lines.length, 2);
  assert.equal(b[0].trauma_src, undefined);
});

// ---- a state with no trauma list: no trauma line, no trauma source, no trauma paragraph, and nothing throws ----
const SC_TRAUMA_DATA = { "hospital:1": { ...SC["hospital:1"], er: true, trauma_level: "II" },
  "hospital:2": { ...SC["hospital:1"], id: "hospital:2", er: true, trauma_level: null } };
const NO_LIST_DATA = { "hospital:1": { ...SC["hospital:1"], er: true, trauma_level: null, trauma_pediatric: null } };
const methodText = (arg) => {
  const m = fs.readFileSync(path.join(page, "hospital.js"), "utf8").match(/const METHOD = (.*?);\n/s);
  return vm.runInNewContext("(" + m[1] + ")")(arg);
};

test("trauma explainer: used when a list was used (SC), null with no entry or no hospital carrying a level", () => {
  assert.equal(HM.traumaExplainer(TRAUMA, SC_TRAUMA_DATA), TRAUMA);
  assert.equal(HM.traumaExplainer(undefined, SC_TRAUMA_DATA), null);       // the entry deleted: no crash
  assert.equal(HM.traumaExplainer({ title: "x" }, SC_TRAUMA_DATA), null);  // an entry without levels
  assert.equal(HM.traumaExplainer(TRAUMA, NO_LIST_DATA), null);            // no list saved: every trauma_level empty
  assert.equal(HM.traumaExplainer(TRAUMA, {}), null);
  assert.equal(HM.traumaExplainer(TRAUMA, undefined), null);
});

test("no trauma list: the cards show no trauma line or source, and the method text says nothing about trauma", () => {
  for (const ex of [HM.traumaExplainer(TRAUMA, NO_LIST_DATA), HM.traumaExplainer(undefined, SC_TRAUMA_DATA)]) {
    assert.deepEqual(plain(HM.traumaLines({ er: true, trauma_level: null }, ex)), []);
    assert.deepEqual(plain(HM.traumaLines({ er: true, trauma_level: "I" }, { title: "x" })), []);
    const b = HM.lookupCard({ n1: "hospital:1", m1: 12.2, n2: null, m2: null, closer_than_pct: 40 }, NO_LIST_DATA, BORDER,
      "minutes", PLACE, ex);
    assert.equal(b[0].lines.length, 2);
    assert.equal(b[0].trauma_src, undefined);
    assert.doesNotMatch(JSON.stringify(b.map((x) => x.lines || [])), /trauma/i);
    assert.doesNotMatch(methodText(ex), /trauma/i);
  }
  // negative: South Carolina's build still says it all
  assert.match(methodText(TRAUMA), /Trauma center levels come from the state’s published trauma center list\./);
  assert.match(methodText(TRAUMA), /if the state names it a trauma center, if OpenStreetMap marks/);
  const b = HM.lookupCard({ n1: "hospital:1", m1: 12.2, n2: null, m2: null, closer_than_pct: 40 }, SC_TRAUMA_DATA, BORDER,
    "minutes", PLACE, HM.traumaExplainer(TRAUMA, SC_TRAUMA_DATA));
  assert.deepEqual(plain(b[0].lines.slice(2)), [TRAUMA.levels.II]);
  assert.equal(b[0].trauma_src.url, TRAUMA.source_url);
});

test("trauma explainer on the real South Carolina data stays on", { skip: NEEDS_DATA }, () => {
  const real = {};
  read(path.join(page, "data", "hospitals.geojson")).features.forEach((f) => { real[f.properties.id] = f.properties; });
  assert.equal(HM.traumaExplainer(TRAUMA, real), TRAUMA);
});

test("the page wires the trauma explainer through P.trauma only", () => {
  for (const f of ["hospital.js", "lookup.js"]) {
    const s = fs.readFileSync(path.join(page, f), "utf8");
    assert.doesNotMatch(s, /P\.explainers\.trauma/, f + " reads the trauma entry directly");
  }
});

// ---- the map popup: district 0 is the at-large seat ----
test("popup line: district 0 reads as the at-large seat from layers.json; South Carolina's numbers are unchanged", () => {
  const layer = read(path.join(page, "config", "layers.json")).find((l) => l.id === "districts-area");
  assert.equal(HM.popupLine(layer, "cd", { cd: 0 }), "District: At-large seat");
  assert.equal(HM.popupLine(layer, "cd", { cd: 5 }), "District: 5");
  assert.equal(HM.popupLine(layer, "cd", { cd: 1 }), "District: 1");
  // a layer with no popup_values says the raw value
  assert.equal(HM.popupLine({ popup: { cd: "District" } }, "cd", { cd: 0 }), "District: 0");
  assert.equal(HM.popupLine({ popup: { name: "Hospital" } }, "name", { name: "Alpha" }), "Hospital: Alpha");
  const app = fs.readFileSync(path.join(page, "app.js"), "utf8");
  assert.doesNotMatch(app, /name \+ ': '/, "app.js builds popup lines through HM.popupLine");
});

// ---- links.json: an empty funding chart or district lookup gives no link ----
test("funding link: empty sankey gives no link; the South Carolina value still gives it", () => {
  const sc = SC["hospital:1"];
  assert.equal(HM.fundingLink(sc, { sankey: "", sankey_deep_link: true }), "");
  assert.equal(HM.fundingLink({ ...sc, in_sankey: true }, { sankey: "", sankey_deep_link: true }), "");
  assert.equal(HM.fundingLink(sc, { sankey_deep_link: true }), "");
  const real = read(path.join(page, "config", "links.json"));
  assert.equal(real.sankey, "https://mackforge.dev/sc/funding");
  assert.equal(HM.fundingLink({ ...sc, in_sankey: false }, real), "https://mackforge.dev/sc/funding");
});

test("district lookup link: empty or missing key gives no link (never '#'); the South Carolina value is unchanged", () => {
  assert.equal(HM.districtLink({ district_lookup: "" }), "");
  assert.equal(HM.districtLink({}), "");
  assert.equal(HM.districtLink(undefined), "");
  const real = read(path.join(page, "config", "links.json"));
  assert.equal(HM.districtLink(real),
    "https://rfa.maps.arcgis.com/apps/instant/lookup/index.html?appid=689fd82b343045988251f0cbad8f1620");
  assert.ok(real.outbound.some((o) => o.url === real.district_lookup), "the related-maps list keeps the same address");
  const s = fs.readFileSync(path.join(page, "lookup.js"), "utf8");
  assert.doesNotMatch(s, /rfa\.maps\.arcgis\.com|url: '#'/);
});

// ---- "What if hospitals closed?" ----
// Three neighborhoods, doors A (0), B (1), C (2): closing A sends them to B, A and B to C, all three runs the lists out.
const WI_RANKED = { doors: ["hospital:A", "hospital:B", "hospital:C"],
  lists: { t1: [[0, 10], [1, 20], [2, 40]], t2: [[0, 25], [1, 35], [2, 50]], t3: [[1, 5], [0, 12], [2, 30]] } };
const WI_TRACTS = { t1: { geoid: "t1", pop: 100, lon: 0, lat: 0 }, t2: { geoid: "t2", pop: 300, lon: 1, lat: 1 },
  t3: { geoid: "t3", pop: 50, lon: 2, lat: 2 } };

test("whatIf: closing A, then A and B, then A, B and C", () => {
  const a = HM.whatIf(WI_RANKED, WI_TRACTS, ["hospital:A"]);
  assert.deepEqual([a.people, a.pushed, a.added_min, a.far_min, a.out_people], [400, 300, 10, 35, 0]);
  assert.deepEqual(plain(a.dest.map((d) => [d.to, d.people, d.added_min])), [["hospital:B", 400, 10]]);
  // with no inside points (tract_inside.json missing) no line is drawn: a population center can sit outside its own
  // outline; the destination itself is still listed
  assert.equal(a.dest[0].lon, undefined);
  assert.equal(a.dest[0].from_tract, undefined);
  // with inside points, the line starts at the inside point of the member neighborhood nearest the people-weighted
  // middle (0.75), not at the middle itself, which can fall between outlined neighborhoods (a dash once started outside every outlined one)
  const inT = { t1: Object.assign({}, WI_TRACTS.t1, { in_lon: 0.1, in_lat: 0.1 }),
    t2: Object.assign({}, WI_TRACTS.t2, { in_lon: 1.1, in_lat: 0.9 }), t3: Object.assign({}, WI_TRACTS.t3, { in_lon: 2, in_lat: 2 }) };
  const ai = HM.whatIf(WI_RANKED, inT, ["hospital:A"]);
  assert.deepEqual([ai.dest[0].lon, ai.dest[0].lat, ai.dest[0].from_tract], [1.1, 0.9, "t2"]);
  assert.notEqual(ai.dest[0].lon, 0.75);
  // only t1 has an inside point: the line starts there, never at t2's population center
  const one = HM.whatIf(WI_RANKED, { t1: inT.t1, t2: WI_TRACTS.t2, t3: WI_TRACTS.t3 }, ["hospital:A"]);
  assert.deepEqual([one.dest[0].lon, one.dest[0].from_tract], [0.1, "t1"]);
  const ab = HM.whatIf(WI_RANKED, WI_TRACTS, ["hospital:A", "hospital:B"]);
  assert.deepEqual([ab.people, ab.pushed, ab.far_min, ab.out_people], [450, 400, 50, 0]);
  assert.equal(ab.changed.t1.to, "hospital:C");
  assert.equal(ab.changed.t1.depth, 2);
  assert.equal(ab.changed.t3.was, "hospital:B");
  const abc = HM.whatIf(WI_RANKED, WI_TRACTS, ["hospital:A", "hospital:B", "hospital:C"]);
  assert.deepEqual([abc.people, abc.out_people, abc.added_min, abc.far_min], [450, 450, null, null]);
  assert.deepEqual(plain(abc.out_tracts), ["t1", "t2", "t3"]);
  assert.deepEqual(plain(abc.dest), []);
  // no minutes invented for people whose list ran out
  const lines = HM.whatIfLines(abc, "minutes");
  assert.ok(lines.some((t) => t.startsWith("450 people live where every emergency room this map timed for them is closed")));
  assert.ok(!lines.some((t) => /longer on average/.test(t)));
  assert.deepEqual(plain(HM.whatIfLines(HM.whatIf(WI_RANKED, WI_TRACTS, []), "minutes")), ["No one’s nearest emergency room changes."]);
  assert.equal(HM.firstOpen(WI_RANKED.lists.t1, new Set([0, 1, 2])), null);
  assert.deepEqual(plain(HM.firstOpen(WI_RANKED.lists.t1, new Set([0]))), { i: 1, door: 1, min: 20 });
});

test("whatIf with one door gives the numbers HM.closure gives on the same fixture", () => {
  const tl = Object.keys(WI_RANKED.lists).map((g) => {
    const [[d1, m1], [d2, m2]] = WI_RANKED.lists[g];
    return { geoid: g, pop: WI_TRACTS[g].pop, n1: WI_RANKED.doors[d1], m1, n2: WI_RANKED.doors[d2], m2 };
  });
  for (const id of WI_RANKED.doors) {
    const c = HM.closure(tl, id), w = HM.whatIf(WI_RANKED, WI_TRACTS, [id]);
    assert.deepEqual([w.people, w.pushed, w.added_min, w.far_min], [c.people, c.pushed, c.added_min, c.far_min], id);
  }
});

test("strain and money: Oconee's own figures stay above at a tenth gone and fall below at half", () => {
  const oconee = { name: "Prisma Health Oconee Memorial Hospital", city: "Seneca", fy_end: "2024-09-30", compared: true,
    net_income: 2764489, extra_medicaid: 10714972 };
  assert.equal(HM.strain(oconee, 0.1), "stays_above");
  assert.equal(HM.strain(oconee, 0.5), "falls_below");
  assert.equal(HM.strainLine(oconee, 0.5), "Prisma Health Oconee Memorial Hospital, Seneca: would lose about $5.36 million a " +
    "year. It had $2.76 million left over in its last reported year (ending September 30, 2024), so it would fall below break-even.");
  assert.equal(HM.strain({ ...oconee, net_income: -5 }, 0.1), "below_before");
  assert.equal(HM.strain({ ...oconee, compared: false }, 0.1), "not_compared");
  assert.deepEqual([HM.money(5400000), HM.money(481200), HM.money(1256287605), HM.money(999600), HM.money(-2255571)],
    ["$5.4 million", "$481,000", "$1.26 billion", "$1 million", "$2.26 million"]);
});

test("addressLine: changed, unchanged, and a list that runs out", () => {
  const names = { "hospital:A": { name: "Alpha", city: "Aa" }, "hospital:B": { name: "Beta", city: "Bb" }, "hospital:C": { name: "Gamma", city: "Cc", state: "GA" } };
  const d = WI_RANKED.doors;
  assert.deepEqual(plain(HM.addressLine(WI_RANKED.lists.t1, new Set([0]), d, names, "minutes")),
    ["In this what-if your nearest emergency room would be Beta, Bb: about 20 minutes by car, without traffic. Today it is Alpha, about 10 minutes."]);
  assert.match(HM.addressLine(WI_RANKED.lists.t1, new Set([0, 1]), d, names, "minutes")[0], /Gamma, Cc, Georgia: about 40 minutes/);
  assert.deepEqual(plain(HM.addressLine(WI_RANKED.lists.t3, new Set([0]), d, names, "minutes")),
    ["In this what-if your nearest emergency room would not change."]);
  assert.match(HM.addressLine(WI_RANKED.lists.t1, new Set([0, 1, 2]), d, names, "minutes")[0], /The map cannot say how far your next one is/);
  assert.deepEqual(plain(HM.bandsLeak(HM.addressLine(WI_RANKED.lists.t1, new Set([0]), d, names, "bands").join(" "))), []);
});

test("bannedIn: nothing the what-if can say names a closure; 'Abbeville would close' is caught", () => {
  const names = { "hospital:A": { name: "Alpha", city: "Aa" }, "hospital:B": { name: "Beta", city: "Bb" }, "hospital:C": { name: "Gamma", city: "Cc" } };
  const all = [HM.WHATIF_BANNER];
  const sets = [[], ["hospital:A"], ["hospital:A", "hospital:B"], ["hospital:A", "hospital:B", "hospital:C"]];
  for (const mode of ["minutes", "bands"]) {
    for (const s of sets) all.push(...HM.whatIfLines(HM.whatIf(WI_RANKED, WI_TRACTS, s), mode));
    for (const g of Object.keys(WI_RANKED.lists)) for (const c of [new Set(), new Set([0]), new Set([0, 1]), new Set([0, 1, 2])]) {
      all.push(...HM.addressLine(WI_RANKED.lists[g], c, WI_RANKED.doors, names, mode));
    }
  }
  all.push(...HM.whatIfLines({ people: 10, pushed: 0, added_min: 0.2, far_min: 9, out_people: 0 }, "minutes"));
  const h = { name: "X", city: "Y", fy_end: "2024-09-30", compared: true, net_income: 100, extra_medicaid: 1000 };
  for (const x of [h, { ...h, net_income: -10 }, { ...h, extra_medicaid: -500 }, { ...h, compared: false, why_not: "it shares another hospital's report" }]) {
    for (const share of [0.1, 0.3, 0.5, 0.7]) all.push(HM.strainLine(x, share));
  }
  assert.deepEqual(plain(HM.bannedIn(all.join(" "))), []);
  assert.deepEqual(plain(HM.bannedIn("Abbeville would close")), ["would close"]);
});

test("drive-time source lines name the door routes, not OpenTimes", () => {
  const b = HM.lookupCard({ n1: "hospital:1", m1: 12.2, n2: "hospital:110001", m2: 25, closer_than_pct: 40 }, SC, BORDER, "minutes", PLACE);
  for (const x of b.filter((x) => x.src && /drive/i.test(x.src))) {
    assert.match(x.src, /routing\.openstreetmap\.de/);
    assert.doesNotMatch(x.src, /OpenTimes/);
  }
});

test("lookup card: the district block names the representative from the config, with its source", () => {
  const reps = read(path.join(page, "config", "representatives.json"));
  const b = HM.lookupCard(null, SC, BORDER, "minutes", { cd: 6, county: "Richland", reps });
  const d = b.find((x) => x.key === "district");
  assert.equal(d.lines[1], "Your U.S. representative from January 3, 2027: Jim Clyburn (Democrat).");
  assert.match(d.src, /South Carolina Election Commission, 2026/);
  // the owning authority, never Wikipedia
  // the Commission's 2026 general results page itself, not its all-years index
  assert.equal(d.src_url, "https://scvotes.gov/2026-general-election-results/");
  assert.doesNotMatch(d.src_url, /wikipedia/);
  assert.equal(Object.keys(reps.members).length, 7);
  // negative: no config (or a district it lacks) leaves the block at its one line, with no representative named
  const n = HM.lookupCard(null, SC, BORDER, "minutes", { cd: 9, county: "Richland", reps }).find((x) => x.key === "district");
  assert.equal(n.lines.length, 1);
  assert.equal(HM.lookupCard(null, SC, BORDER, "minutes", { cd: 6, county: "Richland" }).find((x) => x.key === "district").lines.length, 1);
});

test("whatIf on the real data: every dashed line starts inside a neighborhood of its own group", { skip: NEEDS_DATA }, () => {
  const ranked = read(path.join(page, "data", "er_ranked.json"));
  const inside = read(path.join(page, "data", "tract_inside.json"));
  const tracts = {};
  read(path.join(page, "data", "tracts.geojson")).features.forEach((f) => {
    const ip = inside[f.properties.geoid];
    tracts[f.properties.geoid] = Object.assign({}, f.properties, { lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1] },
      ip ? { in_lon: ip[0], in_lat: ip[1] } : {});
  });
  let lines = 0;
  const bad = [];
  ranked.doors.forEach((door) => {
    const r = HM.whatIf(ranked, tracts, [door]);
    r.dest.forEach((d) => {
      if (d.lon == null) return;
      lines += 1;
      const ok = r.changed[d.from_tract] && r.changed[d.from_tract].to === d.to && inside[d.from_tract]
        && inside[d.from_tract][0] === d.lon && inside[d.from_tract][1] === d.lat;
      if (!ok) bad.push(door + " -> " + d.to);
    });
  });
  assert.ok(lines > 100, "lines checked: " + lines);
  assert.deepEqual(bad, []);
});

test("pickNearest: the dot nearest a finger tap, within reach", () => {
  assert.equal(HM.pickNearest([{ x: 115, y: 100, i: 4 }], 100, 100, 22), 4);
  assert.equal(HM.pickNearest([{ x: 118, y: 100, i: 0 }, { x: 100, y: 110, i: 1 }], 100, 100, 22), 1);
  assert.equal(HM.pickNearest([{ x: 110, y: 100, i: 0 }, { x: 90, y: 100, i: 1 }], 100, 100, 22), 0);
  // negatives: too far, and reach 0 (the old single-pixel behavior)
  assert.equal(HM.pickNearest([{ x: 130, y: 100, i: 0 }], 100, 100, 22), null);
  assert.equal(HM.pickNearest([{ x: 100, y: 100, i: 0 }], 100, 100, 0), null);
});

test("the page's STATE block equals config/state.json, and the address plan uses it", () => {
  const cfg = read(path.join(root, "config", "state.json"));
  const HM = loadHM();
  const neighbors = Object.fromEntries(cfg.neighbors.map((n) => [n.postal, n.name]));
  assert.deepEqual(JSON.parse(JSON.stringify(HM.STATE)), {
    name: cfg.name, demonym: cfg.demonym, postal: cfg.postal, fips: cfg.fips, zip_prefixes: cfg.zip_prefixes, neighbors });
  const plan = HM.planQuery({ street: "1 Main St", city: "", state: "", zip: "", clean: "1 Main St" }, []);
  assert.ok(plan.every((q) => q.endsWith(", " + cfg.postal)), plan.join(" | "));
});

// the page's words and address rules follow the STATE block: the same logic.js with Delaware's block
function loadHMFor(block) {
  const src = fs.readFileSync(path.join(page, "logic.js"), "utf8").replace(/const STATE = \{[^;]*\};/, "const STATE = " + block + ";");
  assert.ok(src.includes(block), "the STATE block was replaced");
  const ctx = vm.createContext({ window: {} });
  vm.runInContext(src, ctx, { filename: "logic.js" });
  return ctx.window.HM;
}
const DE = loadHMFor("{ name: 'Delaware', demonym: 'Delawareans', postal: 'DE', fips: '10', zip_prefixes: ['197', '198', '199'], " +
  "neighbors: { MD: 'Maryland', NJ: 'New Jersey', PA: 'Pennsylvania' } }");

test("the card text names the state's people from STATE, not South Carolina", () => {
  assert.equal(DE.rankText(68), "closer to an emergency room than about 7 in 10 Delawareans are");
  assert.equal(DE.reliesLine(26826), "Nearest emergency room for about 27,000 Delawareans.");
  assert.equal(DE.reliesLine(400), "Nearest emergency room for fewer than 1,000 Delawareans.");
  for (const s of [DE.rankText(68), DE.reliesLine(26826), DE.reliesLine(400)]) assert.doesNotMatch(s, /Carolina/);
  assert.match(HM.reliesLine(26826), /South Carolinians/); // negative: the South Carolina block still reads South Carolinians
});

test("a state and its neighbors count with no comma, and the state's own route word takes a number (from STATE)", () => {
  const q = (h, s) => plain(h.parseQuery(s));
  assert.equal(q(DE, "100 Loockerman St Dover DE").state, "DE");
  assert.equal(q(DE, "5 Main St Newark Delaware").state, "DE");
  assert.equal(q(DE, "5 Main St Elkton Maryland").state, "MD");
  assert.equal(q(HM, "100 Loockerman St Dover DE").state, null, "negative: South Carolina's block does not know DE");
  assert.equal(q(HM, "600 E 4th St Charlotte NC").state, "NC");
  assert.equal(q(DE, "1530 de 9 dover").street, "1530 de 9");
  assert.equal(q(HM, "1530 sc 72 greenwood").street, "1530 sc 72");
  assert.notEqual(q(DE, "1530 sc 72 greenwood").street, "1530 sc 72", "negative: SC is no route word in Delaware");
});

test("a state typed out in full gets its postal code, not the name's first two letters", () => {
  // the USPS codes, written out here as the answer key
  const key = { Alabama: "AL", Alaska: "AK", Arizona: "AZ", Arkansas: "AR", California: "CA", Colorado: "CO", Connecticut: "CT",
    Delaware: "DE", Florida: "FL", Georgia: "GA", Hawaii: "HI", Idaho: "ID", Illinois: "IL", Indiana: "IN", Iowa: "IA",
    Kansas: "KS", Kentucky: "KY", Louisiana: "LA", Maine: "ME", Maryland: "MD", Massachusetts: "MA", Michigan: "MI",
    Minnesota: "MN", Mississippi: "MS", Missouri: "MO", Montana: "MT", Nebraska: "NE", Nevada: "NV", Ohio: "OH",
    Oklahoma: "OK", Oregon: "OR", Pennsylvania: "PA", Tennessee: "TN", Texas: "TX", Utah: "UT", Vermont: "VT",
    Virginia: "VA", Washington: "WA", Wisconsin: "WI", Wyoming: "WY", "New York": "NY", "West Virginia": "WV",
    "North Dakota": "ND", "South Dakota": "SD", "Rhode Island": "RI", "New Mexico": "NM" };
  for (const [name, code] of Object.entries(key)) {
    assert.equal(plain(HM.parseQuery("1 Main St Townsville " + name + " 12345")).state, code, name);  // the ZIP code lets any state name count
  }
  assert.equal(plain(HM.parseQuery("100 Main St Augusta Georgia")).state, "GA"); // was "GE"
});

test("district 0 is the at-large seat; every other number keeps its name", () => {
  assert.equal(HM.districtLabel(0), "At-large congressional district");
  assert.equal(HM.districtLabel(0, true), "the at-large congressional district");
  assert.equal(HM.districtLabel(5), "Congressional District 5"); // negative: a numbered district is not at-large
  assert.equal(HM.districtLabel(5, true), "Congressional District 5");
  assert.equal(HM.districtLabel(10), "Congressional District 10");
  // the Census's 00 reaches the page as district 0 (parseGeocode), and the lookup card says so
  const g = HM.parseGeocode({ result: { input: { location: { x: -75.5, y: 39.1 } }, geographies: {
    States: [{ STATE: "10" }], Counties: [{ GEOID: "10001", BASENAME: "Kent" }], "Census Tracts": [{ GEOID: "10001040100" }],
    "119th Congressional Districts": [{ GEOID: "1000" }] } } });
  assert.equal(g.cd, 0);
  const d = (cd, reps) => HM.lookupCard(null, SC, BORDER, "minutes", { cd, county: "Kent", reps }).find((x) => x.key === "district");
  assert.equal(d(0).lines[0], "You are in the at-large congressional district, Kent County.");
  assert.equal(d(5).lines[0], "You are in Congressional District 5, Kent County.");
  const reps = { from: "January 3, 2027", source: "S", source_url: "https://example.org/", members: { 0: { name: "A B", party: "Democrat" } } };
  assert.equal(d(0, reps).lines[1], "Your U.S. representative from January 3, 2027: A B (Democrat).");
  assert.equal(d(5, reps).lines.length, 1);
});

test("a hospital card says the at-large district for district 0", () => {
  const src = fs.readFileSync(path.join(page, "hospital.js"), "utf8");
  assert.ok(src.includes("HM.districtLabel(h.cd)") && !src.includes("'Congressional District ' + h.cd"));
});
