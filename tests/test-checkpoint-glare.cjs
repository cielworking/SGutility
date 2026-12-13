const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const script = fs.readFileSync("script.js", "utf8");
const source = script.slice(script.indexOf("function outboundCountNotice("), script.indexOf("function renderGlance()"));
const context = vm.createContext({
  updateTravelBriefing: () => {},
  escapeHtml: s => String(s),
  formatTimestamp: s => String(s),
  advisor: { innerHTML: "", querySelector: () => null },
  panel: { dataset: { checkpointAi: "tuas" }, innerHTML: "" },
  window: { __travelRainFetched: true },
  checkpointData: {},
});
context.document = {
  querySelector: s => s === "[data-travel-advisor]" ? context.advisor : null,
  querySelectorAll: s => s === "[data-checkpoint-ai]" ? [context.panel] : [],
};
vm.runInContext(source, context);
const CAM_TS = "2026-12-13T19:56:30+08:00";
const makeGroup = (id, outbound) => ({
  status: "Heavy", total_vehicles: outbound + 7, towards_jb: outbound, towards_sg: 7,
  towards_jb_status: "Heavy", towards_sg_status: "Smooth",
  counts: { car: outbound }, cameras: [{ camera_id: id, timestamp: CAM_TS }],
});
const woodlands = makeGroup("2701", 30);
const tuas = makeGroup("4713", 180);
context.checkpointTraffic = { last_updated: "2026-12-13T12:01:13+00:00", woodlands, tuas };
vm.runInContext("renderCheckpointAi()", context);
assert.match(context.advisor.innerHTML, /No crossing recommendation/);
assert.match(context.advisor.innerHTML, /Nighttime count not verified/);
assert.doesNotMatch(context.advisor.innerHTML, /is-recommended|~180\+/);

tuas.towards_jb_count_reason = "glare";
tuas.cameras.push({ camera_id: "4703", timestamp: "2026-12-13T19:57:30+08:00" });
vm.runInContext("renderCheckpointAi()", context);
assert.match(context.panel.innerHTML, /Count unavailable due to glare/);
assert.doesNotMatch(context.panel.innerHTML, /~180\+|Est\. mix/);
assert.match(context.panel.innerHTML, /19:56:30.*19:57:30/);
assert.doesNotMatch(context.panel.innerHTML, /12:01:13/);
assert.match(context.advisor.innerHTML, /Towards SG: Smooth/);

delete tuas.towards_jb_count_reason;
tuas.towards_jb = 4;
tuas.total_vehicles = 11;
tuas.cameras[0].count_quality = "available";
vm.runInContext("renderCheckpointAi()", context);
assert.match(context.advisor.innerHTML, /is-recommended/);
assert.match(context.advisor.innerHTML, /approach now: Tuas Second Link/);
assert.match(context.panel.innerHTML, /Est\. mix/);
console.log("Checkpoint glare live renderer passed.");
