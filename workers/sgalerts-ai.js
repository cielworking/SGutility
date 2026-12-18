const CORS = {
  "Access-Control-Allow-Origin": "https://sgalerts.com",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

const VEHICLE_MAP = {
  car: "car",
  motorcycle: "motorcycle",
  motorbike: "motorcycle",
  bicycle: "motorcycle",
  bus: "bus",
  truck: "truck",
};

const CAMERA_ZONES = {
  "2701": {
    name: "Woodlands Causeway",
    zones: {
      // Upper-left carriageway above the Causeway central concrete median: outbound traffic heading UP-RIGHT to Johor Bahru
      towards_jb: [[230, 955], [1920, 155], [1920, 245], [470, 1069]],
      // Lower-right carriageway & motorcycle lane between central median and KTM railway fence: inbound DOWN-LEFT to Woodlands (SG)
      towards_sg: [[470, 1069], [1920, 245], [1920, 385], [735, 1069]],
    },
  },
  "2702": {
    name: "Woodlands Checkpoint / BKE",
    zones: {
      towards_jb: [[440, 0], [560, 0], [660, 260], [1920, 400], [1920, 1069], [1230, 1069], [1060, 780], [820, 550], [520, 330], [440, 180]],
      towards_sg: [[300, 0], [425, 0], [470, 350], [520, 860], [310, 860]],
    },
  },
  "4703": {
    name: "Tuas Second Link",
    zones: {
      towards_sg: [[185, 0], [1200, 0], [1920, 320], [1920, 650], [1320, 420], [700, 175]],
      towards_jb: [[0, 0], [185, 0], [700, 175], [1320, 420], [1760, 580], [1720, 880], [1160, 950], [750, 920], [200, 1040], [0, 1040], [0, 680], [650, 480], [680, 350], [0, 130]],
    },
    // Weekday morning & coned contraflow: orange cones split the viaduct so outer/middle lanes carry JB->SG traffic
    contraflow_zones: {
      towards_sg: [[185, 0], [1920, 0], [1920, 860], [1760, 840], [1560, 745], [1320, 565], [1020, 415], [720, 285], [460, 185], [185, 65]],
      towards_jb: [[0, 0], [185, 0], [185, 65], [460, 185], [720, 285], [1020, 415], [1320, 565], [1560, 745], [1760, 840], [1720, 880], [1160, 950], [750, 920], [200, 1040], [0, 1040], [0, 680], [650, 480], [680, 350], [0, 130]],
    },
  },
  "4713": {
    name: "Tuas Checkpoint (Outbound to Johor)",
    zones: {
      // Right-hand JOHOR viaduct + bottom horizontal motorcycle approach lane (excludes left AYE ramp & median barrier blocks)
      towards_jb: [[1180, 20], [1860, 20], [1920, 480], [1920, 910], [0, 910], [0, 770], [1640, 770], [1640, 650], [1380, 620], [1200, 560]],
    },
  },
};

const MODEL_VERSION = "v14-yolox-detr-calibrated";

function isTuasContraflow(isoTs) {
  const d = isoTs ? new Date(isoTs) : new Date();
  const sgt = new Date(d.getTime() + 8 * 3600 * 1000);
  const day = sgt.getUTCDay(); // 0=Sun, 1=Mon .. 6=Sat
  const hour = sgt.getUTCHours() + sgt.getUTCMinutes() / 60;
  // Weekday morning peak (Mon-Fri 05:00-10:00 SGT) + Sunday evening/night return peak (Sun 15:00-24:00, Mon 00:00-01:00 SGT)
  return (
    (day >= 1 && day <= 5 && hour >= 5.0 && hour < 10.0) ||
    (day === 0 && hour >= 15.0) ||
    (day === 1 && hour < 1.0)
  );
}

function pointInPoly(x, y, poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    const intersect = ((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / ((yj - yi) || 1e-9) + xi);
    if (intersect) inside = !inside;
  }
  return inside;
}

function classifyDirection(camId, cx, cy, isoTs) {
  const cfg = CAMERA_ZONES[camId];
  if (!cfg) return "other";
  const zones = (cfg.contraflow_zones && isTuasContraflow(isoTs)) ? cfg.contraflow_zones : cfg.zones;
  for (const [dir, poly] of Object.entries(zones)) {
    if (pointInPoly(cx, cy, poly)) return dir;
  }
  return "ignored";
}

function iou(a, b) {
  const ix1 = Math.max(a.xmin, b.xmin), iy1 = Math.max(a.ymin, b.ymin);
  const ix2 = Math.min(a.xmax, b.xmax), iy2 = Math.min(a.ymax, b.ymax);
  const inter = Math.max(0, ix2 - ix1) * Math.max(0, iy2 - iy1);
  if (!inter) return 0;
  const areaA = (a.xmax - a.xmin) * (a.ymax - a.ymin);
  const areaB = (b.xmax - b.xmin) * (b.ymax - b.ymin);
  return inter / (areaA + areaB - inter + 1e-6);
}

function nms(dets, thresh = 0.42) {
  const sorted = [...dets].sort((a, b) => b.score - a.score);
  const keep = [];
  for (const d of sorted) {
    if (keep.every(k => iou(k.box, d.box) <= thresh)) keep.push(d);
  }
  return keep;
}

function loadLevel(score, smoothMax = 15, modMax = 27) {
  if (score <= smoothMax) return "Smooth";
  if (score <= modMax) return "Moderate";
  return "Heavy";
}

function getJpegDimensions(bytes) {
  let i = 2;
  while (i + 9 < bytes.length) {
    if (bytes[i] !== 0xff) {
      i += 1;
      continue;
    }
    const marker = bytes[i + 1];
    if (marker >= 0xc0 && marker <= 0xc3) {
      const h = (bytes[i + 5] << 8) | bytes[i + 6];
      const w = (bytes[i + 7] << 8) | bytes[i + 8];
      if (w > 0 && h > 0) return { width: w, height: h };
    }
    const len = (bytes[i + 2] << 8) | bytes[i + 3];
    if (len < 2) break;
    i += 2 + len;
  }
  return { width: 1920, height: 1080 };
}

async function detectCameraDetr(env, cam) {
  const imgRes = await fetch(cam.image);
  if (!imgRes.ok) throw new Error("Failed image " + cam.camera_id);
  const buf = await imgRes.arrayBuffer();
  const bytes = new Uint8Array(buf);
  const { width: imgW, height: imgH } = getJpegDimensions(bytes);
  const detrScale = Math.min(800 / Math.min(imgW, imgH), 1333 / Math.max(imgW, imgH));
  const detrW = Math.max(1, Math.round(imgW * detrScale));
  const detrH = Math.max(1, Math.round(imgH * detrScale));

  const detections = await env.AI.run("@cf/facebook/detr-resnet-50", { image: [...bytes] });
  const list = Array.isArray(detections) ? detections : (detections?.result || []);

  const candidateBoxes = [];
  for (const det of list) {
    const score = Number(det.score || 0);
    const label = VEHICLE_MAP[String(det.label || "").toLowerCase()];
    if (!label || !det.box) continue;
    const minScore = label === "motorcycle" ? 0.16 : 0.25;
    if (score < minScore) continue;
    const { xmin, ymin, xmax, ymax } = det.box;
    const isNorm = xmax <= 1.05 && ymax <= 1.05;
    const scaleX = isNorm ? 1920 : (1920 / detrW);
    const scaleY = isNorm ? 1069 : (1069 / detrH);
    const box = {
      xmin: Number(xmin) * scaleX,
      ymin: Number(ymin) * scaleY,
      xmax: Number(xmax) * scaleX,
      ymax: Number(ymax) * scaleY,
    };
    const area = (box.xmax - box.xmin) * (box.ymax - box.ymin);
    if (area > 0.08 * 1920 * 1069) continue;
    candidateBoxes.push({ label, score, box });
  }

  const kept = nms(candidateBoxes, 0.42);
  const counts = { car: 0, motorcycle: 0, bus: 0, truck: 0 };
  const dir = { towards_jb: 0, towards_sg: 0 };
  let wJb = 0, wSg = 0;

  for (const det of kept) {
    const cx = (det.box.xmin + det.box.xmax) / 2;
    const cy = (det.box.ymin + det.box.ymax) / 2;
    const d = classifyDirection(String(cam.camera_id), cx, cy, cam.timestamp);
    if (d !== "towards_jb" && d !== "towards_sg") continue;

    counts[det.label] += 1;
    dir[d] += 1;
    const w = det.label === "motorcycle" ? 0.5 : (det.label === "bus" || det.label === "truck") ? 2.0 : 1.0;
    if (d === "towards_jb") wJb += w;
    else wSg += w;
  }

  return {
    camera_id: String(cam.camera_id),
    label: CAMERA_ZONES[cam.camera_id]?.name || ("Camera " + cam.camera_id),
    timestamp: cam.timestamp,
    total_vehicles: counts.car + counts.motorcycle + counts.bus + counts.truck,
    towards_jb: dir.towards_jb,
    towards_sg: dir.towards_sg,
    counts,
    wJb,
    wSg,
  };
}

function summarizeGroup(camResults) {
  const counts = { car: 0, motorcycle: 0, bus: 0, truck: 0 };
  let jb = 0, sg = 0, wJb = 0, wSg = 0;
  for (const c of camResults) {
    for (const k of Object.keys(counts)) counts[k] += c.counts[k];
    jb += c.towards_jb;
    sg += c.towards_sg;
    wJb += c.wJb;
    wSg += c.wSg;
  }
  const wTotal = counts.car + 0.5 * counts.motorcycle + 2.0 * (counts.bus + counts.truck);
  return {
    status: loadLevel(Math.max(wJb, wSg), 15, 27),
    towards_jb_status: loadLevel(wJb, 15, 27),
    towards_sg_status: loadLevel(wSg, 15, 27),
    total_vehicles: counts.car + counts.motorcycle + counts.bus + counts.truck,
    weighted_load: Math.round(wTotal * 10) / 10,
    towards_jb: jb,
    towards_sg: sg,
    counts,
    cameras: camResults.map(({ wJb: _a, wSg: _b, ...rest }) => rest),
  };
}

function getLatestCamTs(data) {
  const cams = [...(data?.woodlands?.cameras || []), ...(data?.tuas?.cameras || [])];
  const stamps = cams.map(c => c.timestamp).filter(Boolean).sort();
  return stamps.pop() || data?.last_updated || "";
}

const LOCATIONS = {
    "2701": [1.447023728, 103.7716543],
    "2702": [1.445554109, 103.7683397],
    "2704": [1.429588536, 103.769311],
    "4703": [1.348697862, 103.6350413],
    "4712": [1.341244001, 103.6439134],
    "4713": [1.347645829, 103.6366955],
};

function hasFrames(data) {
  return ["woodlands", "tuas"].every(key => {
    const group = data?.[key];
    return group?.status !== "Unavailable" && Array.isArray(group?.cameras) &&
      group.cameras.some(cam => !cam?.error && Date.parse(cam?.timestamp));
  });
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
    const force = url.searchParams.get("refresh") === "1";
    const cacheKey = new Request(url.origin + "/api/checkpoint-ai", { method: "GET" });
    const cache = caches.default;

    const cachedResp = await cache.match(cacheKey);
    let cachedData = null;
    if (cachedResp) {
      try {
        cachedData = await cachedResp.clone().json();
        if (!hasFrames(cachedData)) cachedData = null;
      } catch {}
    }

    if (!force && cachedResp && cachedData?.model_version === MODEL_VERSION) {
      return cachedResp;
    }

    let ghData = null;
    try {
      const ghRes = await fetch("https://raw.githubusercontent.com/cielworking/SGutility/main/data/checkpoint-traffic.json", {
        cf: { cacheTtl: 45, cacheEverything: true },
      });
      if (ghRes.ok) ghData = await ghRes.json();
      if (!hasFrames(ghData)) ghData = null;
    } catch {}

    try {
      const ltaData = await fetchLiveCheckpointCameras();
      const allCams = ltaData?.items?.[0]?.cameras || [];
      const byId = Object.fromEntries(allCams.map(c => [String(c.camera_id), c]));

      const targetIds = ["2701", "2702", "4703", "4713"];
      const picked = targetIds.map(id => byId[id]).filter(Boolean);
      const latestTs = picked.map(c => c.timestamp).filter(Boolean).sort().pop() || new Date().toISOString();

      // 1. If GitHub Actions YOLOX-M + SAHI is within 30 minutes of LTA's live frame, serve YOLOX-M at 0 Neurons
      const ghCamTs = getLatestCamTs(ghData);
      const ageMs = (Date.parse(latestTs) || 0) - (Date.parse(ghCamTs) || 0);
      if (ghData?.woodlands && ghData?.tuas && ageMs <= 30 * 60 * 1000) {
        const payload = { ...ghData, ok: true, model_version: MODEL_VERSION, source_mode: "yolox-github" };
        const resp = new Response(JSON.stringify(payload), {
          status: 200,
          headers: {
            ...CORS,
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "public, max-age=20, s-maxage=90",
            "X-AI-Cache": "GITHUB-YOLOX-FRESH",
          },
        });
        ctx.waitUntil(cache.put(cacheKey, resp.clone()));
        return resp;
      }

      // 2. If edge cache already ran DETR on this exact LTA frame timestamp, serve edge cache at 0 Neurons
      if (cachedData && cachedData.ok && getLatestCamTs(cachedData) === latestTs && cachedData.model_version === MODEL_VERSION) {
        return new Response(JSON.stringify(cachedData), {
          status: 200,
          headers: {
            ...CORS,
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "public, max-age=20, s-maxage=90",
            "X-AI-Cache": "HIT-SAME-TS",
          },
        });
      }

      // 3. GitHub cron lagged >8 min behind live camera: run real-time DETR-ResNet-50 bounding-box detector (~7 Neurons, zero VLM hallucination)
      if (!picked.some(cam => cam.camera_id.startsWith("27")) || !picked.some(cam => cam.camera_id.startsWith("47"))) {
        throw Error("Incomplete checkpoint coverage");
      }
      const results = await Promise.all(picked.map(cam => detectCameraDetr(env, cam)));
      const woodlands = summarizeGroup(results.filter(r => r.camera_id === "2701" || r.camera_id === "2702"));
      const tuas = summarizeGroup(results.filter(r => r.camera_id === "4703" || r.camera_id === "4713"));

      const payload = {
        ok: true,
        model_version: MODEL_VERSION,
        model: "COCO Bounding-Box Detector (DETR-ResNet-50 live fallback)",
        source_mode: "detr-live-fallback",
        last_updated: latestTs,
        woodlands,
        tuas,
      };

      const resp = new Response(JSON.stringify(payload), {
        status: 200,
        headers: {
          ...CORS,
          "Content-Type": "application/json; charset=utf-8",
          "Cache-Control": "public, max-age=20, s-maxage=90",
          "X-AI-Cache": "MISS-DETR-LIVE",
        },
      });
      ctx.waitUntil(cache.put(cacheKey, resp.clone()));
      return resp;
    } catch (err) {
      const fallback = (cachedData && cachedData.woodlands) ? cachedData : ghData;
      if (fallback && fallback.woodlands) {
        return new Response(JSON.stringify({ ...fallback, ok: true, model_version: MODEL_VERSION }), {
          status: 200,
          headers: { ...CORS, "Content-Type": "application/json; charset=utf-8", "X-AI-Cache": "FALLBACK" },
        });
      }
      return new Response(JSON.stringify({ ok: false, error: String(err) }), {
        status: 502,
        headers: { ...CORS, "Content-Type": "application/json; charset=utf-8" },
      });
    }
  },
};
