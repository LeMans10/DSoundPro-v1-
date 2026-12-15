/* DSoundPro Audio Engine: HTML5 Audio + Web Audio 5-Band EQ + Live Visualizer + Media Session + Sleep Timer */

const EQ_BANDS = [60, 230, 910, 3600, 14000];
const EQ_LABELS = ["60Hz", "230Hz", "910Hz", "3.6kHz", "14kHz"];

const EQ_PRESETS = {
  Flat: [0, 0, 0, 0, 0],
  "Bass Boost": [6, 4, 0, 0, 1],
  Pop: [-1, 2, 4, 2, -1],
  Rock: [4, 2, -1, 3, 4],
  Electrónica: [5, 3, 0, 2, 5],
  Vocal: [-2, 1, 5, 3, 0],
  Acústico: [2, 1, 2, 2, 1],
};

class AudioEngine {
  constructor() {
    this.audio = new Audio();
    this.audio.crossOrigin = "anonymous";
    this.audio.preload = "auto";
    this.audio.volume = 0.85;

    // Secondary deck for true overlapping dual-deck crossfade
    this.fadeDeck = new Audio();
    this.fadeDeck.crossOrigin = "anonymous";
    this.fadeDeck.preload = "auto";
    this.fadeDeck.volume = 0.85;
    this._fadeCleanupTimer = null;

    this.ctx = null;
    this.source = null;
    this.fadeSource = null;
    this.primaryGain = null;
    this.fadeDeckGain = null;
    this.filters = [];
    this.compressor = null;
    this.normGain = null;
    this.analyser = null;
    this.masterGain = null;
    this.crossfade = false;
    this.normalizeVolume = false;
    this.isDucked = false;
    this._preDuckVolume = 0.85;
    this.eqGains = [0, 0, 0, 0, 0];
    this.eqPreset = "Flat";
    this.customPresets = {};
    this.playbackRate = 1.0;
    this.outputDeviceId = "default";
    this.outputDeviceLabel = "Predeterminado del sistema";
    this._outputChangeListeners = new Set();

    this.sleepTimeout = null;
    this.sleepFadeTimeout = null;
    this.sleepFadeInterval = null;
    this._sleepPreFadeVolume = null;
    this.sleepEndOfTrack = false;
    this.sleepMode = "off";
    this.sleepLabel = "Apagado";
    this._isTrackLikedResolver = null;

    this.visualizerRaf = null;
    this.visualizerCanvases = new Set();
    this.themeRgb = "43, 89, 255";
    this.themeBrightRgb = "96, 136, 255";

    this.audio.addEventListener("playing", () => this._syncVisualizerState());
    this.audio.addEventListener("pause", () => this._syncVisualizerState());
    this.audio.addEventListener("ended", () => this._syncVisualizerState());
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", () => this._syncVisualizerState());
    }
    this._initAudioOutputWatcher();
  }

  _initAudioOutputWatcher() {
    try {
      if (navigator.mediaDevices && typeof navigator.mediaDevices.addEventListener === "function") {
        navigator.mediaDevices.addEventListener("devicechange", () => this._notifyOutputChange());
      }
    } catch (_) {}
    if (typeof window !== "undefined") {
      window.__dsoundAudioOutputsChanged = () => this._notifyOutputChange();
    }
  }

  _notifyOutputChange() {
    this._outputChangeListeners.forEach((cb) => {
      try {
        cb();
      } catch (_) {}
    });
  }

  onAudioOutputsChanged(cb) {
    if (typeof cb !== "function") return () => {};
    this._outputChangeListeners.add(cb);
    return () => this._outputChangeListeners.delete(cb);
  }

  hasAndroidAudioBridge() {
    return Boolean(
      typeof window !== "undefined" &&
      window.DSoundAndroid &&
      typeof window.DSoundAndroid.getAudioOutputsJson === "function" &&
      typeof window.DSoundAndroid.setAudioOutput === "function"
    );
  }

  getAudioOutputCapabilities() {
    const isAndroidBridge = this.hasAndroidAudioBridge();
    const canSetSink =
      typeof HTMLMediaElement !== "undefined" &&
      typeof HTMLMediaElement.prototype.setSinkId === "function";
    const canCtxSink =
      typeof AudioContext !== "undefined" &&
      typeof AudioContext.prototype.setSinkId === "function";
    const canSelectOutput = Boolean(
      typeof navigator !== "undefined" &&
      navigator.mediaDevices &&
      typeof navigator.mediaDevices.selectAudioOutput === "function"
    );
    const canEnumerate = Boolean(
      typeof navigator !== "undefined" &&
      navigator.mediaDevices &&
      typeof navigator.mediaDevices.enumerateDevices === "function"
    );
    return {
      mode: isAndroidBridge ? "android" : canSetSink || canCtxSink ? "web" : "unsupported",
      canSetSink: isAndroidBridge || canSetSink || canCtxSink,
      canSelectOutput,
      canOpenSystemPicker: Boolean(
        isAndroidBridge &&
        window.DSoundAndroid &&
        typeof window.DSoundAndroid.openSystemAudioOutputPicker === "function"
      ),
      canEnumerate: isAndroidBridge || canEnumerate,
    };
  }

  async listAudioOutputs() {
    if (this.hasAndroidAudioBridge()) {
      try {
        const parsed = JSON.parse(window.DSoundAndroid.getAudioOutputsJson() || "{}");
        const devices = Array.isArray(parsed.devices) && parsed.devices.length
          ? parsed.devices
          : [{ id: "default", label: "Predeterminado del sistema" }];
        if (parsed.activeId) this.outputDeviceId = parsed.activeId;
        const activeDev = devices.find((d) => d.id === this.outputDeviceId);
        if (activeDev) this.outputDeviceLabel = activeDev.label;
        return {
          mode: "android",
          activeId: this.outputDeviceId,
          devices,
          needsPermission: false,
        };
      } catch (_) {
        return {
          mode: "android",
          activeId: "default",
          devices: [{ id: "default", label: "Predeterminado del sistema" }],
          needsPermission: false,
        };
      }
    }

    const caps = this.getAudioOutputCapabilities();
    const devices = [{ id: "default", label: "Predeterminado del sistema" }];
    let needsPermission = false;
    if (caps.canEnumerate) {
      try {
        const raw = await navigator.mediaDevices.enumerateDevices();
        const outs = raw.filter((d) => d.kind === "audiooutput");
        const seenIds = new Set(["default", ""]);
        let idx = 1;
        for (const d of outs) {
          const did = d.deviceId || "";
          if (!did) {
            needsPermission = true;
            continue;
          }
          if (seenIds.has(did)) continue;
          seenIds.add(did);
          const cleanLabel = (d.label || "").trim();
          if (!cleanLabel) needsPermission = true;
          const label = cleanLabel || (did === "communications" ? "Dispositivo de comunicaciones" : `Salida de audio ${idx}`);
          devices.push({ id: did, label });
          idx += 1;
        }
        if (outs.length === 0) needsPermission = true;
      } catch (_) {
        needsPermission = true;
      }
    }
    if (
      this.outputDeviceId &&
      this.outputDeviceId !== "default" &&
      !devices.some((d) => d.id === this.outputDeviceId)
    ) {
      devices.push({
        id: this.outputDeviceId,
        label: this.outputDeviceLabel || "Salida guardada",
      });
    }
    return {
      mode: caps.mode,
      activeId: this.outputDeviceId || "default",
      devices,
      needsPermission,
    };
  }

  async pickAudioOutput() {
    if (this.hasAndroidAudioBridge() && typeof window.DSoundAndroid.openSystemAudioOutputPicker === "function") {
      window.DSoundAndroid.openSystemAudioOutputPicker();
      return { ok: true, openedSystemPicker: true };
    }
    if (
      typeof navigator !== "undefined" &&
      navigator.mediaDevices &&
      typeof navigator.mediaDevices.selectAudioOutput === "function"
    ) {
      try {
        const picked = await navigator.mediaDevices.selectAudioOutput();
        if (picked && picked.deviceId) {
          return await this.setAudioOutput(picked.deviceId, picked.label || "");
        }
        return { ok: false, cancelled: true };
      } catch (err) {
        if (err && (err.name === "NotAllowedError" || err.name === "AbortError")) {
          return { ok: false, cancelled: true };
        }
        // Fall through to enumerate unlock if browser rejects selectAudioOutput
      }
    }
    if (
      typeof navigator !== "undefined" &&
      navigator.mediaDevices &&
      typeof navigator.mediaDevices.getUserMedia === "function"
    ) {
      try {
        const tmpStream = await navigator.mediaDevices.getUserMedia({ audio: true });
        tmpStream.getTracks().forEach((t) => {
          try {
            t.stop();
          } catch (_) {}
        });
        const listed = await this.listAudioOutputs();
        return { ok: true, unlockedList: true, devices: listed.devices };
      } catch (err) {
        if (err && (err.name === "NotAllowedError" || err.name === "AbortError" || err.name === "NotFoundError")) {
          return {
            ok: false,
            cancelled: true,
            error: "Permiso de detección no concedido; puedes usar el selector del sistema.",
          };
        }
        return { ok: false, error: err?.message || "No se pudieron listar las salidas de audio" };
      }
    }
    return { ok: false, unsupported: true };
  }

  async setAudioOutput(deviceId, label = "", opts = {}) {
    const targetId = deviceId && String(deviceId).trim() ? String(deviceId).trim() : "default";
    const fromUser = Boolean(opts && opts.fromUser);

    if (this.hasAndroidAudioBridge()) {
      try {
        const parsed = JSON.parse(window.DSoundAndroid.setAudioOutput(targetId) || "{}");
        if (parsed.ok) {
          this.outputDeviceId = parsed.id || targetId;
          this.outputDeviceLabel = parsed.label || label || "Predeterminado del sistema";
        } else if (parsed.fallback) {
          this.outputDeviceId = "default";
          this.outputDeviceLabel = "Predeterminado del sistema";
        }
        return parsed;
      } catch (err) {
        return { ok: false, error: err?.message || "Error cambiando salida de audio" };
      }
    }

    const sinkArg = targetId === "default" ? "" : targetId;
    const canCtxSink =
      typeof AudioContext !== "undefined" &&
      typeof AudioContext.prototype.setSinkId === "function";
    const canElSink = typeof this.audio.setSinkId === "function";
    if (!canCtxSink && !canElSink) {
      return { ok: false, unsupported: true, error: "Tu navegador no permite cambiar la salida de audio" };
    }

    // On an explicit user click, initialize the Web Audio graph if needed so AudioContext.setSinkId
    // routes both primary & crossfade decks reliably without hitting idle-element AbortError.
    if (fromUser && !this.ctx && canCtxSink) {
      this.ensureGraph();
    }

    let applied = false;
    let lastErr = null;

    // 1. Primary path when Web Audio graph is active: AudioContext.setSinkId controls hardware output
    // for all MediaElementAudioSourceNodes (both audio and fadeDeck).
    if (this.ctx && typeof this.ctx.setSinkId === "function") {
      try {
        await this.ctx.setSinkId(sinkArg);
        applied = true;
      } catch (err) {
        lastErr = err;
      }
    }

    // 2. Fallback / pre-graph path: setSinkId on HTMLAudioElement only when Web Audio did not handle it.
    if (!applied && canElSink) {
      try {
        await this.audio.setSinkId(sinkArg);
        applied = true;
      } catch (err) {
        lastErr = err;
      }
      if (applied && typeof this.fadeDeck.setSinkId === "function") {
        // Never fail the whole switch if the idle crossfade deck rejects setSinkId
        this.fadeDeck.setSinkId(sinkArg).catch(() => {});
      }
    }

    if (applied) {
      this.outputDeviceId = targetId;
      this.outputDeviceLabel =
        targetId === "default"
          ? "Predeterminado del sistema"
          : (label || this.outputDeviceLabel || "Salida seleccionada");
      return { ok: true, id: this.outputDeviceId, label: this.outputDeviceLabel };
    }

    // If audio element has no source loaded yet (silent restore on startup), defer until ensureGraph()
    if (!fromUser && lastErr && lastErr.name === "AbortError") {
      this.outputDeviceId = targetId;
      this.outputDeviceLabel = label || "Salida guardada";
      return { ok: true, deferred: true, id: this.outputDeviceId, label: this.outputDeviceLabel };
    }

    // If saved device was unplugged, gracefully fall back to system default
    if (targetId !== "default" && lastErr && lastErr.name === "NotFoundError") {
      try {
        if (this.ctx && typeof this.ctx.setSinkId === "function") await this.ctx.setSinkId("");
        else if (canElSink) await this.audio.setSinkId("");
      } catch (_) {}
      this.outputDeviceId = "default";
      this.outputDeviceLabel = "Predeterminado del sistema";
      return {
        ok: false,
        fallback: true,
        id: "default",
        error: "Ese dispositivo de audio ya no está conectado; se usó el predeterminado",
      };
    }

    return {
      ok: false,
      error: lastErr?.message || "No se pudo cambiar la salida de audio",
    };
  }

  setThemeColors(rgb, brightRgb) {
    if (rgb) this.themeRgb = rgb;
    if (brightRgb) this.themeBrightRgb = brightRgb;
  }

  needsWebAudioGraph() {
    const hasCustomEq = this.eqGains.some((g) => Math.abs(Number(g) || 0) > 0.01);
    const hasCustomWebOut =
      !this.hasAndroidAudioBridge() &&
      this.outputDeviceId &&
      this.outputDeviceId !== "default";
    return Boolean(
      hasCustomEq ||
      this.normalizeVolume ||
      this.crossfade ||
      hasCustomWebOut ||
      this.visualizerCanvases.size > 0
    );
  }

  ensureGraph() {
    if (this.ctx) {
      if (this.ctx.state === "suspended") {
        this.ctx.resume().catch(() => {});
      }
      return;
    }
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      this.ctx = new AudioCtx();
      if (
        this.outputDeviceId &&
        this.outputDeviceId !== "default" &&
        typeof this.ctx.setSinkId === "function"
      ) {
        this.ctx.setSinkId(this.outputDeviceId).catch(() => {});
      }
      this.source = this.ctx.createMediaElementSource(this.audio);
      this.fadeSource = this.ctx.createMediaElementSource(this.fadeDeck);
      this.primaryGain = this.ctx.createGain();
      this.primaryGain.gain.value = 1.0;
      this.fadeDeckGain = this.ctx.createGain();
      this.fadeDeckGain.gain.value = 0.0;

      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 128;
      this.analyser.smoothingTimeConstant = 0.82;

      this.filters = EQ_BANDS.map((freq, idx) => {
        const f = this.ctx.createBiquadFilter();
        f.type = idx === 0 ? "lowshelf" : idx === EQ_BANDS.length - 1 ? "highshelf" : "peaking";
        f.frequency.value = freq;
        f.Q.value = 1.0;
        f.gain.value = this.eqGains[idx] || 0;
        return f;
      });

      this.compressor = this.ctx.createDynamicsCompressor();
      this.normGain = this.ctx.createGain();
      this._applyNormalizationParams();

      this.source.connect(this.primaryGain);
      this.fadeSource.connect(this.fadeDeckGain);
      this.primaryGain.connect(this.filters[0]);
      this.fadeDeckGain.connect(this.filters[0]);

      let node = this.filters[0];
      for (let i = 1; i < this.filters.length; i++) {
        node.connect(this.filters[i]);
        node = this.filters[i];
      }
      this.masterGain = this.ctx.createGain();
      this.masterGain.gain.value = this.isDucked ? 0.25 : 1.0;
      node.connect(this.compressor);
      this.compressor.connect(this.normGain);
      this.normGain.connect(this.analyser);
      this.analyser.connect(this.masterGain);
      this.masterGain.connect(this.ctx.destination);
      this._syncVisualizerState();
    } catch (err) {
      console.warn("Web Audio EQ no disponible:", err);
    }
  }

  _applyNormalizationParams() {
    if (!this.compressor || !this.normGain || !this.ctx) return;
    const now = this.ctx.currentTime;
    try {
      if (this.normalizeVolume) {
        this.compressor.threshold.setTargetAtTime(-20, now, 0.05);
        this.compressor.knee.setTargetAtTime(18, now, 0.05);
        this.compressor.ratio.setTargetAtTime(4.5, now, 0.05);
        this.compressor.attack.setTargetAtTime(0.005, now, 0.05);
        this.compressor.release.setTargetAtTime(0.2, now, 0.05);
        this.normGain.gain.setTargetAtTime(1.22, now, 0.08);
      } else {
        this.compressor.threshold.setTargetAtTime(0, now, 0.05);
        this.compressor.knee.setTargetAtTime(0, now, 0.05);
        this.compressor.ratio.setTargetAtTime(1, now, 0.05);
        this.normGain.gain.setTargetAtTime(1.0, now, 0.08);
      }
    } catch (_) {}
  }

  setNormalizeVolume(enabled) {
    this.normalizeVolume = Boolean(enabled);
    this._applyNormalizationParams();
  }

  setCrossfade(enabled) {
    this.crossfade = Boolean(enabled);
    if (!this.crossfade) {
      this.stopFadeDeck();
      this.resetGain();
    }
  }

  stopFadeDeck() {
    if (this._fadeCleanupTimer) {
      clearTimeout(this._fadeCleanupTimer);
      this._fadeCleanupTimer = null;
    }
    this._gaplessPreloadedUrl = "";
    try {
      this.fadeDeck.pause();
      this.fadeDeck.removeAttribute("src");
      this.fadeDeck.load();
    } catch (_) {}
    if (this.fadeDeckGain && this.ctx) {
      try {
        const now = this.ctx.currentTime;
        this.fadeDeckGain.gain.cancelScheduledValues(now);
        this.fadeDeckGain.gain.setValueAtTime(0.0, now);
      } catch (_) {}
    }
  }

  /**
   * Warm the backend stream cache & browser buffer (~256 KB Range prefetch) ~12s before track end.
   * Avoids opening a duplicate competing full stream on fadeDeck while guaranteeing instant start.
   */
  preloadNextGapless(streamUrl) {
    if (this.crossfade || !streamUrl || this._gaplessPreloadedUrl === streamUrl) return;
    this._gaplessPreloadedUrl = streamUrl;
    try {
      if (this._gaplessAbort) {
        try {
          this._gaplessAbort.abort();
        } catch (_) {}
      }
      this._gaplessAbort = typeof AbortController !== "undefined" ? new AbortController() : null;
      fetch(streamUrl, {
        method: "GET",
        headers: { Range: "bytes=0-262143" },
        signal: this._gaplessAbort ? this._gaplessAbort.signal : undefined,
      })
        .then((r) => (r.ok ? r.arrayBuffer() : null))
        .catch(() => {});
    } catch (_) {}
  }

  clearGaplessPreload() {
    if (!this._gaplessPreloadedUrl) return;
    this._gaplessPreloadedUrl = "";
    if (this._gaplessAbort) {
      try {
        this._gaplessAbort.abort();
      } catch (_) {}
      this._gaplessAbort = null;
    }
  }

  /**
   * Hand off the currently playing audio onto the secondary fadeDeck so it smoothly
   * overlaps & fades out while the primary deck loads and fades in the next track.
   */
  handoffToFadeDeck(durationSec = 2.6) {
    if (
      !this.crossfade ||
      !this.ctx ||
      !this.fadeDeckGain ||
      !this.audio.src ||
      this.audio.paused ||
      this.audio.readyState < 3
    ) {
      return false;
    }
    try {
      this.stopFadeDeck();
      const srcToClone = this.audio.src;
      this.fadeDeck.muted = false;
      this.fadeDeck.src = srcToClone;
      this.fadeDeck.volume = this.audio.volume;
      this.fadeDeck.playbackRate = this.audio.playbackRate || 1.0;
      const curPos = this.audio.currentTime || 0;
      let started = false;
      const startOverlap = () => {
        if (started || this.fadeDeck.src !== srcToClone) return;
        started = true;
        try {
          if (curPos > 0 && Number.isFinite(this.fadeDeck.duration) && curPos < this.fadeDeck.duration - 0.2) {
            this.fadeDeck.currentTime = curPos;
          }
          const now = this.ctx.currentTime;
          this.fadeDeckGain.gain.cancelScheduledValues(now);
          this.fadeDeckGain.gain.setValueAtTime(1.0, now);
          this.fadeDeckGain.gain.exponentialRampToValueAtTime(0.001, now + Math.max(0.5, durationSec));
          this.fadeDeck.play().catch(() => this.stopFadeDeck());
          this._fadeCleanupTimer = setTimeout(() => this.stopFadeDeck(), Math.round(durationSec * 1000) + 180);
        } catch (_) {
          this.stopFadeDeck();
        }
      };
      if (this.fadeDeck.readyState >= 1) {
        startOverlap();
      } else {
        this.fadeDeck.addEventListener("loadedmetadata", startOverlap, { once: true });
        this._fadeCleanupTimer = setTimeout(() => {
          if (!started) this.stopFadeDeck();
        }, 1800);
      }
      return true;
    } catch (_) {
      return false;
    }
  }

  fadeIn(durationSec = 2.4) {
    if (!this.crossfade || !this.primaryGain || !this.ctx) return;
    try {
      const now = this.ctx.currentTime;
      this.primaryGain.gain.cancelScheduledValues(now);
      this.primaryGain.gain.setValueAtTime(0.005, now);
      this.primaryGain.gain.exponentialRampToValueAtTime(1.0, now + Math.max(0.3, durationSec));
    } catch (_) {}
  }

  fadeOut(durationSec = 1.6) {
    if (!this.crossfade || !this.primaryGain || !this.ctx) return;
    try {
      const now = this.ctx.currentTime;
      this.primaryGain.gain.cancelScheduledValues(now);
      const cur = Math.max(0.02, this.primaryGain.gain.value || 1.0);
      this.primaryGain.gain.setValueAtTime(cur, now);
      this.primaryGain.gain.exponentialRampToValueAtTime(0.02, now + Math.max(0.2, durationSec));
    } catch (_) {}
  }

  resetGain() {
    if (this.primaryGain && this.ctx) {
      try {
        this.primaryGain.gain.cancelScheduledValues(this.ctx.currentTime);
        this.primaryGain.gain.setValueAtTime(1.0, this.ctx.currentTime);
      } catch (_) {}
    }
    if (this.masterGain && this.ctx) {
      try {
        this.masterGain.gain.cancelScheduledValues(this.ctx.currentTime);
        this.masterGain.gain.setValueAtTime(this.isDucked ? 0.25 : 1.0, this.ctx.currentTime);
      } catch (_) {}
    }
  }

  setDucking(ducked, factor = 0.25) {
    const next = Boolean(ducked);
    if (this.isDucked === next) return;
    this.isDucked = next;
    if (this.masterGain && this.ctx) {
      try {
        const now = this.ctx.currentTime;
        this.masterGain.gain.cancelScheduledValues(now);
        this.masterGain.gain.setTargetAtTime(next ? Math.max(0.1, factor) : 1.0, now, 0.08);
        return;
      } catch (_) {}
    }
    if (next) {
      this._preDuckVolume = this.audio.volume;
      this.audio.volume = Math.max(0.05, this._preDuckVolume * factor);
    } else {
      this.audio.volume = this._preDuckVolume ?? 0.85;
    }
  }

  setCustomPresets(map) {
    this.customPresets = map && typeof map === "object" ? { ...map } : {};
  }

  getPresetGains(name) {
    if (EQ_PRESETS[name]) return EQ_PRESETS[name];
    if (this.customPresets && Array.isArray(this.customPresets[name])) return this.customPresets[name];
    return null;
  }

  setBandGain(index, gainDb) {
    this.eqGains[index] = Number(gainDb);
    this.eqPreset = "Personalizado";
    if (this.filters[index]) {
      this.filters[index].gain.value = Number(gainDb);
    }
  }

  applyPreset(name) {
    const gains = this.getPresetGains(name) || EQ_PRESETS.Flat;
    this.eqPreset = this.getPresetGains(name) ? name : "Flat";
    this.eqGains = gains.map((g) => Number(g) || 0);
    this.filters.forEach((f, i) => {
      f.gain.value = this.eqGains[i] || 0;
    });
  }

  setPlaybackRate(rate) {
    this.playbackRate = Number(rate) || 1.0;
    this.audio.playbackRate = this.playbackRate;
  }

  setLikeStateResolver(fn) {
    this._isTrackLikedResolver = typeof fn === "function" ? fn : null;
  }

  _syncNativeSleepTimer(durationMs) {
    if (window.DSoundAndroid && typeof window.DSoundAndroid.setNativeSleepTimer === "function") {
      try {
        window.DSoundAndroid.setNativeSleepTimer(Math.max(0, Math.round(durationMs || 0)));
      } catch (_) {}
    }
  }

  _cancelSleepFadeAndRestore() {
    if (this.sleepFadeTimeout) {
      clearTimeout(this.sleepFadeTimeout);
      this.sleepFadeTimeout = null;
    }
    if (this.sleepFadeInterval) {
      clearInterval(this.sleepFadeInterval);
      this.sleepFadeInterval = null;
    }
    if (this.masterGain && this.ctx) {
      try {
        const now = this.ctx.currentTime;
        this.masterGain.gain.cancelScheduledValues(now);
        this.masterGain.gain.setValueAtTime(this.isDucked ? 0.25 : 1.0, now);
      } catch (_) {}
    }
    if (this._sleepPreFadeVolume !== null) {
      this.audio.volume = this._sleepPreFadeVolume;
      this._sleepPreFadeVolume = null;
    }
  }

  _beginSleepFadeOut(fadeSec = 15) {
    if (this.audio.paused) return;
    const dur = Math.max(2, Number(fadeSec) || 15);
    if (this.masterGain && this.ctx) {
      try {
        const now = this.ctx.currentTime;
        const curGain = Math.max(0.05, this.masterGain.gain.value || 1.0);
        this.masterGain.gain.cancelScheduledValues(now);
        this.masterGain.gain.setValueAtTime(curGain, now);
        this.masterGain.gain.linearRampToValueAtTime(0.001, now + dur);
        return;
      } catch (_) {}
    }
    this._sleepPreFadeVolume = this.audio.volume;
    const startVol = this.audio.volume;
    const steps = Math.max(10, Math.round((dur * 1000) / 250));
    let step = 0;
    this.sleepFadeInterval = setInterval(() => {
      step += 1;
      const frac = Math.max(0, 1 - step / steps);
      this.audio.volume = Math.max(0, startVol * frac);
      if (step >= steps) {
        clearInterval(this.sleepFadeInterval);
        this.sleepFadeInterval = null;
      }
    }, 250);
  }

  setSleepTimer(minutes, onTrigger) {
    if (this.sleepTimeout) {
      clearTimeout(this.sleepTimeout);
      this.sleepTimeout = null;
    }
    this._cancelSleepFadeAndRestore();
    this.sleepEndOfTrack = false;

    if (minutes === "off") {
      this.sleepMode = "off";
      this.sleepLabel = "Apagado";
      this._syncNativeSleepTimer(0);
      return;
    }
    if (minutes === "eot") {
      this.sleepMode = "eot";
      this.sleepEndOfTrack = true;
      this.sleepLabel = "Al terminar la canción";
      this._syncNativeSleepTimer(0);
      return;
    }
    const mins = Number(minutes);
    const ms = mins * 60 * 1000;
    this.sleepMode = String(mins);
    this.sleepLabel = `${mins} min`;
    this._syncNativeSleepTimer(ms);
    const fadeLeadMs = Math.min(15000, Math.floor(ms / 3));
    if (fadeLeadMs >= 2000) {
      this.sleepFadeTimeout = setTimeout(() => {
        this._beginSleepFadeOut(fadeLeadMs / 1000);
      }, Math.max(0, ms - fadeLeadMs));
    }
    this.sleepTimeout = setTimeout(() => {
      this.audio.pause();
      this._cancelSleepFadeAndRestore();
      this.sleepMode = "off";
      this.sleepLabel = "Apagado";
      this._syncNativeSleepTimer(0);
      if (onTrigger) onTrigger();
    }, ms);
  }

  registerVisualizer(canvas) {
    if (canvas) {
      this.visualizerCanvases.add(canvas);
      if (!this.ctx && !this.audio.paused) {
        this.ensureGraph();
      }
      this._drawVisualizerFrame(true);
      this._syncVisualizerState();
    }
  }

  unregisterVisualizer(canvas) {
    this.visualizerCanvases.delete(canvas);
    this._syncVisualizerState();
  }

  _syncVisualizerState() {
    const hidden = typeof document !== "undefined" && document.hidden;
    if (!hidden && !this.audio.paused && !this.ctx && this.visualizerCanvases.size > 0) {
      this.ensureGraph();
    }
    const shouldRun = Boolean(this.analyser && !this.audio.paused && !hidden && this.visualizerCanvases.size > 0);
    if (shouldRun) {
      this._startVisualizerLoop();
    } else {
      if (this.visualizerRaf) {
        cancelAnimationFrame(this.visualizerRaf);
        this.visualizerRaf = null;
      }
      if (!hidden && this.visualizerCanvases.size > 0) {
        this._drawVisualizerFrame(true);
      }
    }
  }

  _drawVisualizerFrame(isIdle = false) {
    if (this.visualizerCanvases.size === 0) return;
    let data = null;
    if (!isIdle && this.analyser) {
      data = new Uint8Array(this.analyser.frequencyBinCount);
      this.analyser.getByteFrequencyData(data);
    }

    for (const canvas of this.visualizerCanvases) {
      if (!document.body.contains(canvas)) {
        this.visualizerCanvases.delete(canvas);
        continue;
      }
      const ctx = canvas.getContext("2d");
      if (!ctx) continue;
      const w = (canvas.width = canvas.clientWidth * (window.devicePixelRatio || 1));
      const h = (canvas.height = canvas.clientHeight * (window.devicePixelRatio || 1));
      if (!w || !h) continue;

      ctx.clearRect(0, 0, w, h);
      const bars = 32;
      const gap = w * 0.008;
      const barW = (w - gap * (bars - 1)) / bars;

      const grad = ctx.createLinearGradient(0, h, 0, 0);
      grad.addColorStop(0, `rgba(${this.themeRgb}, 0.35)`);
      grad.addColorStop(0.6, `rgba(${this.themeRgb}, 0.88)`);
      grad.addColorStop(1, `rgba(${this.themeBrightRgb}, 1)`);
      ctx.fillStyle = grad;

      for (let i = 0; i < bars; i++) {
        const val = isIdle || this.audio.paused ? 8 : (data ? data[i] : 6) || 6;
        const barH = Math.max(4, (val / 255) * h * 0.92);
        const x = i * (barW + gap);
        const y = h - barH;
        ctx.beginPath();
        ctx.roundRect(x, y, barW, barH, [4, 4, 0, 0]);
        ctx.fill();
      }
    }
  }

  _startVisualizerLoop() {
    if (this.visualizerRaf) return;
    const render = () => {
      if (this.audio.paused || (typeof document !== "undefined" && document.hidden) || !this.analyser || this.visualizerCanvases.size === 0) {
        this.visualizerRaf = null;
        return;
      }
      this._drawVisualizerFrame(false);
      this.visualizerRaf = requestAnimationFrame(render);
    };
    this.visualizerRaf = requestAnimationFrame(render);
  }

  _resolveCoverUrl(track) {
    if (!track) return "";
    if (track.is_downloaded && track.id) {
      return `${window.location.origin}/api/tracks/${encodeURIComponent(track.id)}/cover`;
    }
    return String(track.cover_url || "");
  }

  updateMediaSession(track, handlers) {
    if ("mediaSession" in navigator && track) {
      const artUrl = this._resolveCoverUrl(track);
      try {
        navigator.mediaSession.metadata = new MediaMetadata({
          title: track.title || "DSoundPro",
          artist: track.artist || "DSoundPro",
          album: track.album || "DSoundPro Hi-Fi",
          artwork: artUrl
            ? [
                { src: artUrl, sizes: "512x512", type: "image/jpeg" },
                { src: artUrl, sizes: "256x256", type: "image/jpeg" },
              ]
            : [{ src: "/static/icons/icon-512.png", sizes: "512x512", type: "image/png" }],
        });
        navigator.mediaSession.setActionHandler("play", handlers.play);
        navigator.mediaSession.setActionHandler("pause", handlers.pause);
        navigator.mediaSession.setActionHandler("previoustrack", handlers.prev);
        navigator.mediaSession.setActionHandler("nexttrack", handlers.next);
        navigator.mediaSession.setActionHandler("seekbackward", (d) => {
          const skip = d.seekOffset || 10;
          this.audio.currentTime = Math.max(0, (this.audio.currentTime || 0) - skip);
        });
        navigator.mediaSession.setActionHandler("seekforward", (d) => {
          const skip = d.seekOffset || 10;
          const dur = Number.isFinite(this.audio.duration) ? this.audio.duration : 0;
          if (dur > 0) this.audio.currentTime = Math.min(dur, (this.audio.currentTime || 0) + skip);
        });
        navigator.mediaSession.setActionHandler("seekto", (d) => {
          if (d.seekTime != null && Number.isFinite(this.audio.duration)) {
            this.audio.currentTime = d.seekTime;
          }
        });
      } catch (_) {}
    }
    this.syncPlaybackNotification(track, !this.audio.paused);
  }

  syncPlaybackNotification(track, isPlaying) {
    if (!track) return;
    const durSec = Number.isFinite(this.audio.duration) && this.audio.duration > 0
      ? this.audio.duration
      : Number(track.duration) || 0;
    const posSec = Math.max(0, Math.min(durSec || 1e9, this.audio.currentTime || 0));

    if ("mediaSession" in navigator) {
      try {
        navigator.mediaSession.playbackState = isPlaying ? "playing" : "paused";
        if (typeof navigator.mediaSession.setPositionState === "function" && durSec > 0) {
          navigator.mediaSession.setPositionState({
            duration: durSec,
            playbackRate: this.playbackRate || 1.0,
            position: Math.min(posSec, durSec),
          });
        }
      } catch (_) {}
    }

    if (window.DSoundAndroid) {
      const isLiked = Boolean(
        this._isTrackLikedResolver ? this._isTrackLikedResolver(track) : track.liked
      );
      const sleepLbl = String(this.sleepLabel || "Apagado");
      const artUrl = this._resolveCoverUrl(track);
      try {
        if (typeof window.DSoundAndroid.updatePlaybackStateEx === "function") {
          window.DSoundAndroid.updatePlaybackStateEx(
            String(track.title || "DSoundPro"),
            String(track.artist || "DSoundPro"),
            String(track.album || "DSoundPro"),
            artUrl,
            Boolean(isPlaying),
            Math.round(posSec * 1000),
            Math.round(durSec * 1000),
            Number(this.playbackRate || 1.0),
            isLiked,
            sleepLbl
          );
        } else if (typeof window.DSoundAndroid.updatePlaybackState === "function") {
          window.DSoundAndroid.updatePlaybackState(
            String(track.title || "DSoundPro"),
            String(track.artist || "DSoundPro"),
            String(track.album || "DSoundPro"),
            artUrl,
            Boolean(isPlaying),
            Math.round(posSec * 1000),
            Math.round(durSec * 1000),
            Number(this.playbackRate || 1.0)
          );
        }
      } catch (_) {}
    }
  }
}
