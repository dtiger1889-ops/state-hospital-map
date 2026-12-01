// Print South Carolina's outline (state FIPS 45) as GeoJSON on stdout.
// Reads the us-atlas states file (already projected to Albers USA, 975 by 610, y down) with the pinned topojson-client
// that the senators map serves (tools/senators_map/page/vendor/d3-topo.min.js, topojson-client 3.1.0).
//   node tools/sc_data/icon/sc_outline.mjs <states-albers-10m.json> <d3-topo.min.js>
import { readFileSync } from "node:fs";
import vm from "node:vm";

const [topoFile, bundleFile] = process.argv.slice(2);
if (!topoFile || !bundleFile) {
  console.error("usage: node sc_outline.mjs <states-albers-10m.json> <d3-topo.min.js>");
  process.exit(2);
}
const sandbox = {};
sandbox.globalThis = sandbox;
sandbox.self = sandbox;
vm.runInNewContext(readFileSync(bundleFile, "utf8"), sandbox);
const topojson = sandbox.topojson;
if (!topojson || !topojson.feature) {
  console.error("sc_outline: topojson-client not found in the bundle");
  process.exit(1);
}
const topo = JSON.parse(readFileSync(topoFile, "utf8"));
const states = topojson.feature(topo, topo.objects.states);
const sc = states.features.find((f) => String(f.id) === "45");
if (!sc) {
  console.error("sc_outline: no feature with id 45 in the states file");
  process.exit(1);
}
process.stdout.write(JSON.stringify(sc.geometry));
