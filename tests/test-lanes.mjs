import worker from "../workers/sgalerts-ai.js";
import assert from "node:assert/strict";
const camera = (camera_id, age = 1) => ({ camera_id, timestamp: new Date(Date.now() - age * 60000).toISOString(),
  towards_jb_bike_status: "Moderate", towards_sg_bike_status: "invalid", towards_jb: 11, towards_jb_status: "Smooth", towards_sg: 7, towards_sg_status: "Heavy", total_vehicles: 18 });
const payload = { schema: 2, woodlands: { cameras: [camera("2701", 31), camera("2702")], towards_sg: 14 },
  tuas: { cameras: [camera("4703"), {...camera("4713"), towards_jb_status:"Queue likely"}], towards_jb:22 }};
globalThis.fetch = async () => Response.json(payload);
const run = async () => (await worker.fetch(new Request("https://sgalerts.com/api/checkpoint-ai"), {}, {})).json();
const result = await run();
assert.equal(result.woodlands.cameras[0].towards_sg, null);
assert.equal(result.woodlands.cameras[1].towards_sg, 7);
assert.equal(result.woodlands.towards_sg, null);
assert.equal(result.tuas.cameras[1].towards_jb, null);
assert.equal(result.tuas.towards_jb, null);
assert.equal(result.tuas.cameras[0].timestamp, payload.tuas.cameras[0].timestamp);

assert.equal(result.woodlands.cameras[0].towards_jb_bike_status, "Uncertain");
assert.equal(result.woodlands.cameras[1].towards_jb_bike_status, "Moderate");
assert.equal(result.woodlands.cameras[1].towards_sg_bike_status, "Uncertain");
