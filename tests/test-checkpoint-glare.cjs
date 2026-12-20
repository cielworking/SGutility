const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const script = fs.readFileSync("script.js", "utf8");
const source = script.slice(script.indexOf("function outboundCountNotice("), script.indexOf("function renderGlance()"));
const ctx = vm.createContext({
  Date,
  navigator: { onLine: true },
  clearTimeout: () => {},
  setTimeout: () => 1,
  updateTravelBriefing: () => {},
  escapeHtml: s => String(s).replaceAll("&", "&amp;").replaceAll("<", "&lt;"),
  formatTimestamp: s => String(s),
  shortClockSgt: () => "7:46 am",
  advisor: { innerHTML: "", querySelector: () => null },
  advisorWeatherLine: () => "2hr outlook: fair · PSI Good",
  psiBandLabel: () => "Good",
  panel: { dataset: { checkpointAi: "woodlands" }, innerHTML: "" },
  window: {
    __travelRainFetched: true,
    __panelExtrasLoaded: true,
    __travelAdvisorWeather: {
      woodlands: { mm: 2.4, fc: "thundery showers", psi: 25, reg: "North" },
    },
    __checkpointHistorySnapshots: [
      { timestamp_sgt: "2026-12-20T07:31:14+08:00", woodlands_to_jb: 50, woodlands_to_sg: 12 },
    ],
    __crossingEtaData: {
      routes: {
        woodlands_to_jb: { minutes: 54, updated_at: new Date().toISOString() },
        woodlands_to_sg: { minutes: 21, updated_at: new Date().toISOString() },
      },
    },
  },
  checkpointData: {},
});
ctx.document = {
  querySelector: s => s === "[data-travel-advisor]" ? ctx.advisor : null,
  querySelectorAll: s => s === "[data-checkpoint-ai]" ? [ctx.panel] : [],
};
vm.runInContext(source, ctx);

const TS = "2026-12-20T07:46:14+08:00";
ctx.checkpointTraffic = {
  schema: 2,
  last_updated: "2026-12-19T23:46:19Z",
  woodlands: {
    status: "Heavy",
    total_vehicles: 77,
    towards_jb: 66,
    towards_sg: 11,
    counts: { car: 57, motorcycle: 7, bus: 10, truck: 3 },
    cameras: [{ camera_id: "2701", timestamp: TS }, { camera_id: "2702", timestamp: TS }],
  },
  tuas: {
    status: "Partial",
    total_vehicles: null,
    towards_jb: null,
    towards_sg: null,
    counts: null,
    cameras: [
      { camera_id: "4703", timestamp: TS, count_quality: "contraflow", towards_jb: null, towards_sg: null, counts: null },
      { camera_id: "4713", timestamp: TS, count_quality: "available", towards_jb: 52, total_vehicles: 52, counts: { car: 40, motorcycle: 1, bus: 6, truck: 5 } },
    ],
  },
};

vm.runInContext("renderCheckpointAi()", ctx);
assert.match(ctx.panel.innerHTML, /Towards JB<\/strong>.*is-medium">Medium<\/span>.*~60\+/);
assert.match(ctx.panel.innerHTML, /Towards SG<\/strong>.*is-low">Low<\/span>.*~10\+/);
assert.match(ctx.panel.innerHTML, /ai-trend is-up[^>]*>↑<\/span>/);
assert.match(ctx.panel.innerHTML, /ai-trend is-flat[^>]*>→<\/span>/);
assert.match(ctx.panel.innerHTML, /Raining now · 2\.4 mm/);
assert.match(ctx.panel.innerHTML, /Car ~54m JB · ~21m SG/);
assert.match(ctx.panel.innerHTML, /travelmode=driving[^>]*>Car ETA →<\/a>/);
assert.match(ctx.panel.innerHTML, /travelmode=two-wheeler[^>]*>Bike ETA →<\/a>/);
assert.doesNotMatch(ctx.panel.innerHTML, /Est\. vehicles:|Est\. bikes:/);
assert.doesNotMatch(ctx.panel.innerHTML, /Glare|Contraflow|Uncertain|Limited view|Queue likely/);

assert.match(ctx.advisor.innerHTML, /Lighter to JB: Tuas \(~50\+ vs ~60\+\)/);
assert.match(ctx.advisor.innerHTML, /is-recommended/);
assert.doesNotMatch(ctx.advisor.innerHTML, /Glare|Contraflow|Uncertain|Limited view|Queue likely/);

console.log("Simple Low/Medium/Heavy checkpoint summary test passed.");
