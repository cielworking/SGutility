(function () {
  "use strict";

  var API_URL = "/api/lane-reports";

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatSgtClock(tsMs) {
    if (!tsMs) return "";
    try {
      return new Date(tsMs).toLocaleTimeString("en-SG", {
        timeZone: "Asia/Singapore",
        hour: "numeric",
        minute: "2-digit",
        hour12: true,
      }) + " SGT";
    } catch (e) {
      return "";
    }
  }

  function formatSgtTime(tsMs) {
    if (!tsMs) return "No reports yet today";
    try {
      var timeStr = formatSgtClock(tsMs);
      var minsAgo = Math.max(0, Math.round((Date.now() - tsMs) / 60000));
      var rel = minsAgo < 1 ? "just now" : minsAgo < 60 ? minsAgo + "m ago" : Math.floor(minsAgo / 60) + "h " + (minsAgo % 60) + "m ago";
      return timeStr + " (" + rel + ")";
    } catch (e) {
      return "Updated today";
    }
  }

  function formatShortClock(tsMs) {
    if (!tsMs) return "";
    try {
      return new Date(tsMs).toLocaleTimeString("en-SG", {
        timeZone: "Asia/Singapore",
        hour: "numeric",
        minute: "2-digit",
        hour12: true,
      });
    } catch (e) {
      return "";
    }
  }

  function formatRelShort(tsMs) {
    if (!tsMs) return "";
    var minsAgo = Math.max(0, Math.round((Date.now() - tsMs) / 60000));
    if (minsAgo < 1) return "just now";
    if (minsAgo < 60) return minsAgo + "m ago";
    var hrs = Math.floor(minsAgo / 60);
    var rem = minsAgo % 60;
    return rem ? hrs + "h " + rem + "m ago" : hrs + "h ago";
  }

  function renderLastSeen(tsMs, cls) {
    if (!tsMs) return '<strong class="lr-last-none">None today</strong>';
    return (
      '<strong class="' + cls + '">' +
      escapeHtml(formatSgtClock(tsMs)) +
      ' <small>(' + escapeHtml(formatRelShort(tsMs)) + ')</small>' +
      '</strong>'
    );
  }

  function renderTimelineHtml(recentLog) {
    if (!Array.isArray(recentLog) || !recentLog.length) return "";
    var chips = recentLog.slice(0, 6).map(function (ev) {
      var cls = ev.status === "fc" ? "is-fc" : "is-nfc";
      return (
        '<span class="lr-tl-chip ' + cls + '">' +
          '<strong>' + escapeHtml(ev.code) + '</strong> ' +
          '<span>' + escapeHtml(formatShortClock(ev.ts)) + '</span>' +
        '</span>'
      );
    }).join("");
    return (
      '<div class="lr-timeline">' +
        '<span class="lr-timeline-label">Recent timeline (newest first)</span>' +
        '<div class="lr-timeline-chips">' + chips + '</div>' +
      '</div>'
    );
  }

  function renderLaneCard(laneId, lane) {
    var recent = lane.recent_90m || { fc: 0, nfc: 0, total: 0, fc_pct: 0, nfc_pct: 0 };
    var today = lane.today || { fc: 0, nfc: 0, total: 0, fc_pct: 0, nfc_pct: 0 };
    var activeStats = recent.total > 0 ? recent : today;
    var windowLabel = recent.total > 0 ? "Last 90 mins" : today.total > 0 ? "Earlier today" : "Today";

    var badgeClass = "lr-badge lr-badge-none";
    var badgeText = "No reports yet";
    if (activeStats.total > 0) {
      if (activeStats.fc > activeStats.nfc) {
        badgeClass = "lr-badge lr-badge-fc";
        badgeText = activeStats.fc_pct + "% Check (" + lane.fcCode + ")";
      } else if (activeStats.nfc > activeStats.fc) {
        badgeClass = "lr-badge lr-badge-nfc";
        badgeText = activeStats.nfc_pct + "% No Check (" + lane.nfcCode + ")";
      } else {
        badgeClass = "lr-badge lr-badge-split";
        badgeText = "50 / 50 Split";
      }
    }

    var nfcWidth = activeStats.total > 0 ? activeStats.nfc_pct : 0;
    var fcWidth = activeStats.total > 0 ? activeStats.fc_pct : 0;
    var latestHtml = "No reports today · Tap below to update";
    if (lane.latest) {
      var latestIsFc = lane.latest.status === "fc";
      var latestMinsAgo = Math.max(0, Math.round((Date.now() - lane.latest.ts) / 60000));
      var freshnessClass = latestMinsAgo <= 90 ? "lr-time-fresh" : "lr-time-stale";
      var codeClass = latestIsFc ? "lr-code-fc" : "lr-code-nfc";
      var relText = latestMinsAgo < 1 ? "just now" : latestMinsAgo < 60 ? latestMinsAgo + "m ago" : Math.floor(latestMinsAgo / 60) + "h " + (latestMinsAgo % 60) + "m ago";
      latestHtml =
        '<span class="lr-latest-label">Latest:</span> ' +
        '<strong class="lr-code-pill ' + codeClass + '">' + escapeHtml(lane.latest.code) + '</strong> ' +
        '<span class="lr-latest-clock">' + escapeHtml(formatSgtClock(lane.latest.ts)) + '</span> ' +
        '<span class="' + freshnessClass + '">(' + escapeHtml(relText) + ')</span>';
    }

    var windowClass = recent.total > 0 ? "lr-window-fresh" : "lr-window-older";
    var nfcPctClass = activeStats.nfc_pct > 0 ? "lr-pct-nfc" : "";
    var fcPctClass = activeStats.fc_pct > 0 ? "lr-pct-fc" : "";

    return (
      '<article class="lr-card" data-lane="' + escapeHtml(laneId) + '">' +
        '<div class="lr-card-head">' +
          '<div>' +
            '<h3 class="lr-lane-title">' + escapeHtml(lane.label) + '</h3>' +
            '<span class="lr-zone-tag">' + escapeHtml(lane.zone) + '</span>' +
          '</div>' +
          '<span class="' + badgeClass + '">' + escapeHtml(badgeText) + '</span>' +
        '</div>' +

        '<div class="lr-meter-wrap" aria-label="Anonymous vote distribution">' +
          '<div class="lr-meter-bar">' +
            '<span class="lr-meter-nfc" style="width:' + nfcWidth + '%"></span>' +
            '<span class="lr-meter-fc" style="width:' + fcWidth + '%"></span>' +
          '</div>' +
          '<div class="lr-meter-meta">' +
            '<span class="' + windowClass + '">' + escapeHtml(windowLabel) + ': <strong>' + activeStats.total + '</strong> ' + (activeStats.total === 1 ? 'vote' : 'votes') + '</span>' +
            '<span><strong class="' + nfcPctClass + '">' + escapeHtml(lane.nfcCode) + ' ' + activeStats.nfc_pct + '%</strong> · <strong class="' + fcPctClass + '">' + escapeHtml(lane.fcCode) + ' ' + activeStats.fc_pct + '%</strong></span>' +
          '</div>' +
        '</div>' +

        '<p class="lr-latest">' + latestHtml + '</p>' +

        '<details class="lr-breakdown">' +
          '<summary>View vote breakdown (' + today.total + ' today)</summary>' +
          '<div class="lr-breakdown-grid">' +
            '<div><span>Last 90 mins</span><strong>' + recent.nfc + ' ' + escapeHtml(lane.nfcCode) + ' · ' + recent.fc + ' ' + escapeHtml(lane.fcCode) + '</strong></div>' +
            '<div><span>Today total</span><strong>' + today.nfc + ' ' + escapeHtml(lane.nfcCode) + ' · ' + today.fc + ' ' + escapeHtml(lane.fcCode) + '</strong></div>' +
          '</div>' +
          '<div class="lr-breakdown-grid lr-breakdown-times">' +
            '<div><span>Last No Check (' + escapeHtml(lane.nfcCode) + ')</span>' + renderLastSeen(lane.last_nfc_ts, "lr-last-nfc") + '</div>' +
            '<div><span>Last Fuel Check (' + escapeHtml(lane.fcCode) + ')</span>' + renderLastSeen(lane.last_fc_ts, "lr-last-fc") + '</div>' +
          '</div>' +
          renderTimelineHtml(lane.recent_log) +
        '</details>' +

        '<div class="lr-actions">' +
          '<button type="button" class="lr-btn lr-btn-nfc" data-report-code="' + escapeHtml(lane.nfcCode) + '">' +
            '<span>No Check</span><kbd>' + escapeHtml(lane.nfcCode) + '</kbd>' +
          '</button>' +
          '<button type="button" class="lr-btn lr-btn-fc" data-report-code="' + escapeHtml(lane.fcCode) + '">' +
            '<span>Fuel Check</span><kbd>' + escapeHtml(lane.fcCode) + '</kbd>' +
          '</button>' +
        '</div>' +
      '</article>'
    );
  }

  function renderBoard(section, data, message, isError) {
    var scope = section.getAttribute("data-lane-reports") || "all";
    var laneIds = scope === "woodlands" ? ["WL", "WR"] : scope === "tuas" ? ["TL", "TR"] : ["WL", "WR", "TL", "TR"];
    var lanes = (data && data.lanes) || {};
    var dateLabel = (data && data.date_sgt) ? data.date_sgt : "Today";

    var title = scope === "woodlands"
      ? "Woodlands Live Lane Reports (Today)"
      : scope === "tuas"
        ? "Tuas Live Lane Reports (Today)"
        : "Woodlands & Tuas Live Lane Reports (Today)";

    var cardsHtml = laneIds
      .filter(function (id) { return lanes[id]; })
      .map(function (id) { return renderLaneCard(id, lanes[id]); })
      .join("");

    var toastHtml = message
      ? '<div class="lr-toast ' + (isError ? 'lr-toast-err' : 'lr-toast-ok') + '" role="status">' + escapeHtml(message) + '</div>'
      : "";

    var syncMeta = data && data.sync;
    var syncLineHtml = "";
    if (syncMeta && syncMeta.last_synced_at) {
      var intervalMins = Number(syncMeta.interval_mins || 15);
      var nextCheckClock = formatSgtClock(syncMeta.last_synced_at + intervalMins * 60000);
      syncLineHtml =
        '<p class="lr-sync-meta"><span class="lr-sync-dot" aria-hidden="true"></span>Last checked: <strong>' +
        escapeHtml(formatSgtTime(syncMeta.last_synced_at)) +
        "</strong>" +
        (nextCheckClock ? ' <span class="lr-sync-next">· Next check ~' + escapeHtml(nextCheckClock) + "</span>" : "") +
        "</p>";
    } else if (data && data.updated_at) {
      var fetchedMs = Date.parse(data.updated_at);
      if (fetchedMs) {
        syncLineHtml =
          '<p class="lr-sync-meta"><span class="lr-sync-dot" aria-hidden="true"></span>Live board refreshed: <strong>' +
          escapeHtml(formatSgtClock(fetchedMs)) +
          "</strong></p>";
      }
    }

    section.innerHTML =
      '<div class="lr-header">' +
        '<div>' +
          '<p class="eyebrow">Anonymous Community Reports · ' + escapeHtml(dateLabel) + ' · Resets 00:00 SGT</p>' +
          '<h2>' + escapeHtml(title) + '</h2>' +
          '<p class="lr-sub">Tap a button only when safe &amp; stationary. 100% anonymous — no login, no history stored past midnight SGT.</p>' +
          syncLineHtml +
        '</div>' +
        '<button type="button" class="lr-refresh-btn" data-lr-refresh="1">Refresh</button>' +
      '</div>' +
      toastHtml +
      '<div class="lr-grid lr-grid-' + laneIds.length + '">' + cardsHtml + '</div>' +
      '<div class="lr-footer-note">' +
        '<details class="lr-legend">' +
          '<summary>Legend (Zones &amp; Abbreviations)</summary>' +
          '<p><strong>Woodlands:</strong> Zones 1 &amp; 2 = Right (<code>WRFC</code> / <code>WRNFC</code>) · Zones 3 &amp; 4 = Left (<code>WLFC</code> / <code>WLNFC</code>). ' +
          '<strong>Tuas:</strong> D1 = Right (<code>TRFC</code> / <code>TRNFC</code>) · D2 = Left (<code>TLFC</code> / <code>TLNFC</code>). ' +
          '<code>FC</code> = Fuel Check reported, <code>NFC</code> = No Fuel Check reported.</p>' +
        '</details>' +
        '<p class="lr-compliance">For situational awareness only. Reminder: Singapore Customs enforces the mandatory <strong>3/4-tank rule</strong> across all Woodlands &amp; Tuas departure lanes — always keep at least 3/4 tank before exiting Singapore.</p>' +
      '</div>';

    var refreshBtn = section.querySelector("[data-lr-refresh]");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", function () {
        loadBoard(section, "Refreshed live lane reports.");
      });
    }

    var buttons = section.querySelectorAll("[data-report-code]");
    Array.prototype.forEach.call(buttons, function (btn) {
      btn.addEventListener("click", function () {
        var code = btn.getAttribute("data-report-code");
        if (!code) return;
        btn.disabled = true;
        fetch(API_URL, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code: code }),
        })
          .then(function (res) {
            return res.json().then(function (json) {
              return { status: res.status, json: json };
            });
          })
          .then(function (result) {
            if (result.status === 200 && result.json && result.json.ok) {
              renderBoard(section, result.json, "Recorded " + code + " anonymously — thank you for updating safely!", false);
            } else if (result.status === 429 && result.json) {
              renderBoard(section, result.json, result.json.error || "Please wait 10 minutes before updating this lane again.", true);
            } else {
              renderBoard(section, data, (result.json && result.json.error) || "Could not submit report right now.", true);
            }
          })
          .catch(function () {
            renderBoard(section, data, "Network error — please try again when connected.", true);
          });
      });
    });
  }

  function loadBoard(section, notice) {
    fetch(API_URL, { cache: "no-store" })
      .then(function (res) {
        if (!res.ok) throw new Error("HTTP " + res.status);
        return res.json();
      })
      .then(function (data) {
        renderBoard(section, data, notice || "", false);
      })
      .catch(function () {
        section.innerHTML =
          '<div class="lr-header"><div><p class="eyebrow">Anonymous Community Reports</p><h2>Live Lane Reports</h2><p class="lr-sub">Unable to load live reports right now. Please refresh shortly.</p></div></div>';
      });
  }

  function init() {
    var sections = document.querySelectorAll("[data-lane-reports]");
    if (!sections.length) return;
    Array.prototype.forEach.call(sections, function (section) {
      section.innerHTML =
        '<div class="lr-header"><div><p class="eyebrow">Anonymous Community Reports</p><h2>Loading today\u2019s lane reports\u2026</h2></div></div>';
      loadBoard(section, "");
    });
    window.setInterval(function () {
      if (document.hidden) return;
      Array.prototype.forEach.call(sections, function (section) {
        loadBoard(section, "");
      });
    }, 60000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
