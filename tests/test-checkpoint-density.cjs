const fs = require("node:fs");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const path = require("node:path");
const source = file => fs.readFileSync(path.join(__dirname, "..",file), "utf8");
function functions(file, from, to, exports, globals = {}) {
  const text = source(file);
  const a = text.indexOf(from), b = text.indexOf(to, a);
  assert(a >= 0 && b > a);
  return vm.runInNewContext(text.slice(a,b) + "\n(" + exports + ")", globals);
}
const match = functions("script.js","const approachIds", "function syncTraffic", "matchingScan");
const summary = functions("script.js","function busiestLevel","const ROUTE_MAP_URLS","summarizeCheckpoint");
const worker = functions("workers/sgalerts-ai.js","function busiestLevel","export default", "checkedGroup");
const now = Date.parse("2026-12-22T17:51:02+08:00");
const stamp = age => new Date(now - age * 1000).toISOString();
const ids = ["2701","2702"];
function sample(age) {
  return {schema:2,woodlands:{towards_jb:56,towards_sg:48,cameras:ids.map((camera_id,i)=>({
    camera_id,timestamp:stamp(age), count_quality:"available",towards_jb:i?44:12,towards_sg:i?10:38,
    density:{towards_jb:{level:"Low"},towards_sg:{level:"Medium"}}
  }))}};
}
const photos = new Map(ids.map(id=>[id,now]));
const read = (...feeds) => match("woodlands",feeds,photos,now);
assert(read(sample(840)).pending);
assert.equal(read(sample(840)).previous.oldest, now - 840000);
assert.equal(read(sample(1800)).previous, null);
assert.equal(summary(read(sample(840))).total, null);
assert(read(sample(1)).pending);
assert(match("woodlands",[sample(600)],new Map(),now).pending);
assert(match("woodlands",[sample(-5)],new Map(),now).pending);
const fresh = sample(0);
const group = read(sample(840),fresh);
assert.equal(summary(group).jbLevel,"Low");
assert.equal(summary(group).sgLevel,"Medium");
assert.equal(worker(group,ids,now).towards_jb_status,"Low");
assert.equal(worker(group,ids,now+600000).status,"Unavailable");
fresh.woodlands.cameras[1].density.towards_jb.level = "Heavy";
assert.equal(summary(read(fresh)).jbLevel,"Heavy");
fresh.woodlands.cameras[1].timestamp = stamp(61);
assert.equal(worker(fresh.woodlands,ids,now).towards_jb_status,"Heavy");
fresh.woodlands.cameras[1].timestamp = stamp(181);
assert(read(fresh).pending);
assert.equal(worker(fresh.woodlands,ids,now).status,"Unavailable");
fresh.woodlands.cameras.pop();
assert(read(fresh).pending);
assert.equal(read(fresh).singles.length, 1);
assert.equal(read(fresh).singles[0].id, "2701");
assert.equal(read(sample(840)).singles.length, 0);
const preview = sample(0);
Object.assign(preview.woodlands.cameras[0], {count_quality:"preview",density:null,detected_vehicles:8});
assert(read(preview).pending);
assert.match(read(preview).singles[0].levels[0], /8 vehicles detected/);
assert.equal(summary(read(preview)).total,null);
const legacy = sample(0);
delete legacy.woodlands.cameras[0].density;
assert(read(legacy).pending);

// Reproduce the 17:46 Woodlands scan after the camera photos move on.
const panel = functions("script.js", "function simpleSummaryHtml", "function renderTravelAdvisor", "simpleSummaryHtml", {
  summarizeCheckpoint: summary, escapeHtml: String,
  roughCount: functions("script.js", "function roughCount", "function laneCue", "roughCount"),
  shortClockSgt: functions("script.js", "function shortClockSgt", "function psiBandLabel", "shortClockSgt"),
  scanLifetime: 600000, Date: class extends Date { static now() { return now; } }
});
const earlier = sample(300);
earlier.woodlands.cameras[0].density.towards_sg.level = "Heavy";
const pending = read(earlier);
const html = panel(pending, "Woodlands");
assert.match(html, /Last AI scan 5:46\s+pm SGT \(not live\)/);
assert.match(html, /Towards JB<\/strong>.*is-low">Low.*ai-dir-count">~50\+/);
assert.match(html, /Towards SG<\/strong>.*is-heavy">Heavy.*ai-dir-count">~40\+/);
assert.match(html, /photos are newer/);
assert.doesNotMatch(html, /<details|Waiting for|ai-trend/);
assert.equal(summary(pending).total, null);
const partial = match("woodlands", [earlier], new Map([["2701",now],["2702",now-300000]]), now);
assert.match(panel(partial, "Woodlands"), /Camera 2702 only/);
assert.doesNotMatch(panel(partial, "Woodlands"), /Towards JB|Last AI scan/);
assert.doesNotMatch(panel(read(sample(1800)), "Woodlands"), /Last AI scan|Towards JB/);

async function checkFeeds() {
  let finishSlow;
  const slow = new Promise(resolve => { finishSlow = resolve; });
  const feeds = [];
  const ctx = {
    trafficFeeds: feeds, latestAiRefresh: 0, AbortSignal: {},
    fetch: url => url.startsWith("/data/") ? {ok:true, json:()=>earlier} : slow,
    syncTraffic: () => { ctx.result = read(...feeds); }
  };
  const refresh = functions("script.js", "async function refreshCheckpointAi", "async function refreshCheckpointData", "refreshCheckpointAi", ctx);
  const first = refresh();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(ctx.result.previous.oldest, now - 300000);
  ctx.fetch = () => ({ok:true, json:()=>sample(0)});
  await refresh();
  assert.equal(ctx.result.oldest, now);
  finishSlow({ok:true, json:()=>earlier});
  await first;
  assert.equal(feeds[1].woodlands.cameras[0].timestamp, stamp(0));
  ctx.fetch = () => { throw Error("Offline"); };
  await refresh();
  assert.equal(read(...feeds).oldest, now);
  assert.equal(match("woodlands",feeds,photos,now+1800000).previous, null);
}
checkFeeds().then(() => console.log("Checkpoint freshness and camera density tests passed."))
  .catch(error => { console.error(error); process.exitCode = 1; });
