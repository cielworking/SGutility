import worker from "../workers/sgalerts-ai.js";
import assert from "node:assert/strict";
const camera = (camera_id, age = 1) => ({
  camera_id,
  timestamp: new Date(Date.now() - age * 60000).toISOString(),
  towards_jb: 11,
  towards_sg: 7,
  total_vehicles: 18,
  counts: { car: 15, motorcycle: 3, bus: 0, truck: 0 },
});
const payload = {
  schema: 2,
  woodlands: { cameras: [camera("2701", 31), camera("2702")] },
  tuas: { cameras: [camera("4703"), camera("4713")] },
};
globalThis.fetch = async () => Response.json(payload);
const run = async () => (await worker.fetch(new Request("https://sgalerts.com/api/checkpoint-ai"), {}, {})).json();
const result = await run();
assert.equal(result.woodlands.cameras[0].towards_sg, null);
assert.equal(result.woodlands.cameras[1].towards_sg, 7);
assert.equal(result.woodlands.towards_sg, 7);
assert.equal(result.woodlands.towards_jb, 11);
assert.equal(result.woodlands.status, "Low");
assert.equal(result.tuas.towards_jb, 22);
assert.equal(result.tuas.towards_jb_status, "Medium");
assert.equal(result.tuas.cameras[0].timestamp, payload.tuas.cameras[0].timestamp);
