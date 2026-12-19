const CORS = {
  "Access-Control-Allow-Origin": "https://sgalerts.com",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

const LOCATIONS = {
    "2701": [1.447023728, 103.7716543],
    "2702": [1.445554109, 103.7683397],
    "2704": [1.429588536, 103.769311],
    "4703": [1.348697862, 103.6350413],
    "4712": [1.341244001, 103.6439134],
    "4713": [1.347645829, 103.6366955],
};

const MODEL_VERSION = "v16-bike-flow";
const MAIN = {woodlands: ["2701", "2702"], tuas: ["4703", "4713"]};
const KNOWN = ["Smooth", "Moderate", "Heavy"];

function checkedGroup(group, ids, now) {
  const cameras = ids.map(camera_id => {
    const source = group?.cameras?.find(c => c.camera_id === camera_id);
    const timestamp = source?.timestamp;
    const age = now - Date.parse(timestamp);
    const fresh = typeof timestamp === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(timestamp) &&
      age >= 0 && age < 1800000;
    const cam = {camera_id, timestamp: timestamp || null, label: source?.label,
      count_quality: fresh ? source.count_quality : "stale"};
    for (const d of ["towards_jb", "towards_sg"]) {
      if (camera_id === "4713" && d === "towards_sg") continue;
      const status = source?.[d + "_status"];
      const known = fresh && KNOWN.includes(status) && Number.isSafeInteger(source[d]) && source[d] >= 0;
      const bikes = source?.[d + "_bike_status"];
      cam[d + "_bike_status"] = fresh && KNOWN.includes(bikes) &&
        !["glare", "contraflow"].includes(source.count_quality) ? bikes : "Uncertain";
      cam[d] = known ? source[d] : null;
      cam[d + "_status"] = known ? status : fresh && status === "Queue likely" ? status : "Uncertain";
    }
    return cam;
  });
  const result = {schema: 2, cameras, total_vehicles: null, counts: null, weighted_load: null};
  for (const d of ["towards_jb", "towards_sg"]) {
    const views = cameras.filter(cam => d in cam);
    const states = views.map(cam => cam[d + "_status"]);
    const complete = states.every(s => KNOWN.includes(s));
    result[d] = complete ? views.reduce((n, cam) => n + cam[d], 0) : null;
    result[d + "_status"] = complete ? KNOWN[Math.max(...states.map(s => KNOWN.indexOf(s)))] :
      states.includes("Queue likely") ? "Queue likely" : "Uncertain";
  }
  if (result.towards_jb !== null && result.towards_sg !== null) {
    result.total_vehicles = result.towards_jb + result.towards_sg;
    result.status = KNOWN[Math.max(KNOWN.indexOf(result.towards_jb_status), KNOWN.indexOf(result.towards_sg_status))];
    result.counts = group.counts ?? null;
    result.weighted_load = group.weighted_load ?? null;
  } else result.status = "Partial";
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
        last_updated: data.last_updated, source_mode: "yolox-github"};
      for (const [key, ids] of Object.entries(MAIN)) payload[key] = checkedGroup(data[key], ids, now);
      return Response.json(payload, {headers});
    } catch {
      return Response.json({ok: false, error: "Traffic readings unavailable"}, {status: 502, headers});
    }
  },
};
