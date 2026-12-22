const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const script = fs.readFileSync("script.js", "utf8");
const source = script.slice(script.indexOf("function outboundCountNotice("), script.indexOf("function renderGlance()"));
const ctx = vm.createContext({
  Date,
  scanLifetime: 10 * 60 * 1000,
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
      woodlands: {
        mm: 0.2,
        wet: [{ name: "Woodlands Ave 9", mm: 0.2 }],
        fc: "thundery showers",
        fcByArea: {
          Mandai: "Thundery Showers",
          "Sungei Kadut": "Thundery Showers",
          Woodlands: "Thundery Showers",
          Sembawang: "Thundery Showers",
        },
        validPeriod: { start: "2026-12-20T15:30:00+08:00", end: "2026-12-20T17:30:00+08:00" },
        psi: 25,
        reg: "North",
      },
    },
    __checkpointHistorySnapshots: [
      { timestamp_sgt: "2026-12-20T07:31:14+08:00", woodlands_to_jb: 50, woodlands_to_sg: 12 },
    ],
    __crossingEtaData: {
      routes: {
        woodlands_to_jb: { minutes: 54, updated_at: new Date().toISOString() },
        woodlands_to_sg: { minutes: 21, updated_at: new Date().toISOString() },
      },
      bike_routes: {
        woodlands_to_jb: { minutes: 19, updated_at: new Date().toISOString() },
        woodlands_to_sg: { minutes: 16, updated_at: new Date().toISOString() },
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
    cameras: [
      { camera_id: "2701", timestamp: TS, counts: { car: 20, motorcycle: 1, bus: 2, truck: 1 } },
      { camera_id: "2702", timestamp: TS, counts: { car: 37, motorcycle: 120, bus: 8, truck: 2 } },
    ],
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

for (const key of ["woodlands", "tuas"]) {
  const group = ctx.checkpointTraffic[key];
  group.oldest = Date.parse(TS);
  for (const cam of group.cameras) {
    cam.density = {
      towards_jb: {level: key === "woodlands" ? "Medium" : "Low", change_pp: 12},
      towards_sg: {level: "Low", change_pp: 1}
    };
  }
}
vm.runInContext("renderCheckpointAi()", ctx);
assert.match(ctx.panel.innerHTML, /Towards JB<\/strong>.*is-medium">Medium<\/span>.*~60\+/);
assert.match(ctx.panel.innerHTML, /Towards SG<\/strong>.*is-low">Low<\/span>.*~10\+/);
assert.match(ctx.panel.innerHTML, /ai-trend is-up[^>]*>↑<\/span>/);
assert.match(ctx.panel.innerHTML, /ai-trend is-flat[^>]*>→<\/span>/);
assert.match(ctx.panel.innerHTML, /Light drizzle/);
assert.match(ctx.panel.innerHTML, /0\.2 mm in last 5 min near Woodlands Ave 9/);
assert.match(ctx.panel.innerHTML, /Mandai → Sembawang/);
assert.match(ctx.panel.innerHTML, /~54m JB · ~21m SG/);
assert.match(ctx.panel.innerHTML, /Heavy bike queue/);
assert.match(ctx.panel.innerHTML, /data-eta-switch="car"/);
assert.match(ctx.panel.innerHTML, /data-eta-switch="bike"/);
assert.doesNotMatch(ctx.panel.innerHTML, /Maps →|google\.com\/maps/);
assert.doesNotMatch(ctx.panel.innerHTML, /Est\. vehicles:|Est\. bikes:/);
assert.doesNotMatch(ctx.panel.innerHTML, /Glare|Contraflow|Uncertain|Limited view|Queue likely/);

assert.match(ctx.advisor.innerHTML, /Lower visible density to JB at Tuas/);
assert.match(ctx.advisor.innerHTML, /is-recommended/);
assert.doesNotMatch(ctx.advisor.innerHTML, /Glare|Contraflow|Uncertain|Limited view|Queue likely/);

// A visible last scan must never keep the recommendation from a matched pair.
ctx.checkpointTraffic.woodlands = {
  pending: true, cameras: [], singles: [], photoTime: Date.now(),
  previous: ctx.checkpointTraffic.woodlands
};
vm.runInContext("renderCheckpointAi()", ctx);
assert.match(ctx.panel.innerHTML, /Last AI scan 7:46 am SGT \(not live\)/);
assert.doesNotMatch(ctx.panel.innerHTML, /Heavy bike queue|ai-trend/);
assert.match(ctx.panel.innerHTML, /ai-dir-count">~60\+/);
assert.match(ctx.panel.innerHTML, /ai-dir-count">~10\+/);
assert.doesNotMatch(ctx.advisor.innerHTML, /is-recommended|Lower visible density/);

console.log("Simple Low/Medium/Heavy checkpoint summary test passed.");
