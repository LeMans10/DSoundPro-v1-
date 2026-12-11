/* DSoundPro Client Telemetry — Global Error Capture, Breadcrumbs & Local Backend Relay */

(function initDSoundTelemetry() {
  const MAX_BREADCRUMBS = 20;
  const DEDUPE_WINDOW_MS = 5000;
  const breadcrumbs = [];
  const recentSignatures = new Map();
  let enabled = false;

  function detectClientPlatform() {
    if (typeof window !== "undefined" && window.DSoundAndroid) return "android_webview";
    const ua = (navigator.userAgent || "").toLowerCase();
    const isIOS =
      /iphone|ipad|ipod/.test(ua) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    if (isIOS) {
      return window.navigator.standalone ? "ios_pwa" : "ios_safari";
    }
    if (/android/.test(ua)) return "android_web";
    if (/win/.test(ua)) return "windows_web";
    if (/linux/.test(ua)) return "linux_web";
    if (/mac/.test(ua)) return "macos_web";
    return "web";
  }

  function sanitizeText(str, maxLen = 1200) {
    if (str == null) return "";
    let out = String(str);
    // Strip potential LAN tokens or local home paths before leaving the browser
    out = out.replace(/([?&]token=)[^&\s]+/gi, "$1<REDACTED>");
    out = out.replace(/(C:\\Users\\|\/home\/|\/Users\/)[^\\/\s]+/gi, "$1<USER>");
    return out.slice(0, maxLen);
  }

  function addBreadcrumb(category, message, data = null, level = "info") {
    breadcrumbs.push({
      ts: new Date().toISOString(),
      category: sanitizeText(category || "ui", 40),
      message: sanitizeText(message || "", 240),
      level: level || "info",
      data: data && typeof data === "object" ? data : undefined,
    });
    if (breadcrumbs.length > MAX_BREADCRUMBS) {
      breadcrumbs.shift();
    }
  }

  function getBreadcrumbs() {
    return breadcrumbs.slice();
  }

  function shouldSkipDuplicate(sig) {
    const now = Date.now();
    const last = recentSignatures.get(sig);
    if (last && now - last < DEDUPE_WINDOW_MS) return true;
    recentSignatures.set(sig, now);
    if (recentSignatures.size > 60) {
      const oldestKey = recentSignatures.keys().next().value;
      recentSignatures.delete(oldestKey);
    }
    return false;
  }

  function buildClientMeta() {
    return {
      client_platform: detectClientPlatform(),
      standalone: Boolean(
        window.navigator.standalone ||
          (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches)
      ),
      online: navigator.onLine !== false,
      viewport: `${window.innerWidth || 0}x${window.innerHeight || 0}`,
      language: navigator.language || "",
    };
  }

  function sendToLocalBackend(payload) {
    if (!enabled) return;
    try {
      fetch("/api/telemetry/event", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        keepalive: true,
      }).catch(() => {});
    } catch (_) {}
  }

  function captureError(errorOrMessage, opts = {}) {
    const category = opts.category || "js_runtime";
    const level = opts.level || "error";
    const errObj = errorOrMessage instanceof Error ? errorOrMessage : null;
    const message = sanitizeText(
      errObj ? errObj.message || errObj.name : String(errorOrMessage || "Unknown frontend error"),
      500
    );
    const errorType = sanitizeText(
      opts.errorType || (errObj ? errObj.name : "FrontendError"),
      80
    );
    const stack = sanitizeText(
      opts.stack || (errObj && errObj.stack ? errObj.stack : ""),
      3000
    );

    addBreadcrumb(category, `${errorType}: ${message}`, opts.context || null, level);

    const sig = `${category}|${errorType}|${message.slice(0, 120)}`;
    if (shouldSkipDuplicate(sig)) return;

    sendToLocalBackend({
      category,
      level,
      error_type: errorType,
      message,
      stack,
      context: {
        ...(opts.context || {}),
        ...buildClientMeta(),
      },
      breadcrumbs: getBreadcrumbs(),
    });
  }

  function setEnabled(flag) {
    enabled = Boolean(flag);
  }

  function isEnabled() {
    return enabled;
  }

  // Global JS runtime error listener
  window.addEventListener("error", (event) => {
    try {
      const target = event.target;
      // Ignore noisy non-JS resource errors unless script/link
      if (target && target !== window && !event.error) return;
      const err = event.error || new Error(event.message || "Script error");
      captureError(err, {
        category: "js_runtime",
        context: {
          filename: sanitizeText(event.filename || "", 200),
          lineno: event.lineno || 0,
          colno: event.colno || 0,
        },
      });
    } catch (_) {}
  });

  // Unhandled Promise rejections
  window.addEventListener("unhandledrejection", (event) => {
    try {
      const reason = event.reason;
      if (reason && reason.name === "AbortError") return;
      captureError(reason instanceof Error ? reason : String(reason || "Unhandled rejection"), {
        category: "js_unhandled_rejection",
        errorType: reason && reason.name ? reason.name : "UnhandledRejection",
      });
    } catch (_) {}
  });

  window.DSoundTelemetry = {
    setEnabled,
    isEnabled,
    addBreadcrumb,
    getBreadcrumbs,
    captureError,
    buildClientMeta,
  };
})();
