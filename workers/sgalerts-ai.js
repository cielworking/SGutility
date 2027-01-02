const CORS = {
  "Access-Control-Allow-Origin": "https://sgalerts.com",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
};

const LOCATIONS = {
    "2701": [1.447023728, 103.7716543],
    "2702": [1.445554109, 103.7683397],
    "2704": [1.429588536, 103.769311],
    "4703": [1.348697862, 103.6350413],
    "4712": [1.341244001, 103.6439134],
    "4713": [1.347645829, 103.6366955],
};

const MODEL_VERSION = "v20-road-density";
const MAIN = {woodlands: ["2701", "2702"], tuas: ["4703", "4713"]};

function busiestLevel(...levels) {
  const rank = { Low: 0, Medium: 1, Heavy: 2 };
  const valid = levels.filter(l => l in rank);
  return valid.length ? valid.reduce((a, b) => (rank[b] > rank[a] ? b : a)) : "Unavailable";
}

function checkedGroup(group, ids, now) {
  const cameras = ids.map(camera_id => {
    const source = group?.cameras?.find(c => c.camera_id === camera_id);
    const timestamp = source?.timestamp;
    const age = now - Date.parse(timestamp);
    const fresh = typeof timestamp === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(timestamp) &&
      age >= 0 && age < 600000 && source.count_quality === "available" && !!source.density;
    const cam = {
      camera_id,
      timestamp: timestamp || null,
      label: source?.label,
      density: fresh ? source.density : null,
      counts: fresh ? source.counts : null,
      count_quality: fresh ? "available" : "stale",
    };
    for (const d of ["towards_jb", "towards_sg"]) {
      if (camera_id === "4713" && d === "towards_sg") continue;
      const val = source?.[d];
      const known = fresh && Number.isSafeInteger(val) && val >= 0;
      cam[d] = known ? val : null;
      cam[d + "_status"] = known ? busiestLevel(source.density[d]?.level) : "Unavailable";
    }
    return cam;
  });
  const usable = cameras.filter(c => c.count_quality === "available" && (c.towards_jb !== null || c.towards_sg !== null));
  const result = { schema: 2, cameras, total_vehicles: null, counts: group?.counts ?? null, weighted_load: group?.weighted_load ?? null };
  const times = usable.map(c => Date.parse(c.timestamp));
  if (usable.length !== ids.length || Math.max(...times) - Math.min(...times) > 180000 || usable.some(c => c.towards_jb_status === "Unavailable" ||
      (c.camera_id !== "4713" && c.towards_sg_status === "Unavailable"))) {
    result.counts = result.weighted_load = null;
    result.status = "Unavailable";
    result.towards_jb = null;
    result.towards_sg = null;
    result.towards_jb_status = "Unavailable";
    result.towards_sg_status = "Unavailable";
    return result;
  }
  const jb = usable.reduce((n, c) => n + (Number.isSafeInteger(c.towards_jb) ? c.towards_jb : 0), 0);
  const sg = usable.reduce((n, c) => n + (Number.isSafeInteger(c.towards_sg) ? c.towards_sg : 0), 0);
  const total = jb + sg;
  result.towards_jb = jb;
  result.towards_sg = sg;
  result.total_vehicles = total;
  result.towards_jb_status = busiestLevel(...usable.map(c => c.towards_jb_status));
  result.towards_sg_status = busiestLevel(...usable.map(c => c.towards_sg_status));
  result.status = busiestLevel(result.towards_jb_status, result.towards_sg_status);
  return result;
}

async function fetchLiveCheckpointCameras() {
  const frames = new Map();
  function merge(id, image, timestamp, source) {
    if (!Object.hasOwn(LOCATIONS, id) || typeof image !== "string" ||
        !/^https:\/\/(?:images\.data\.gov\.sg|datamall\.lta\.gov\.sg)\/[\w./-]+\.jpg$/.test(image)) return;
    if (typeof timestamp !== "string" || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(timestamp)) return;
    const time = Date.parse(timestamp);
    if (!Number.isFinite(time) || time <= (frames.get(id)?.time ?? 0)) return;
    const [latitude, longitude] = LOCATIONS[id];
    const sgt = new Date(time + 8 * 3600000).toISOString().slice(0, 19) + "+08:00";
    frames.set(id, { time, source, camera: { camera_id: id, image, timestamp: sgt, location: { latitude, longitude } } });
  }

  const [lta, gov] = await Promise.allSettled([
    fetch("https://onemotoring.lta.gov.sg/content/onemotoring/home/driving/traffic_information/traffic-cameras.html", { signal: AbortSignal.timeout(8000) })
      .then(r => r.ok ? r.text() : ""),
    fetch("https://api.data.gov.sg/v1/transport/traffic-images", { signal: AbortSignal.timeout(8000) })
      .then(r => r.ok ? r.json() : null),
  ]);
  const pattern = /src\s*=\s*["'](https:\/\/datamall\.lta\.gov\.sg\/trafficsmart\/images\/(\d{4})_\d{4}_(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)(\d\d)_[a-f0-9]+\.jpg)["']/gi;
  for (const [, image, id, y, m, d, h, min, sec] of (lta.value || "").matchAll(pattern)) {
    merge(id, image, y + "-" + m + "-" + d + "T" + h + ":" + min + ":" + sec + "+08:00", "LTA OneMotoring");
  }
  const fallback = gov.value?.items?.[0]?.cameras;
  if (Array.isArray(fallback)) {
    for (const cam of fallback) merge(String(cam?.camera_id), cam?.image, cam?.timestamp, "data.gov.sg");
  }
  if (!frames.size) throw Error("No checkpoint frames available");
  const selected = [...frames.values()];
  const cameras = selected.map(row => row.camera).sort((a, b) => a.camera_id.localeCompare(b.camera_id));
  const timestamp = cameras.map(cam => cam.timestamp).sort().pop();
  const source = [...new Set(selected.map(row => row.source))].join(" + ");
  return { items: [{ timestamp, cameras }], source };
}

export default {
  // Cloudflare Cron Trigger (*/15 * * * *): reliably dispatches GitHub Actions workflows
  // because GitHub's native `on: schedule` cron gets throttled to 8-10 hour gaps.
  async scheduled(_event, env, _ctx) {
    const token = String(env.GH_WORKFLOW_TOKEN || "").trim();
    if (!token) return;
    const headers = {
      Authorization: "Bearer " + token,
      Accept: "application/vnd.github+json",
      "User-Agent": "sgalerts-ai-worker",
      "Content-Type": "application/json",
    };
    const workflows = ["checkpoint-traffic.yml", "sync-telegram-lanes.yml"];
    await Promise.allSettled(
      workflows.map((wf) =>
        fetch(`https://api.github.com/repos/cielworking/SGutility/actions/workflows/${wf}/dispatches`, {
          method: "POST",
          headers,
          body: JSON.stringify({ ref: "main" }),
        })
      )
    );
  },

  async fetch(request, env, ctx) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS });
    }
    const url = new URL(request.url);
    // Public camera metadata only. No AI or GitHub requests on this path.
    if (url.pathname === "/api/checkpoint-ai/cameras") {
      if (request.method !== "GET") return new Response(null, { status: 405, headers: { ...CORS, Allow: "GET, OPTIONS" } });
      try {
        return Response.json(await fetchLiveCheckpointCameras(), {
          headers: { ...CORS, "Cache-Control": "public, max-age=30, s-maxage=60" },
        });
      } catch {
        return Response.json({ error: "Camera feeds unavailable" }, {
          status: 502, headers: { ...CORS, "Cache-Control": "no-store" },
        });
      }
    }
    if (request.method !== "GET") return new Response(null, {status: 405, headers: CORS});
    const headers = {...CORS, "Cache-Control": "no-store", "X-AI-Cache": "GITHUB-YOLOX"};
    try {
      const source = await fetch("https://raw.githubusercontent.com/cielworking/SGutility/main/data/checkpoint-traffic.json", {
        cf: {cacheTtl: 45, cacheEverything: true}, signal: AbortSignal.timeout(8000)
      });
      if (!source.ok) throw Error();
      const data = await source.json();
      if (data.schema !== 2 || !data.woodlands || !data.tuas) throw Error();
      const now = Date.now();
      const payload = {schema: 2, ok: true, model_version: MODEL_VERSION, model: data.model,
        last_updated: data.last_updated, source_mode: "dfine-github"};
      for (const [key, ids] of Object.entries(MAIN)) payload[key] = checkedGroup(data[key], ids, now);
      return Response.json(payload, {headers});
    } catch {
      return Response.json({ok: false, error: "Traffic readings unavailable"}, {status: 502, headers});
    }
  },
};
