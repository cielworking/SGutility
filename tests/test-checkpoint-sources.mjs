import assert from "node:assert/strict";
import worker from "../workers/sgalerts-ai.js";
import fs from "node:fs";
import vm from "node:vm";

const base = "https://sgalerts.com/api/checkpoint-ai";
const ids = ["2701", "2702", "2704", "4703", "4712", "4713"];
const html = ids.map(id => `<img src="https://datamall.lta.gov.sg/trafficsmart/images/${id}_0913_20261218091400_d32dcd.jpg">`).join("");
const empty = { woodlands: { cameras: [] }, tuas: { cameras: [] }, last_updated: new Date().toISOString() };
globalThis.caches = { default: { match: async () => null, put: async () => {} } };
globalThis.fetch = async url => {
  if (url.includes("onemotoring")) return new Response(html);
  if (url.includes("github")) return Response.json(empty);
  if (url.includes("api.data")) return Response.json({ items: [{ cameras: [] }] });
  throw Error("image unavailable");
};
const run = path => worker.fetch(new Request(base + path), {}, { waitUntil() {} });
const response = await run("/cameras");
const payload = await response.json();
assert.equal(payload.items?.[0].cameras.length, 6);
assert.equal(payload.items[0].timestamp, "2026-12-18T09:14:00+08:00");
assert.equal(response.headers.get("Cache-Control"), "public, max-age=30, s-maxage=60");
assert.equal((await run("")).status, 502);
const newer = { camera_id: "2701", timestamp: "2026-12-18T01:16:00Z",
  image: "https://images.data.gov.sg/api/traffic-images/example.jpg" };
globalThis.fetch = async url => url.includes("onemotoring") ? new Response(html) :
  Response.json({ items: [{ cameras: [newer] }] });
const merged = await (await run("/cameras")).json();
assert.equal(merged.items[0].cameras.length, 6);
assert.equal(merged.items[0].cameras[0].image, newer.image);
assert.equal(merged.items[0].timestamp, "2026-12-18T09:16:00+08:00");
globalThis.fetch = async () => new Response("", { status: 503 });
assert.equal((await run("/cameras")).status, 502);

const js = fs.readFileSync("script.js", "utf8");
const stamp = new Date(Date.now() - 30000).toISOString();
const valid = { cameras: [{ camera_id: "4703", timestamp: stamp, count_quality: "preview", detected_vehicles: 4 }] };
const ctx = vm.createContext({
  document: { querySelector: () => null, querySelectorAll: () => [] }, window: {},
  setTimeout: () => 1, clearTimeout, AbortSignal, console,
  renderSummary() {}, renderGlance() {}, renderCheckpointAi() {}, renderCheckpoints() {}, updateTravelBriefing() {},
  checkpointData: {}, checkpointTraffic: null,
  fetch: async url => Response.json(url.endsWith("/cameras") ? payload :
    url.endsWith(".json") ? { ...empty, woodlands: valid } : { schema: 2, woodlands: valid, tuas: valid })
});
vm.runInContext(js.slice(js.indexOf("let laneExpiry"), js.indexOf("\n}", js.indexOf("async function refreshCheckpointData")) + 2), ctx);
await ctx.refreshCheckpointAi();
assert.equal(ctx.checkpointTraffic.tuas.pending, true);
assert.equal(ctx.checkpointTraffic.tuas.singles[0].id, "4703");
assert.match(ctx.checkpointTraffic.tuas.singles[0].levels[0], /4 vehicles detected/);
await ctx.refreshCheckpointData();
assert.equal(ctx.checkpointData.woodlands.length, 3);
assert.equal(ctx.checkpointData.tuas.length, 3);

ctx.checkpointData = {};
ctx.window.__checkpointImages = Promise.resolve(null);
ctx.fetch = async url => {
  if (url.includes("api.data.gov.sg")) return Response.json({ items: [{ cameras: [newer] }] });
  if (url === "./data/checkpoints.json") return Response.json({ tuas: payload.items[0].cameras.slice(3) });
  return Response.json({ schema: 2, woodlands: valid, tuas: valid });
};
await ctx.refreshCheckpointData();
assert.equal(ctx.checkpointData.woodlands[0].image, newer.image);
assert.equal(ctx.checkpointData.tuas.length, 3);
