const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const script = fs.readFileSync("script.js", "utf8");
const source = script.slice(script.indexOf("function outboundCountNotice("), script.indexOf("function renderGlance()"));
const now = Date.parse("2026-12-13T20:01:00+08:00");
let clock = now;
let expiry;
class TestDate extends Date { static now() { return clock; } }
const navigator = { onLine: true };
const context = vm.createContext({
  Date: TestDate,
  navigator,
  clearTimeout: () => { expiry = undefined; },
  setTimeout: (fn, delay) => { expiry = {fn, delay}; return 1; },
  updateTravelBriefing: () => {},
  escapeHtml: s => String(s).replaceAll("<", "&lt;"),
  formatTimestamp: s => String(s),
  advisor: { innerHTML: "", querySelector: () => null },
  advisorWeatherLine: () => "",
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
woodlands.cameras.push({ camera_id: "2702", timestamp: CAM_TS });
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

const alternate = tuas.cameras[1];
Object.assign(alternate, { timestamp: CAM_TS, count_quality: "available", towards_jb: 33 });
vm.runInContext("renderCheckpointAi()", context);
assert.match(context.panel.innerHTML, /Cam 4703 only: Building up · ~30\+ towards JB/);
assert.doesNotMatch(context.advisor.innerHTML, /is-recommended|approach now/);
alternate.timestamp = "2026-12-13T19:57:30+08:00";
vm.runInContext("renderCheckpointAi()", context);
assert.doesNotMatch(context.panel.innerHTML, /Cam 4703 only/);
alternate.timestamp = CAM_TS;

delete tuas.towards_jb_count_reason;
tuas.towards_jb = 4;
tuas.total_vehicles = 11;
tuas.cameras[0].count_quality = "available";
vm.runInContext("renderCheckpointAi()", context);
assert.match(context.advisor.innerHTML, /is-recommended/);
assert.match(context.advisor.innerHTML, /approach now: Tuas Second Link/);
assert.doesNotMatch(context.panel.innerHTML, /Est\. mix| est\./);
assert.equal(expiry.delay, 25.5 * 60 * 1000);
const render = () => vm.runInContext("renderTravelAdvisor()", context);
const assertNoAdvice = reason => {
  assert.match(context.advisor.innerHTML, reason);
  assert.doesNotMatch(context.advisor.innerHTML, /is-recommended|approach now|Next AI scan/);
  assert.match(context.advisor.innerHTML, /Last recorded status/);
};
const old = ts => new Date(clock - ts * 60 * 1000).toISOString();
clock += 6 * 3600 * 1000;
expiry.fn();
assertNoAdvice(/out of date/);

clock = now;
navigator.onLine = false;
render();
assertNoAdvice(/offline/);
navigator.onLine = true;
render();
assert.match(context.advisor.innerHTML, /approach now/);

// A newer report timestamp and the other fresh frames don't rescue one old frame.
context.checkpointTraffic.last_updated = new Date(clock).toISOString();
tuas.cameras[0].timestamp = old(31);
render();
assertNoAdvice(/out of date/);
tuas.cameras[0].timestamp = old(22);
render();
assertNoAdvice(/taken too far apart/);

tuas.cameras[0].timestamp = "2026-12-13T19:56:30";
render();
assertNoAdvice(/could not be verified/);
tuas.cameras[0].timestamp = new Date(clock + 60000).toISOString();
render();
assertNoAdvice(/could not be verified/);
tuas.cameras[0].timestamp = CAM_TS;
const other = tuas.cameras.pop();
render();
assertNoAdvice(/incomplete/);
tuas.cameras.push(other);
render();
assert.match(context.advisor.innerHTML, /approach now/);
woodlands.towards_sg = 42;
woodlands.towards_sg_status = "Heavy";
woodlands.total_vehicles = 303;
context.panel.dataset.checkpointAi = "woodlands";
vm.runInContext("renderCheckpointAi()", context);
for (const html of [context.panel.innerHTML, context.advisor.innerHTML]) {
  assert.match(html, /Heavy \(Long queue · ~40\+\)/);
  assert.doesNotMatch(html, /~300\+|Est\. mix/);
}
woodlands.towards_sg = null;
vm.runInContext("renderCheckpointAi()", context);
assert.match(context.panel.innerHTML, /Reading unavailable/);
console.log("Checkpoint glare, freshness and inbound detection labels passed.");
context.shortClockSgt = () => "7:56 pm";
context.checkpointTraffic.schema = 2;
context.checkpointTraffic.tuas.schema = 2;
context.checkpointTraffic.woodlands.schema = 2;
Object.assign(tuas.cameras[0], {towards_jb_status:"Queue likely", towards_jb:987});
Object.assign(tuas.cameras[1], {towards_jb_status:"Uncertain", towards_jb:765, towards_sg_status:"Heavy", towards_sg:32});
context.panel.dataset.checkpointAi = "tuas";
vm.runInContext("renderCheckpointAi()", context);
assert.match(context.panel.innerHTML, /Queue likely/);
assert.match(context.panel.innerHTML, /Uncertain/);
assert.match(context.panel.innerHTML, /Long queue/);
assert.doesNotMatch(context.panel.innerHTML + context.advisor.innerHTML, /987|765|is-recommended/);
clock += 31 * 60000;
vm.runInContext("renderCheckpointAi()", context);
assert.doesNotMatch(context.panel.innerHTML, /Long queue/);

for (const [state, value, cue] of [
  ["Smooth", 14, "Light · ~10+"], ["Moderate", 7, "Building up · <10"],
  ["Heavy", 32, "Long queue · ~30+"], ["Queue likely", 89, "Headlights seen"], ["Uncertain", 99, "Check photo"]
]) {
  const reading = context.cameraReading({camera_id:"4703",timestamp:CAM_TS,towards_sg:value,
    towards_sg_status:state,towards_sg_bike_status:"Moderate"},false,now);
  assert.ok(reading.lanes.includes(cue.replace("<", "&lt;")), `expected ${cue} in ${reading.lanes}`);
  assert.match(reading.lanes, /To SG.*Bikes.*Building up/s);
  assert.doesNotMatch(reading.lanes, /detected| est\.|Est\. mix|Limited view/);
}
const hiddenBike = context.cameraReading({camera_id:"2701",timestamp:CAM_TS,towards_sg:49,
  towards_sg_status:"Heavy",towards_sg_bike_status:"Uncertain"},false,now);
assert.match(hiddenBike.lanes, /Long queue · ~40\+/);
assert.doesNotMatch(hiddenBike.lanes, /Bikes|Limited view|Uncertain/);
