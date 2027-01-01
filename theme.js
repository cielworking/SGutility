(function () {
  "use strict";

  var STORAGE_KEY = "sga-theme-mode";
  var PWA_DISMISS_KEY = "sga-pwa-dismissed-until";
  var MODES = ["system", "light", "dark"];
  var media = window.matchMedia("(prefers-color-scheme: dark)");
  var deferredInstallPrompt = null;
  var pwaReadyCallback = null;

  window.addEventListener("beforeinstallprompt", function (event) {
    event.preventDefault();
    deferredInstallPrompt = event;
    if (typeof pwaReadyCallback === "function") pwaReadyCallback("android");
  });

  window.addEventListener("appinstalled", function () {
    deferredInstallPrompt = null;
    try {
      window.localStorage.setItem(PWA_DISMISS_KEY, String(Date.now() + 365 * 86400000));
    } catch (error) {}
    var banner = document.getElementById("sga-pwa-banner");
    if (banner) banner.remove();
  });

  function readMode() {
    try {
      var stored = window.localStorage.getItem(STORAGE_KEY);
      return MODES.indexOf(stored) !== -1 ? stored : "system";
    } catch (error) {
      return "system";
    }
  }

  function effectiveTheme(mode) {
    return mode === "dark" || (mode === "system" && media.matches) ? "dark" : "light";
  }

  function updateMeta(theme, mode) {
    var lightMeta = document.querySelector('meta[name="theme-color"][content="#0c2554"]');
    var darkMeta = document.querySelector('meta[name="theme-color"][content="#0b1220"]');
    if (!lightMeta || !darkMeta) return;
    if (mode === "system") {
      lightMeta.setAttribute("media", "(prefers-color-scheme: light)");
      darkMeta.setAttribute("media", "(prefers-color-scheme: dark)");
    } else if (theme === "dark") {
      lightMeta.setAttribute("media", "not all");
      darkMeta.setAttribute("media", "all");
    } else {
      lightMeta.setAttribute("media", "all");
      darkMeta.setAttribute("media", "not all");
    }
  }

  function paint(mode) {
    var theme = effectiveTheme(mode);
    var root = document.documentElement;
    root.setAttribute("data-theme", theme);
    root.setAttribute("data-theme-mode", mode);
    root.style.colorScheme = theme;
    updateMeta(theme, mode);
    var choices = document.querySelectorAll("[data-theme-choice]");
    for (var index = 0; index < choices.length; index++) {
      var choice = choices[index];
      var cMode = choice.getAttribute("data-theme-choice");
      var isPressed = cMode === theme || (cMode === "system" && mode === "system");
      choice.setAttribute("aria-pressed", isPressed ? "true" : "false");
    }
  }

  function setMode(mode, persist, triggerEl) {
    if (MODES.indexOf(mode) === -1) mode = "system";
    var prevTheme = document.documentElement.getAttribute("data-theme") || effectiveTheme(readMode());
    var nextTheme = effectiveTheme(mode);
    if (persist) {
      try {
        window.localStorage.setItem(STORAGE_KEY, mode);
      } catch (error) {
        /* Storage can be unavailable in private modes; the choice still applies for this page. */
      }
    }
    var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (
      persist &&
      prevTheme !== nextTheme &&
      !reduceMotion &&
      typeof document.startViewTransition === "function"
    ) {
      var x = window.innerWidth - 48;
      var y = 36;
      if (triggerEl && typeof triggerEl.getBoundingClientRect === "function") {
        var rect = triggerEl.getBoundingClientRect();
        x = Math.round(rect.left + rect.width / 2);
        y = Math.round(rect.top + rect.height / 2);
      }
      var endRadius = Math.hypot(
        Math.max(x, window.innerWidth - x),
        Math.max(y, window.innerHeight - y)
      );
      var root = document.documentElement;
      root.style.setProperty("--vt-x", x + "px");
      root.style.setProperty("--vt-y", y + "px");
      root.style.setProperty("--vt-r", Math.ceil(endRadius) + "px");
      root.setAttribute("data-vt-switching", "1");
      var vt = document.startViewTransition(function () {
        paint(mode);
      });
      if (vt && vt.finished && typeof vt.finished.finally === "function") {
        vt.finished.finally(function () {
          root.removeAttribute("data-vt-switching");
        });
      } else {
        window.setTimeout(function () {
          root.removeAttribute("data-vt-switching");
        }, 550);
      }
      return;
    }
    paint(mode);
  }

  function init() {
    paint(readMode());
    var choices = document.querySelectorAll("[data-theme-choice]");
    for (var index = 0; index < choices.length; index++) {
      choices[index].addEventListener("click", function () {
        setMode(this.getAttribute("data-theme-choice"), true, this);
      });
    }
    var onSystemChange = function () {
      if (readMode() === "system") paint("system");
    };
    if (typeof media.addEventListener === "function") {
      media.addEventListener("change", onSystemChange);
    } else if (typeof media.addListener === "function") {
      media.addListener(onSystemChange);
    }
    window.addEventListener("storage", function (event) {
      if (event.key === STORAGE_KEY) paint(readMode());
    });
    initNavHoverMenus();
    initPwaInstall();
    initHubTabs();
    initCompactSeoGuides();
    initAutoExpire();
    initFeedbackWidget();
    initLanguageSwitcher();
    initScrollPolish();
    initQuickShare();
    initFilterDrawers();
  }

  function initLanguageSwitcher() {
    var headerInner = document.querySelector(".site-header .header-inner");
    if (!headerInner || headerInner.querySelector(".sga-lang-wrap")) return;

    var LANGS = [
      { code: "en", short: "EN", label: "English" },
      { code: "zh-CN", short: "中文", label: "中文 (简体)" },
      { code: "ms", short: "BM", label: "Bahasa Melayu" },
      { code: "ta", short: "தமிழ்", label: "தமிழ் (Tamil)" }
    ];
    var LANG_KEY = "sga-lang";

    function readCookieLang() {
      var m = document.cookie.match(/(?:^|;\s*)googtrans=\/en\/([^;]+)/);
      return m && m[1] ? decodeURIComponent(m[1]) : "";
    }

    function getSavedLang() {
      var fromCookie = readCookieLang();
      if (fromCookie && LANGS.some(function (l) { return l.code === fromCookie; })) return fromCookie;
      try {
        var stored = window.localStorage.getItem(LANG_KEY);
        if (stored && LANGS.some(function (l) { return l.code === stored; })) return stored;
      } catch (e) {}
      return "en";
    }

    function setGoogTransCookie(code) {
      var host = window.location.hostname;
      var domains = [host];
      if (host.indexOf(".") !== -1 && !/^\d+\.\d+\.\d+\.\d+$/.test(host)) {
        domains.push("." + host.replace(/^www\./, ""));
      }
      if (!code || code === "en") {
        document.cookie = "googtrans=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
        domains.forEach(function (d) {
          document.cookie = "googtrans=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/; domain=" + d;
        });
      } else {
        var val = "/en/" + code;
        document.cookie = "googtrans=" + val + "; path=/; SameSite=Lax";
        domains.forEach(function (d) {
          document.cookie = "googtrans=" + val + "; path=/; domain=" + d + "; SameSite=Lax";
        });
      }
    }

    var sgdObserver = null;
    var SKIP_TAGS = {
      SCRIPT: 1, STYLE: 1, NOSCRIPT: 1, TEXTAREA: 1,
      INPUT: 1, SELECT: 1, OPTION: 1, CODE: 1, PRE: 1, SVG: 1
    };
    var CURRENCY_RE = /(\b(?:US|AU|CA|HK|NT|NZ|MY|RM|USD|AUD|CAD|HKD|NTD|NZD|MYR)\s*\$\s?\d[\d,]*(?:\.\d+)?)|((?:SG|S)?\$\s?\d[\d,]*(?:\.\d+)?(?:\s*[kKmMbB])?(?:\s*\/\s*[A-Za-z]+)?)/g;

    function protectSgdInTextNode(textNode) {
      var val = textNode && textNode.nodeValue;
      if (!val || val.indexOf("$") === -1) return;
      var parent = textNode.parentNode;
      if (!parent || parent.nodeType !== 1) return;
      if (SKIP_TAGS[parent.tagName]) return;
      if (parent.closest && parent.closest('.notranslate, [translate="no"]')) return;

      CURRENCY_RE.lastIndex = 0;
      var frag = null;
      var lastIdx = 0;
      var m;
      while ((m = CURRENCY_RE.exec(val)) !== null) {
        if (m[1]) continue;
        var start = m.index;
        var raw = m[2];
        if (!raw) continue;
        if (start > 0 && /[A-Za-z]/.test(val.charAt(start - 1)) && raw.charAt(0) === "$") {
          continue;
        }
        if (!frag) frag = document.createDocumentFragment();
        if (start > lastIdx) {
          frag.appendChild(document.createTextNode(val.slice(lastIdx, start)));
        }
        var span = document.createElement("span");
        span.className = "notranslate";
        span.setAttribute("translate", "no");
        span.textContent = raw.charAt(0) === "$" ? "S" + raw : raw;
        if (start > 0 && /\S/.test(val.slice(0, start))) {
          span.style.paddingLeft = "0.18em";
        }
        var end = start + raw.length;
        if (end < val.length && /\S/.test(val.slice(end)) && !/^[.,;:!?)\]]/.test(val.charAt(end))) {
          span.style.paddingRight = "0.18em";
        }
        frag.appendChild(span);
        lastIdx = end;
      }
      if (!frag) return;
      if (lastIdx < val.length) {
        frag.appendChild(document.createTextNode(val.slice(lastIdx)));
      }
      parent.replaceChild(frag, textNode);
    }

    function protectSgdPrices(root) {
      if (!root) return;
      if (root.nodeType === 3) {
        protectSgdInTextNode(root);
        return;
      }
      if (root.nodeType !== 1) return;
      if (SKIP_TAGS[root.tagName]) return;
      if (root.closest && root.closest('.notranslate, [translate="no"]')) return;
      var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null, false);
      var nodes = [];
      var n;
      while ((n = walker.nextNode())) {
        if (n.nodeValue && n.nodeValue.indexOf("$") !== -1) nodes.push(n);
      }
      for (var i = 0; i < nodes.length; i++) {
        protectSgdInTextNode(nodes[i]);
      }
    }

    function startSgdProtection() {
      protectSgdPrices(document.body);
      if (sgdObserver || typeof MutationObserver !== "function" || !document.body) return;
      sgdObserver = new MutationObserver(function (mutations) {
        sgdObserver.disconnect();
        try {
          for (var i = 0; i < mutations.length; i++) {
            var mut = mutations[i];
            if (mut.type === "characterData") {
              protectSgdPrices(mut.target);
            } else if (mut.addedNodes && mut.addedNodes.length) {
              for (var j = 0; j < mut.addedNodes.length; j++) {
                protectSgdPrices(mut.addedNodes[j]);
              }
            }
          }
        } finally {
          sgdObserver.observe(document.body, { childList: true, subtree: true, characterData: true });
        }
      });
      sgdObserver.observe(document.body, { childList: true, subtree: true, characterData: true });
    }

    function ensureGoogleTranslate(targetCode) {
      startSgdProtection();
      if (!document.getElementById("sga-gt-host")) {
        var host = document.createElement("div");
        host.id = "sga-gt-host";
        host.setAttribute("aria-hidden", "true");
        document.body.appendChild(host);
      }
      function applyCombo(tries) {
        var combo = document.querySelector(".goog-te-combo");
        if (combo) {
          combo.value = targetCode;
          combo.dispatchEvent(new Event("change"));
          return;
        }
        if (tries > 0) {
          window.setTimeout(function () { applyCombo(tries - 1); }, 180);
        }
      }
      if (window.google && window.google.translate && window.google.translate.TranslateElement) {
        applyCombo(15);
        return;
      }
      window.sgaGoogleTranslateInit = function () {
        try {
          new window.google.translate.TranslateElement(
            { pageLanguage: "en", includedLanguages: "en,zh-CN,ms,ta", autoDisplay: false },
            "sga-gt-host"
          );
          if (targetCode && targetCode !== "en") applyCombo(20);
        } catch (e) {}
      };
      if (!document.getElementById("sga-gt-script")) {
        var s = document.createElement("script");
        s.id = "sga-gt-script";
        s.src = "https://translate.google.com/translate_a/element.js?cb=sgaGoogleTranslateInit";
        s.async = true;
        document.head.appendChild(s);
      }
    }

    var current = getSavedLang();
    var activeObj = LANGS.find(function (l) { return l.code === current; }) || LANGS[0];

    var brandStrong = headerInner.querySelector(".brand strong");
    if (brandStrong) brandStrong.classList.add("notranslate");

    var wrap = document.createElement("div");
    wrap.className = "sga-lang-wrap notranslate";
    wrap.setAttribute("translate", "no");

    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "sga-lang-btn";
    btn.setAttribute("aria-haspopup", "menu");
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-label", "Change language");
    btn.innerHTML =
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/><path d="M2 12h20"/></svg>' +
      '<span class="sga-lang-code">' + activeObj.short + '</span>' +
      '<svg class="sga-lang-caret" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';

    var menu = document.createElement("div");
    menu.className = "sga-lang-menu";
    menu.setAttribute("role", "menu");
    menu.hidden = true;

    function syncMenu(code) {
      var found = LANGS.find(function (l) { return l.code === code; }) || LANGS[0];
      var codeEl = btn.querySelector(".sga-lang-code");
      if (codeEl) codeEl.textContent = found.short;
      var items = menu.querySelectorAll(".sga-lang-option");
      for (var i = 0; i < items.length; i++) {
        var isSel = items[i].getAttribute("data-lang") === found.code;
        items[i].setAttribute("aria-checked", isSel ? "true" : "false");
        items[i].classList.toggle("is-active", isSel);
      }
    }

    LANGS.forEach(function (lang) {
      var opt = document.createElement("button");
      opt.type = "button";
      opt.className = "sga-lang-option";
      opt.setAttribute("role", "menuitemradio");
      opt.setAttribute("data-lang", lang.code);
      opt.setAttribute("aria-checked", lang.code === current ? "true" : "false");
      if (lang.code === current) opt.classList.add("is-active");
      opt.innerHTML = '<span>' + lang.label + '</span><span class="sga-lang-check" aria-hidden="true">✓</span>';
      opt.addEventListener("click", function () {
        menu.hidden = true;
        btn.setAttribute("aria-expanded", "false");
        try { window.localStorage.setItem(LANG_KEY, lang.code); } catch (e) {}
        setGoogTransCookie(lang.code);
        syncMenu(lang.code);
        if (lang.code === "en") {
          showToast("Switching to English…");
          window.location.reload();
        } else {
          showToast("Translating to " + lang.label + "…");
          ensureGoogleTranslate(lang.code);
        }
      });
      menu.appendChild(opt);
    });

    btn.addEventListener("click", function (ev) {
      ev.stopPropagation();
      var open = menu.hidden;
      menu.hidden = !open;
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });

    document.addEventListener("click", function (ev) {
      if (!menu.hidden && !wrap.contains(ev.target)) {
        menu.hidden = true;
        btn.setAttribute("aria-expanded", "false");
      }
    });

    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && !menu.hidden) {
        menu.hidden = true;
        btn.setAttribute("aria-expanded", "false");
      }
    });

    wrap.appendChild(btn);
    wrap.appendChild(menu);

    var fbBtn = headerInner.querySelector(".sga-fb-trigger");
    var themeCtrl = headerInner.querySelector(".theme-control");
    if (fbBtn) {
      headerInner.insertBefore(wrap, fbBtn);
    } else if (themeCtrl) {
      headerInner.insertBefore(wrap, themeCtrl);
    } else {
      headerInner.appendChild(wrap);
    }

    if (current !== "en") {
      setGoogTransCookie(current);
      ensureGoogleTranslate(current);
    }
  }

  function initFilterDrawers() {
    var filters = document.querySelectorAll("[data-area-filter], [data-state-filter]");
    for (var i = 0; i < filters.length; i++) {
      filters[i].addEventListener("change", function () {
        if (!this.value) return;
        var drawer = document.querySelector("[data-filter-drawer]");
        if (drawer && !drawer.open) drawer.open = true;
      });
    }
  }

  function initAutoExpire() {
    var nodes = document.querySelectorAll("[data-expires]");
    if (!nodes.length) return;
    var nowSg = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
    for (var i = 0; i < nodes.length; i++) {
      var exp = (nodes[i].getAttribute("data-expires") || "").trim();
      if (/^\d{4}-\d{2}-\d{2}$/.test(exp) && nowSg > exp) {
        nodes[i].remove();
      }
    }
  }

  function initNavHoverMenus() {
    var nav = document.querySelector(".primary-nav");
    if (!nav || nav.getAttribute("data-nav-wired") === "1") return;
    nav.setAttribute("data-nav-wired", "1");
    var menus = Array.prototype.slice.call(nav.querySelectorAll(".nav-menu"));
    if (!menus.length) return;
    var timers = new Map();

    function sync(menu) {
      var summary = menu.querySelector("summary");
      if (summary) summary.setAttribute("aria-expanded", menu.open ? "true" : "false");
    }

    function clearTimer(menu) {
      var t = timers.get(menu);
      if (t) {
        clearTimeout(t);
        timers.delete(menu);
      }
    }

    menus.forEach(function (menu) {
      sync(menu);
      menu.addEventListener("toggle", function () {
        sync(menu);
        var panel = menu.querySelector(".nav-panel");
        var sum = menu.querySelector("summary");
        if (!menu.open) return;
        menus.forEach(function (other) {
          if (other !== menu && other.open) {
            clearTimer(other);
            other.open = false;
            sync(other);
          }
        });
        if (panel && sum) {
          panel.style.position = "";
          panel.style.top = "";
          panel.style.zIndex = "";
          var r = sum.getBoundingClientRect();
          if (r.left + 210 > window.innerWidth) {
            panel.style.left = "auto";
            panel.style.right = "0";
          } else {
            panel.style.left = "0";
            panel.style.right = "auto";
          }
        }
      });

      menu.addEventListener("pointerenter", function (e) {
        if (e.pointerType && e.pointerType !== "mouse") return;
        clearTimer(menu);
        menus.forEach(function (other) {
          if (other !== menu && other.open) {
            clearTimer(other);
            other.open = false;
            sync(other);
          }
        });
        if (!menu.open) {
          menu.open = true;
          sync(menu);
        }
      });

      menu.addEventListener("pointerleave", function (e) {
        if (e.pointerType && e.pointerType !== "mouse") return;
        clearTimer(menu);
        var t = setTimeout(function () {
          if (menu.open) {
            menu.open = false;
            sync(menu);
          }
        }, 120);
        timers.set(menu, t);
      });
    });

    var tabbarBackdrop = null;
    function getTabbarBackdrop() {
      if (tabbarBackdrop) return tabbarBackdrop;
      tabbarBackdrop = document.createElement("div");
      tabbarBackdrop.id = "sga-tabbar-backdrop";
      tabbarBackdrop.className = "sga-tabbar-backdrop";
      tabbarBackdrop.hidden = true;
      var dismiss = function (ev) {
        if (ev) ev.preventDefault();
        closeAllTabbarSheets();
      };
      tabbarBackdrop.addEventListener("touchstart", dismiss, { passive: false });
      tabbarBackdrop.addEventListener("pointerdown", dismiss);
      tabbarBackdrop.addEventListener("click", dismiss);
      document.body.appendChild(tabbarBackdrop);
      return tabbarBackdrop;
    }

    function syncTabbarBackdrop() {
      var anyOpen = document.querySelectorAll(".tabbar-more[open]").length > 0;
      var bd = getTabbarBackdrop();
      bd.hidden = !anyOpen;
      document.documentElement.classList.toggle("sga-sheet-open", anyOpen);
    }

    function closeAllTabbarSheets() {
      var openSheets = document.querySelectorAll(".tabbar-more[open]");
      for (var i = 0; i < openSheets.length; i++) {
        openSheets[i].open = false;
      }
      syncTabbarBackdrop();
    }

    function closeOpenTabbarSheets(event) {
      var target = event && event.target;
      var openSheets = document.querySelectorAll(".tabbar-more[open]");
      if (!openSheets.length) return;
      if (target && target.closest && (target.closest(".tabbar-sheet") || target.closest(".tabbar-more > summary"))) {
        return;
      }
      closeAllTabbarSheets();
    }

    Array.prototype.slice.call(document.querySelectorAll(".tabbar-more")).forEach(function (m) {
      m.addEventListener("toggle", syncTabbarBackdrop);
    });

    document.addEventListener("touchstart", function (event) {
      closeOpenTabbarSheets(event);
    }, { passive: true });

    document.addEventListener("click", function (event) {
      var target = event.target;
      if (target && target.closest && target.closest(".tabbar-sheet a")) {
        closeAllTabbarSheets();
        return;
      }
      closeOpenTabbarSheets(event);
    });

    document.addEventListener("keydown", function (event) {
      if (event.key !== "Escape") return;
      menus.forEach(function (menu) {
        if (menu.open) {
          clearTimer(menu);
          menu.open = false;
          sync(menu);
        }
      });
      closeAllTabbarSheets();
    });

    document.addEventListener("pointerdown", function (event) {
      var target = event.target;
      if (!target || !target.closest || !target.closest(".primary-nav")) {
        menus.forEach(function (menu) {
          if (menu.open) {
            clearTimer(menu);
            menu.open = false;
            sync(menu);
          }
        });
      }
      closeOpenTabbarSheets(event);
    });
  }

  function initPwaInstall() {
    if ("serviceWorker" in navigator) {
      var registerSw = function () {
        navigator.serviceWorker.register("/sw.js").catch(function () {});
      };
      if (document.readyState === "complete") {
        registerSw();
      } else {
        window.addEventListener("load", registerSw);
      }
    }

    if (window.location.pathname === "/offline.html") return;

    var isStandalone =
      (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) ||
      window.navigator.standalone === true;
    if (isStandalone) return;

    function isDismissed() {
      try {
        var raw = window.localStorage.getItem(PWA_DISMISS_KEY);
        return raw ? Number(raw) > Date.now() : false;
      } catch (error) {
        return false;
      }
    }

    function setDismissed(days) {
      try {
        window.localStorage.setItem(PWA_DISMISS_KEY, String(Date.now() + days * 86400000));
      } catch (error) {}
    }

    function hideBanner() {
      var existing = document.getElementById("sga-pwa-banner");
      if (existing) existing.remove();
    }

    function hideInstallButtons() {
      hideBanner();
      var modal = document.getElementById("sga-pwa-modal");
      if (modal) modal.remove();
      var sheetBtn = document.getElementById("sga-pwa-sheet-btn");
      if (sheetBtn) sheetBtn.remove();
    }

    var ua = window.navigator.userAgent || "";
    var isIosDevice = /iPhone|iPad|iPod/i.test(ua) || (ua.indexOf("Macintosh") !== -1 && navigator.maxTouchPoints > 1);
    var isIosChrome = isIosDevice && /CriOS/i.test(ua);
    var isInAppBrowser = /FBAN|FBAV|Instagram|Line\/|Telegram|WhatsApp|MicroMessenger/i.test(ua);

    function triggerNativeInstall() {
      if (!deferredInstallPrompt) return false;
      var promptEvent = deferredInstallPrompt;
      deferredInstallPrompt = null;
      promptEvent.prompt();
      if (promptEvent.userChoice && typeof promptEvent.userChoice.then === "function") {
        promptEvent.userChoice.then(function (choice) {
          if (choice && choice.outcome === "accepted") {
            setDismissed(365);
            hideInstallButtons();
          } else {
            setDismissed(14);
            hideBanner();
          }
        }).catch(function () {
          hideBanner();
        });
      } else {
        hideBanner();
      }
      return true;
    }

    function openInstallGuide() {
      if (!document.body) return;
      var existing = document.getElementById("sga-pwa-modal");
      if (existing) existing.remove();

      var shareIcon = '<span class="sga-pwa-key" aria-hidden="true"><svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12"/><path d="m7 8 5-5 5 5"/><path d="M5 14v5a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-5"/></svg></span>';
      var plusIcon = '<span class="sga-pwa-key" aria-hidden="true">+</span>';
      var title = "Add SG Alerts to Home Screen";
      var stepsHtml = "";

      if (isInAppBrowser) {
        var targetBrowser = isIosDevice ? "Safari" : "Chrome";
        stepsHtml =
          '<li><span>1</span><p>Tap <strong>&bull;&bull;&bull;</strong> or <strong>&#8942;</strong> in the corner and choose <strong>Open in ' + targetBrowser + '</strong>.</p></li>' +
          '<li><span>2</span><p>Once in ' + targetBrowser + ', tap <strong>Install</strong>' + (isIosDevice ? ' or ' + shareIcon + ' <strong>Share &rarr; Add to Home Screen</strong>' : '') + '.</p></li>';
      } else if (isIosChrome) {
        stepsHtml =
          '<li><span>1</span><p>Tap the <strong>Share</strong> icon ' + shareIcon + ' at the <strong>top-right</strong> of Chrome.</p></li>' +
          '<li><span>2</span><p>Scroll down, tap ' + plusIcon + ' <strong>Add to Home Screen</strong>, then tap <strong>Add</strong>.</p></li>';
      } else if (isIosDevice) {
        stepsHtml =
          '<li><span>1</span><p>Tap the <strong>Share</strong> icon ' + shareIcon + ' at the <strong>bottom bar</strong> of Safari.</p></li>' +
          '<li><span>2</span><p>Scroll down, tap ' + plusIcon + ' <strong>Add to Home Screen</strong>, then tap <strong>Add</strong>.</p></li>';
      } else {
        stepsHtml =
          '<li><span>1</span><p>Tap your browser menu <strong>&#8942;</strong> (top-right).</p></li>' +
          '<li><span>2</span><p>Choose <strong>Install app</strong> or <strong>Add to Home screen</strong>.</p></li>';
      }

      var modal = document.createElement("div");
      modal.id = "sga-pwa-modal";
      modal.className = "sga-pwa-modal";
      modal.setAttribute("role", "dialog");
      modal.setAttribute("aria-modal", "true");
      modal.setAttribute("aria-label", title);
      modal.innerHTML =
        '<div class="sga-pwa-modal-card">' +
          '<div class="sga-pwa-modal-head">' +
            '<div class="sga-pwa-main">' +
              '<img class="sga-pwa-icon" src="/assets/logo-96.webp" alt="" width="36" height="36">' +
              '<div><strong>' + title + '</strong><span>1-tap access to checkpoints, parking &amp; rain radar.</span></div>' +
            '</div>' +
            '<button type="button" class="sga-pwa-close" data-pwa-modal-close="1" aria-label="Close">&times;</button>' +
          '</div>' +
          '<ol class="sga-pwa-steps">' + stepsHtml + '</ol>' +
          '<button type="button" class="sga-pwa-install sga-pwa-modal-done" data-pwa-modal-close="1">Got it</button>' +
        '</div>';

      function closeModal() {
        modal.remove();
        document.removeEventListener("keydown", onKey);
      }
      function onKey(e) {
        if (e.key === "Escape") closeModal();
      }
      modal.addEventListener("click", function (e) {
        if (e.target === modal || e.target.closest("[data-pwa-modal-close]")) closeModal();
      });
      document.addEventListener("keydown", onKey);
      document.body.appendChild(modal);
    }

    function injectMoreSheetButton() {
      var sheetLinks = document.querySelector("#tabbar-more-sheet .tabbar-sheet-links");
      if (!sheetLinks || document.getElementById("sga-pwa-sheet-btn")) return;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.id = "sga-pwa-sheet-btn";
      btn.className = "sga-pwa-sheet-btn";
      btn.textContent = "Add to Home Screen";
      btn.addEventListener("click", function () {
        var moreDetails = document.querySelector(".mobile-tabbar details.tabbar-more");
        if (moreDetails) moreDetails.removeAttribute("open");
        if (!triggerNativeInstall()) openInstallGuide();
      });
      sheetLinks.appendChild(btn);
    }
    injectMoreSheetButton();

    window.addEventListener("appinstalled", hideInstallButtons);

    function showBanner(kind) {
      if (isDismissed() || !document.body || document.getElementById("sga-pwa-banner")) return;

      var banner = document.createElement("aside");
      banner.id = "sga-pwa-banner";
      banner.className = "sga-pwa-banner";
      banner.setAttribute("role", "region");
      banner.setAttribute("aria-label", "Install SG Alerts app");

      var isGuideOnly = kind === "ios" || kind === "inapp";
      var subtitle = kind === "inapp"
        ? "Open in " + (isIosDevice ? "Safari" : "Chrome") + " to add SG Alerts to your home screen."
        : kind === "ios"
          ? "Add SG Alerts to your iPhone home screen for 1-tap access."
          : "Add SG Alerts to your home screen for 1-tap checkpoints, rain radar & parking.";

      var actionHtml = isGuideOnly
        ? '<button type="button" class="sga-pwa-install" data-pwa-guide="1">How to add</button>'
        : '<button type="button" class="sga-pwa-install" data-pwa-install="1">Install</button>';

      banner.innerHTML =
        '<div class="sga-pwa-main">' +
          '<img class="sga-pwa-icon" src="/assets/logo-96.webp" alt="" width="40" height="40">' +
          '<div class="sga-pwa-copy">' +
            '<strong>Add SG Alerts to Home</strong>' +
            '<span>' + subtitle + '</span>' +
          '</div>' +
        '</div>' +
        '<div class="sga-pwa-actions">' +
          actionHtml +
          '<button type="button" class="sga-pwa-close" data-pwa-dismiss="1" aria-label="Dismiss install prompt">&times;</button>' +
        '</div>';

      var installBtn = banner.querySelector("[data-pwa-install]");
      if (installBtn) {
        installBtn.addEventListener("click", function () {
          if (!triggerNativeInstall()) {
            hideBanner();
            openInstallGuide();
          }
        });
      }

      var guideBtn = banner.querySelector("[data-pwa-guide]");
      if (guideBtn) {
        guideBtn.addEventListener("click", function () {
          hideBanner();
          openInstallGuide();
        });
      }

      var closeBtn = banner.querySelector("[data-pwa-dismiss]");
      if (closeBtn) {
        closeBtn.addEventListener("click", function () {
          setDismissed(14);
          hideBanner();
        });
      }

      document.body.appendChild(banner);
    }

    pwaReadyCallback = showBanner;
    if (deferredInstallPrompt) {
      showBanner("android");
      return;
    }

    if ((isIosDevice || isInAppBrowser) && !isDismissed()) {
      window.setTimeout(function () {
        if (!deferredInstallPrompt) showBanner(isInAppBrowser ? "inapp" : "ios");
      }, 1500);
    }
  }

  function initHubTabs() {
    var groups = document.querySelectorAll("[data-hub-tabs]");
    if (!groups.length) return;
    Array.prototype.forEach.call(groups, function (group) {
      if (group.getAttribute("data-hub-tabs-wired") === "1") return;
      group.setAttribute("data-hub-tabs-wired", "1");
      var tabs = Array.prototype.slice.call(group.querySelectorAll('[role="tab"]'));
      var panels = Array.prototype.slice.call(group.querySelectorAll('[role="tabpanel"]'));
      function activate(tabId) {
        tabs.forEach(function (t) {
          var active = t.getAttribute("data-tab-target") === tabId;
          t.setAttribute("aria-selected", active ? "true" : "false");
          t.tabIndex = active ? 0 : -1;
        });
        panels.forEach(function (p) {
          p.hidden = p.getAttribute("data-tab-panel") !== tabId;
        });
      }
      tabs.forEach(function (t) {
        t.addEventListener("click", function () {
          activate(t.getAttribute("data-tab-target"));
        });
      });
    });
  }

  function initCompactSeoGuides() {
    var path = window.location.pathname || "/";
    if (path.indexOf("/guides/") === 0) return;
    var guides = document.querySelectorAll(".surface-card.seo-guide");
    if (!guides.length) return;
    var isParking = /\/parking(\.html)?$/i.test(path);

    for (var i = 0; i < guides.length; i++) {
      var section = guides[i];
      if (section.getAttribute("data-seo-compact") === "1") continue;
      // Keep live credit-card net petrol table expanded on petrol page
      if (section.querySelector("#petrol-discounts-title")) continue;
      section.setAttribute("data-seo-compact", "1");

      var h2 = section.querySelector("h2");
      var eyebrow = section.querySelector(".eyebrow");
      var titleText = h2 ? h2.textContent.trim() : "Reference Guide & FAQs";
      var kickerText = eyebrow ? eyebrow.textContent.trim() : "Reference guide";

      var details = document.createElement("details");
      details.className = "sga-seo-drawer";
      if (window.location.hash && section.querySelector(window.location.hash)) {
        details.open = true;
      }

      var summary = document.createElement("summary");
      summary.className = "sga-seo-drawer-summary";
      var guideHref = isParking ? "/guides/singapore-mall-hdb-parking-rates.html" : "/guides/";
      var guideLinkLabel = isParking ? "Open full Parking Guide \u2192" : "All Guides \u2192";
      summary.innerHTML =
        '<div class="sga-seo-drawer-titles">' +
          '<span class="sga-seo-drawer-kicker">' + kickerText.replace(/</g, "&lt;") + '</span>' +
          '<strong>' + titleText.replace(/</g, "&lt;") + '</strong>' +
        '</div>' +
        '<div class="sga-seo-drawer-cta">' +
          '<a class="sga-seo-drawer-link" href="' + guideHref + '">' + guideLinkLabel + '</a>' +
          '<span class="sga-seo-drawer-toggle">Read guide &amp; rates <svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></span>' +
        '</div>';

      // Prevent clicking the dedicated guide link from toggling the accordion
      var directLink = summary.querySelector(".sga-seo-drawer-link");
      if (directLink) {
        directLink.addEventListener("click", function (ev) {
          ev.stopPropagation();
        });
      }

      var body = document.createElement("div");
      body.className = "sga-seo-drawer-body";
      while (section.firstChild) {
        body.appendChild(section.firstChild);
      }

      details.appendChild(summary);
      details.appendChild(body);
      section.classList.add("is-seo-drawer-host");
      section.appendChild(details);
    }
  }

  function initFeedbackWidget() {
    if (document.body && document.body.getAttribute("data-no-feedback") === "1") return;
    var headerInner = document.querySelector(".site-header .header-inner");
    var themeControl = headerInner ? headerInner.querySelector(".theme-control") : null;
    if (headerInner && !headerInner.querySelector(".sga-fb-trigger")) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sga-fb-trigger";
      btn.setAttribute("aria-label", "Send feedback");
      btn.setAttribute("title", "Help us improve SG Alerts");
      btn.innerHTML =
        '<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>' +
        '<span class="sga-fb-trigger-label">Feedback</span>';
      btn.addEventListener("click", openFeedbackModal);
      if (themeControl) {
        headerInner.insertBefore(btn, themeControl);
      } else {
        headerInner.appendChild(btn);
      }
    }

    var footer = document.querySelector(".site-footer");
    if (footer && !footer.querySelector(".sga-fb-footer-prompt")) {
      var bar = document.createElement("div");
      bar.className = "sga-fb-footer-prompt";
      bar.innerHTML =
        '<span>Spotted wrong data or want a new feature on SG Alerts?</span>' +
        '<button type="button" class="sga-fb-footer-btn">Send feedback \u2192</button>';
      bar.querySelector("button").addEventListener("click", openFeedbackModal);
      footer.insertBefore(bar, footer.firstChild);
    }
  }

  function openFeedbackModal() {
    var existing = document.getElementById("sga-fb-backdrop");
    if (existing) {
      existing.hidden = false;
      var ta = existing.querySelector("textarea");
      if (ta) ta.focus();
      return;
    }

    var path = window.location.pathname || "/";
    var defaultTopic = /checkpoint|travel/i.test(path) ? "checkpoints" : "feature";
    var placeholders = {
      feature: "What feature or data would make SG Alerts more useful for you?",
      bug: "Which page, rate, or number looked off?",
      checkpoints: "Spotted an AI count or camera issue? Let us know which checkpoint & time.",
      general: "Tell us what you think — we read every note.",
    };

    var backdrop = document.createElement("div");
    backdrop.id = "sga-fb-backdrop";
    backdrop.className = "sga-fb-backdrop";
    backdrop.innerHTML =
      '<div class="sga-fb-modal" role="dialog" aria-modal="true" aria-labelledby="sga-fb-title">' +
        '<div class="sga-fb-head">' +
          '<div>' +
            '<h2 id="sga-fb-title">Help us improve SG Alerts</h2>' +
            '<p>Spot wrong data or want a new feature? We read every note.</p>' +
          '</div>' +
          '<button type="button" class="sga-fb-close" aria-label="Close feedback">\u00d7</button>' +
        '</div>' +
        '<form class="sga-fb-body" novalidate>' +
          '<div class="sga-fb-section">' +
            '<span class="sga-fb-label">Topic</span>' +
            '<div class="sga-fb-topics" role="radiogroup" aria-label="Feedback topic">' +
              '<button type="button" class="sga-fb-chip" data-topic="feature" aria-checked="false">Feature request</button>' +
              '<button type="button" class="sga-fb-chip" data-topic="bug" aria-checked="false">Bug / wrong data</button>' +
              '<button type="button" class="sga-fb-chip" data-topic="checkpoints" aria-checked="false">Checkpoints / AI</button>' +
              '<button type="button" class="sga-fb-chip" data-topic="general" aria-checked="false">General</button>' +
            '</div>' +
          '</div>' +
          '<div class="sga-fb-section">' +
            '<span class="sga-fb-label">How is your experience today? <small>(optional)</small></span>' +
            '<div class="sga-fb-ratings" role="radiogroup" aria-label="Experience rating">' +
              '<button type="button" class="sga-fb-rate" data-rating="1" aria-checked="false" title="Very bad">\ud83d\ude20</button>' +
              '<button type="button" class="sga-fb-rate" data-rating="2" aria-checked="false" title="Bad">\ud83d\ude15</button>' +
              '<button type="button" class="sga-fb-rate" data-rating="3" aria-checked="false" title="Okay">\ud83d\ude10</button>' +
              '<button type="button" class="sga-fb-rate" data-rating="4" aria-checked="false" title="Good">\ud83d\ude42</button>' +
              '<button type="button" class="sga-fb-rate" data-rating="5" aria-checked="false" title="Great">\ud83e\udd29</button>' +
            '</div>' +
          '</div>' +
          '<div class="sga-fb-section">' +
            '<label class="sga-fb-label" for="sga-fb-msg">Your feedback</label>' +
            '<textarea id="sga-fb-msg" class="sga-fb-textarea" rows="4" maxlength="2000" required></textarea>' +
          '</div>' +
          '<div class="sga-fb-section">' +
            '<label class="sga-fb-label" for="sga-fb-email">Email <small>(optional, only if you want a reply)</small></label>' +
            '<input id="sga-fb-email" class="sga-fb-input" type="email" maxlength="160" placeholder="you@example.com" autocomplete="email" />' +
          '</div>' +
          '<div class="sga-fb-status" role="status" aria-live="polite"></div>' +
          '<div class="sga-fb-actions">' +
            '<span class="sga-fb-privacy">Private — only the SG Alerts team sees this.</span>' +
            '<button type="submit" class="sga-fb-submit">Send feedback</button>' +
          '</div>' +
        '</form>' +
      '</div>';

    var state = { topic: defaultTopic, rating: null };
    var form = backdrop.querySelector("form");
    var textarea = backdrop.querySelector("#sga-fb-msg");
    var emailInput = backdrop.querySelector("#sga-fb-email");
    var statusEl = backdrop.querySelector(".sga-fb-status");
    var submitBtn = backdrop.querySelector(".sga-fb-submit");
    var topicBtns = backdrop.querySelectorAll(".sga-fb-chip");
    var rateBtns = backdrop.querySelectorAll(".sga-fb-rate");

    function selectTopic(t) {
      state.topic = t;
      for (var i = 0; i < topicBtns.length; i++) {
        var active = topicBtns[i].getAttribute("data-topic") === t;
        topicBtns[i].setAttribute("aria-checked", active ? "true" : "false");
        topicBtns[i].classList.toggle("is-active", active);
      }
      textarea.placeholder = placeholders[t] || placeholders.general;
    }

    function selectRating(r) {
      state.rating = state.rating === r ? null : r;
      for (var i = 0; i < rateBtns.length; i++) {
        var active = Number(rateBtns[i].getAttribute("data-rating")) === state.rating;
        rateBtns[i].setAttribute("aria-checked", active ? "true" : "false");
        rateBtns[i].classList.toggle("is-active", active);
      }
    }

    for (var i = 0; i < topicBtns.length; i++) {
      topicBtns[i].addEventListener("click", function () {
        selectTopic(this.getAttribute("data-topic"));
      });
    }
    for (var j = 0; j < rateBtns.length; j++) {
      rateBtns[j].addEventListener("click", function () {
        selectRating(Number(this.getAttribute("data-rating")));
      });
    }
    selectTopic(defaultTopic);

    function closeModal() {
      backdrop.hidden = true;
    }

    backdrop.querySelector(".sga-fb-close").addEventListener("click", closeModal);
    backdrop.addEventListener("click", function (ev) {
      if (ev.target === backdrop) closeModal();
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && !backdrop.hidden) closeModal();
    });

    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var msg = (textarea.value || "").trim();
      if (msg.length < 3) {
        statusEl.textContent = "Please write a quick note (at least 3 characters).";
        statusEl.className = "sga-fb-status is-error";
        textarea.focus();
        return;
      }
      submitBtn.disabled = true;
      submitBtn.textContent = "Sending...";
      statusEl.textContent = "";
      statusEl.className = "sga-fb-status";

      var payload = {
        topic: state.topic,
        rating: state.rating,
        message: msg,
        email: (emailInput.value || "").trim(),
        page: window.location.pathname + (window.location.search || ""),
        viewport: window.innerWidth <= 640 ? "mobile (" + window.innerWidth + "px)" : "desktop (" + window.innerWidth + "px)",
      };

      fetch("https://sgalerts.com/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      })
        .then(function (res) {
          return res.json().then(function (data) {
            return { ok: res.ok && data && data.ok, error: data && data.error };
          });
        })
        .then(function (result) {
          if (!result.ok) {
            throw new Error(result.error || "Could not send feedback right now.");
          }
          textarea.value = "";
          emailInput.value = "";
          selectRating(state.rating);
          statusEl.textContent = "Thanks! We\u2019ve received your feedback.";
          statusEl.className = "sga-fb-status is-ok";
          submitBtn.textContent = "Sent \u2713";
          window.setTimeout(function () {
            closeModal();
            submitBtn.disabled = false;
            submitBtn.textContent = "Send feedback";
            statusEl.textContent = "";
          }, 1600);
        })
        .catch(function (err) {
          statusEl.textContent = err && err.message ? err.message : "Network error. Please try again.";
          statusEl.className = "sga-fb-status is-error";
          submitBtn.disabled = false;
          submitBtn.textContent = "Send feedback";
        });
    });

    document.body.appendChild(backdrop);
    textarea.focus();
  }

  var toastTimer = null;
  function showToast(message) {
    if (!document.body || !message) return;
    var el = document.getElementById("sga-toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "sga-toast";
      el.setAttribute("role", "status");
      el.setAttribute("aria-live", "polite");
      document.body.appendChild(el);
    }
    el.textContent = message;
    el.classList.add("is-open");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      el.classList.remove("is-open");
    }, 2400);
  }

  function initScrollPolish() {
    if (!document.body || document.getElementById("sga-scroll-progress")) return;
    var bar = document.createElement("div");
    bar.id = "sga-scroll-progress";
    bar.setAttribute("aria-hidden", "true");
    document.body.appendChild(bar);

    var ticking = false;
    function update() {
      ticking = false;
      var y = window.scrollY || document.documentElement.scrollTop || 0;
      document.documentElement.classList.toggle("is-scrolled", y > 12);
      var max = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
      if (max < 240) {
        bar.classList.remove("is-visible");
        return;
      }
      var pct = Math.min(1, Math.max(0, y / max));
      bar.style.transform = "scaleX(" + pct.toFixed(4) + ")";
      bar.classList.toggle("is-visible", y > 24);
    }
    window.addEventListener("scroll", function () {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(update);
      }
    }, { passive: true });
    update();
  }

  function buildLiveShareText() {
    var path = window.location.pathname || "/";
    var url = "https://sgalerts.com" + path;
    if (/\/(travel|woodlands-checkpoint|tuas-checkpoint)(\.html)?$/i.test(path)) {
      var lines = ["SG–JB Live Checkpoint Update (SG Alerts)"];
      [["woodlands", "Woodlands"], ["tuas", "Tuas"]].forEach(function (pair) {
        var panel = document.querySelector('[data-checkpoint-ai="' + pair[0] + '"]');
        if (!panel) return;
        var pills = panel.querySelectorAll(".ai-dir-item");
        var eta = panel.querySelector('[data-panel-eta="' + pair[0] + '"]');
        var rain = panel.querySelector('[data-panel-weather="' + pair[0] + '"]');
        var parts = [];
        for (var i = 0; i < pills.length; i++) {
          var t = (pills[i].textContent || "").replace(/\s+/g, " ").trim();
          if (t) parts.push(t);
        }
        var extra = [];
        if (eta && eta.textContent && eta.textContent.trim() !== "Updating") extra.push("Car " + eta.textContent.trim());
        if (rain && rain.textContent) extra.push(rain.textContent.trim());
        if (parts.length) lines.push(pair[1] + ": " + parts.join(" · ") + (extra.length ? " (" + extra.join(" · ") + ")" : ""));
      });
      lines.push("Live cameras: " + url);
      return lines.join("\n");
    }
    var h1 = document.querySelector("main h1");
    var title = h1 ? h1.textContent.trim() : document.title;
    return title + " — Live on SG Alerts\n" + url;
  }

  function initQuickShare() {
    var path = window.location.pathname || "/";
    var shareable = /\/(travel|woodlands-checkpoint|tuas-checkpoint|4d-results|toto-results|latest-coe-prices|singapore-petrol-prices|parking)(\.html)?$|^\/weather\/?$/i;
    if (!shareable.test(path)) return;

    var host =
      document.querySelector("#cp-panel-woodlands .card-actions") ||
      document.querySelector(".specialist-hero-actions") ||
      document.querySelector(".page-hero");
    if (!host || host.querySelector(".sga-share-btn")) return;

    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "sga-share-btn";
    btn.setAttribute("aria-label", "Share live update");
    btn.innerHTML =
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg>' +
      '<span>Share</span>';

    btn.addEventListener("click", function () {
      var text = buildLiveShareText();
      var url = "https://sgalerts.com" + path;
      if (navigator.share && window.innerWidth <= 900) {
        navigator.share({ title: document.title, text: text, url: url }).catch(function () {});
        return;
      }
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        navigator.clipboard.writeText(text).then(function () {
          showToast("Copied live update — ready to paste in WhatsApp / Telegram!");
        }).catch(function () {
          showToast("Link: " + url);
        });
      } else {
        showToast("Link: " + url);
      }
    });

    if (host.classList.contains("card-actions") || host.classList.contains("specialist-hero-actions")) {
      host.insertBefore(btn, host.firstChild);
    } else {
      var wrap = document.createElement("div");
      wrap.className = "specialist-hero-actions";
      wrap.appendChild(btn);
      host.appendChild(wrap);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
