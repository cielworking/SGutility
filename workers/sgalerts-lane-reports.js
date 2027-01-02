const CORS = {
  "Access-Control-Allow-Origin": "https://sgalerts.com",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Authorization",
};

const SYNC_INTERVAL_MINS = 15;

const VALID_CODES = {
  WLFC: { checkpoint: "woodlands", lane: "WL", status: "fc" },
  WLNFC: { checkpoint: "woodlands", lane: "WL", status: "nfc" },
  WRFC: { checkpoint: "woodlands", lane: "WR", status: "fc" },
  WRNFC: { checkpoint: "woodlands", lane: "WR", status: "nfc" },
  TLFC: { checkpoint: "tuas", lane: "TL", status: "fc" },
  TLNFC: { checkpoint: "tuas", lane: "TL", status: "nfc" },
  TRFC: { checkpoint: "tuas", lane: "TR", status: "fc" },
  TRNFC: { checkpoint: "tuas", lane: "TR", status: "nfc" },
};

const LANES = {
  WL: { checkpoint: "woodlands", label: "Woodlands Left", zone: "Zones 3 & 4", fcCode: "WLFC", nfcCode: "WLNFC" },
  WR: { checkpoint: "woodlands", label: "Woodlands Right", zone: "Zones 1 & 2", fcCode: "WRFC", nfcCode: "WRNFC" },
  TL: { checkpoint: "tuas", label: "Tuas Left", zone: "D2", fcCode: "TLFC", nfcCode: "TLNFC" },
  TR: { checkpoint: "tuas", label: "Tuas Right", zone: "D1", fcCode: "TRFC", nfcCode: "TRNFC" },
};

const RECENT_WINDOW_MS = 90 * 60 * 1000; // 90 minutes
const COOLDOWN_SECONDS = 600; // 10 minutes per lane per device
const MAX_REPORTS_PER_DAY = 500;

function getSgtDateInfo(nowMs = Date.now()) {
  const sgtMs = nowMs + 8 * 3600 * 1000;
  const d = new Date(sgtMs);
  const y = d.getUTCFullYear();
  const m = String(d.getUTCMonth() + 1).padStart(2, "0");
  const day = String(d.getUTCDate()).padStart(2, "0");
  const dateKey = `${y}-${m}-${day}`;
  const todayStartSgtMs = Date.UTC(y, d.getUTCMonth(), d.getUTCDate(), 0, 0, 0) - 8 * 3600 * 1000;
  const nextMidnightSgtMs = Date.UTC(y, d.getUTCMonth(), d.getUTCDate() + 1, 0, 0, 0) - 8 * 3600 * 1000;
  const ttlSeconds = Math.max(120, Math.ceil((nextMidnightSgtMs - nowMs) / 1000) + 60);
  return { dateKey, todayStartSgtMs, ttlSeconds };
}

function constantTimeEqual(a, b) {
  const strA = String(a || "");
  const strB = String(b || "");
  if (!strA || strA.length !== strB.length) return false;
  let diff = 0;
  for (let i = 0; i < strA.length; i++) {
    diff |= strA.charCodeAt(i) ^ strB.charCodeAt(i);
  }
  return diff === 0;
}

function isAuthorizedIngest(request, env) {
  const secret = String(env.LANE_INGEST_SECRET || "").trim();
  if (!secret) return false;
  const auth = String(request.headers.get("Authorization") || "").trim();
  if (!auth.startsWith("Bearer ")) return false;
  return constantTimeEqual(auth.slice(7).trim(), secret);
}

async function hashIp(ip, salt) {
  const data = new TextEncoder().encode(`${ip}|${salt}`);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest).slice(0, 8))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function summarize(reports, nowMs, dateKey, syncMeta = null, includeInternal = false) {
  const cutoff = nowMs - RECENT_WINDOW_MS;
  const lanes = {};

  for (const [laneId, meta] of Object.entries(LANES)) {
    let todayFc = 0, todayNfc = 0;
    let recentFc = 0, recentNfc = 0;
    let latest = null;
    let lastFcTs = null;
    let lastNfcTs = null;
    const laneEvents = [];

    for (const item of reports) {
      const spec = VALID_CODES[item.code];
      if (!spec || spec.lane !== laneId) continue;
      if (spec.status === "fc") {
        todayFc++;
        if (!lastFcTs || item.ts > lastFcTs) lastFcTs = item.ts;
      } else {
        todayNfc++;
        if (!lastNfcTs || item.ts > lastNfcTs) lastNfcTs = item.ts;
      }
      if (item.ts >= cutoff) {
        if (spec.status === "fc") recentFc++;
        else recentNfc++;
      }
      if (!latest || item.ts > latest.ts) {
        latest = { code: item.code, status: spec.status, ts: item.ts };
      }
      laneEvents.push({ code: item.code, status: spec.status, ts: item.ts });
    }

    laneEvents.sort((a, b) => Number(b.ts || 0) - Number(a.ts || 0));

    const todayTotal = todayFc + todayNfc;
    const recentTotal = recentFc + recentNfc;
    lanes[laneId] = {
      ...meta,
      today: {
        fc: todayFc,
        nfc: todayNfc,
        total: todayTotal,
        fc_pct: todayTotal ? Math.round((todayFc / todayTotal) * 100) : 0,
        nfc_pct: todayTotal ? Math.round((todayNfc / todayTotal) * 100) : 0,
      },
      recent_90m: {
        fc: recentFc,
        nfc: recentNfc,
        total: recentTotal,
        fc_pct: recentTotal ? Math.round((recentFc / recentTotal) * 100) : 0,
        nfc_pct: recentTotal ? Math.round((recentNfc / recentTotal) * 100) : 0,
      },
      latest,
      last_fc_ts: lastFcTs,
      last_nfc_ts: lastNfcTs,
      recent_log: laneEvents.slice(0, 8),
    };
  }

  const sync = syncMeta && syncMeta.last_synced_at
    ? {
        last_synced_at: syncMeta.last_synced_at,
        interval_mins: SYNC_INTERVAL_MINS,
        ...(includeInternal
          ? {
              last_tg_msg_id: Number(syncMeta.last_tg_msg_id || 0),
              last_tg_msg_ids: syncMeta.last_tg_msg_ids || {},
            }
          : {}),
      }
    : includeInternal
      ? { last_synced_at: null, interval_mins: SYNC_INTERVAL_MINS, last_tg_msg_id: 0, last_tg_msg_ids: {} }
      : null;

  return {
    date_sgt: dateKey,
    recent_window_mins: 90,
    resets_at: "00:00 SGT daily",
    updated_at: new Date(nowMs).toISOString(),
    sync,
    lanes,
  };
}

function jsonResponse(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      "X-Frame-Options": "DENY",
      "Referrer-Policy": "no-referrer",
      ...CORS,
    },
  });
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS });
    }

    const nowMs = Date.now();
    const { dateKey, todayStartSgtMs, ttlSeconds } = getSgtDateInfo(nowMs);
    const kvKey = `reports:${dateKey}`;
    const syncKey = `sync:${dateKey}`;
    const hasAuthHeader = Boolean(request.headers.get("Authorization"));
    const authorized = hasAuthHeader && isAuthorizedIngest(request, env);

    if (request.method === "GET") {
      const [raw, syncMeta] = await Promise.all([
        env.LANE_REPORTS.get(kvKey, "json"),
        env.LANE_REPORTS.get(syncKey, "json"),
      ]);
      const list = Array.isArray(raw) ? raw : [];
      return jsonResponse(summarize(list, nowMs, dateKey, syncMeta, authorized));
    }

    if (request.method === "POST") {
      let body = {};
      try {
        body = await request.json();
      } catch {
        return jsonResponse({ error: "Invalid JSON body" }, 400);
      }

      // Authenticated batch ingest from cloud Telegram sync workflow
      if (body.mode === "batch_ingest" || hasAuthHeader) {
        if (!authorized) {
          return jsonResponse({ error: "Unauthorized" }, 401);
        }

        const [raw, prevSync] = await Promise.all([
          env.LANE_REPORTS.get(kvKey, "json"),
          env.LANE_REPORTS.get(syncKey, "json"),
        ]);
        const list = Array.isArray(raw) ? raw : [];
        const seenMsgKeys = new Set();
        for (const item of list) {
          if (!item) continue;
          if (item.msg_key) seenMsgKeys.add(String(item.msg_key));
          else if (Number.isFinite(Number(item.msg_id)) && Number(item.msg_id) > 0) {
            seenMsgKeys.add(`legacy:${Number(item.msg_id)}`);
          }
        }

        const incoming = Array.isArray(body.reports) ? body.reports : [];
        const sortedIncoming = [...incoming].sort((a, b) => Number(a?.ts || 0) - Number(b?.ts || 0));

        let ingested = 0;
        let skipped = 0;
        const cooldownMs = COOLDOWN_SECONDS * 1000;

        for (const entry of sortedIncoming) {
          const code = String(entry?.code || "").trim().toUpperCase();
          const spec = VALID_CODES[code];
          if (!spec) {
            skipped++;
            continue;
          }

          const msgId = Number(entry?.msg_id || 0);
          const msgKey = String(entry?.msg_key || "").trim() || (msgId > 0 ? `legacy:${msgId}` : "");
          if (msgKey && (seenMsgKeys.has(msgKey) || (msgId > 0 && seenMsgKeys.has(`legacy:${msgId}`)))) {
            skipped++;
            continue;
          }

          const rawTs = Number(entry?.ts || 0);
          // Only accept timestamps from today (SGT) up to 5 mins in the future for clock skew
          if (rawTs > 0 && rawTs < todayStartSgtMs) {
            skipped++;
            continue;
          }
          const ts = rawTs >= todayStartSgtMs && rawTs <= nowMs + 5 * 60 * 1000 ? rawTs : nowMs;
          const senderHash = String(entry?.sender_hash || "").trim().slice(0, 16);

          if (senderHash) {
            const recentlyReported = list.some(
              (item) =>
                item &&
                item.sender_hash === senderHash &&
                VALID_CODES[item.code]?.lane === spec.lane &&
                Math.abs(ts - Number(item.ts || 0)) < cooldownMs
            );
            if (recentlyReported) {
              skipped++;
              continue;
            }
          }

          const record = { code, ts, src: "tg" };
          if (msgKey) {
            record.msg_key = msgKey;
            seenMsgKeys.add(msgKey);
          }
          if (msgId > 0) record.msg_id = msgId;
          if (senderHash) record.sender_hash = senderHash;
          list.push(record);
          ingested++;
        }

        list.sort((a, b) => Number(a.ts || 0) - Number(b.ts || 0));
        const trimmed = list.slice(-MAX_REPORTS_PER_DAY);

        const prevLastMsgId = Number(prevSync?.last_tg_msg_id || 0);
        const nextLastMsgId = Math.max(prevLastMsgId, Number(body.last_tg_msg_id || 0));
        const prevMap = (prevSync && typeof prevSync.last_tg_msg_ids === "object" && prevSync.last_tg_msg_ids) || {};
        const incomingMap = (body && typeof body.last_tg_msg_ids === "object" && body.last_tg_msg_ids) || {};
        const nextMap = { ...prevMap };
        for (const [k, v] of Object.entries(incomingMap)) {
          const num = Number(v || 0);
          if (num > Number(nextMap[k] || 0)) nextMap[k] = num;
        }
        const nextSyncMeta = {
          last_synced_at: nowMs,
          last_tg_msg_id: nextLastMsgId,
          last_tg_msg_ids: nextMap,
          last_ingested_count: ingested,
        };

        const writes = [
          env.LANE_REPORTS.put(syncKey, JSON.stringify(nextSyncMeta), { expirationTtl: ttlSeconds }),
        ];
        if (ingested > 0) {
          writes.push(
            env.LANE_REPORTS.put(kvKey, JSON.stringify(trimmed), { expirationTtl: ttlSeconds })
          );
        }
        await Promise.all(writes);

        return jsonResponse({
          ok: true,
          ingested,
          skipped,
          ...summarize(trimmed, nowMs, dateKey, nextSyncMeta, true),
        });
      }

      const code = String(body.code || "").trim().toUpperCase();
      const spec = VALID_CODES[code];
      if (!spec) {
        return jsonResponse({ error: "Invalid report code" }, 400);
      }

      const clientIp = request.headers.get("CF-Connecting-IP") || "anon";
      const ipHash = await hashIp(clientIp, dateKey);
      const rlKey = `rl:${dateKey}:${spec.lane}:${ipHash}`;
      const existingRl = await env.LANE_REPORTS.get(rlKey);
      if (existingRl) {
        const [raw, syncMeta] = await Promise.all([
          env.LANE_REPORTS.get(kvKey, "json"),
          env.LANE_REPORTS.get(syncKey, "json"),
        ]);
        const list = Array.isArray(raw) ? raw : [];
        return jsonResponse(
          {
            error: "You already reported this lane recently. Please wait 10 minutes before updating again.",
            cooldown: true,
            ...summarize(list, nowMs, dateKey, syncMeta),
          },
          429
        );
      }

      const [raw, syncMeta] = await Promise.all([
        env.LANE_REPORTS.get(kvKey, "json"),
        env.LANE_REPORTS.get(syncKey, "json"),
      ]);
      const list = Array.isArray(raw) ? raw : [];
      list.push({ code, ts: nowMs });
      const trimmed = list.slice(-MAX_REPORTS_PER_DAY);

      await Promise.all([
        env.LANE_REPORTS.put(kvKey, JSON.stringify(trimmed), { expirationTtl: ttlSeconds }),
        env.LANE_REPORTS.put(rlKey, "1", { expirationTtl: COOLDOWN_SECONDS }),
      ]);

      return jsonResponse({ ok: true, recorded: code, ...summarize(trimmed, nowMs, dateKey, syncMeta) });
    }

    return jsonResponse({ error: "Method not allowed" }, 405);
  },
};
