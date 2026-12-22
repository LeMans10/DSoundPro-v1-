/* DSoundPro Audio Engine: HTML5 Audio + Web Audio 10-Band VLC EQ + Compressor + Spatializer + Stereo Widener + Pitch Shifter + Visualizer + Media Session + Sleep Timer */

const EQ_BANDS = [60, 170, 310, 600, 1000, 3000, 6000, 12000, 14000, 16000];
const EQ_LABELS = ["60 Hz", "170 Hz", "310 Hz", "600 Hz", "1 kHz", "3 kHz", "6 kHz", "12 kHz", "14 kHz", "16 kHz"];

const EQ_PRESETS = {
  Flat: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  "Bass Boost": [6, 5, 3, 1, 0, 0, 0, 1, 1, 1],
  Pop: [-1, 2, 4, 4, 2, 0, -1, -1, -1, -1],
  Rock: [5, 3, -2, -3, -1, 2, 4, 5, 5, 5],
  Electrónica: [5, 4, 1, 0, -1, 1, 2, 4, 5, 5],
  Vocal: [-2, -1, 1, 4, 5, 4, 2, 0, -1, -2],
  Acústico: [2, 2, 1, 1, 2, 2, 3, 2, 1, 1],
  Club: [0, 0, 4, 3, 3, 3, 2, 0, 0, 0],
  Clásica: [0, 0, 0, 0, 0, 0, -3, -3, -3, -4],
  Dance: [6, 4, 1, 0, 0, -2, -3, -3, 0, 0],
  Headphones: [3, 6, 3, -1, -1, 1, 3, 5, 6, 7],
  "Full Bass & Treble": [5, 4, 0, -4, -3, 1, 5, 6, 6, 6],
};

function defaultAudioEffects() {
  return {
    eq: {
      enabled: true,
      twoPass: false,
      preamp: 0.0,
    },
    compressor: {
      enabled: false,
      rmsPeak: 0.2,
      attack: 25.0,
      release: 100.0,
      threshold: -11.0,
      ratio: 4.0,
      knee: 5.0,
      makeupGain: 7.0,
    },
    spatializer: {
      enabled: false,
      size: 8.0,
      width: 10.0,
      wet: 4.0,
      dry: 5.0,
      damp: 5.0,
    },
    widener: {
      enabled: false,
      delay: 20.0,
      feedback: 0.3,
      crossfeed: 0.3,
      dryMix: 0.8,
    },
    pitch: {
      enabled: false,
      semitones: 0.0,
    },
  };
}

function normalizeEqGains(gains) {
  if (!Array.isArray(gains) || gains.length === 0) {
    return new Array(EQ_BANDS.length).fill(0);
  }
  if (gains.length === EQ_BANDS.length) {
    return gains.map((g) => Math.max(-20, Math.min(20, Number(g) || 0)));
  }
  // Smoothly migrate legacy 5-band curves to 10-band VLC layout
  if (gains.length === 5) {
    const src = gains.map((g) => Math.max(-20, Math.min(20, Number(g) || 0)));
    const out = [
      src[0],
      Math.round(((src[0] * 0.35 + src[1] * 0.65) * 10)) / 10,
      src[1],
      Math.round(((src[1] * 0.45 + src[2] * 0.55) * 10)) / 10,
      src[2],
      Math.round(((src[2] * 0.2 + src[3] * 0.8) * 10)) / 10,
      Math.round(((src[3] * 0.7 + src[4] * 0.3) * 10)) / 10,
      Math.round(((src[3] * 0.2 + src[4] * 0.8) * 10)) / 10,
      src[4],
      src[4],
    ];
    return out;
  }
  const out = new Array(EQ_BANDS.length).fill(0);
  for (let i = 0; i < EQ_BANDS.length; i++) {
    const pos = (i / (EQ_BANDS.length - 1)) * (gains.length - 1);
    const lo = Math.floor(pos);
    const hi = Math.min(gains.length - 1, Math.ceil(pos));
    const frac = pos - lo;
    const v = (Number(gains[lo]) || 0) * (1 - frac) + (Number(gains[hi]) || 0) * frac;
    out[i] = Math.max(-20, Math.min(20, Math.round(v * 10) / 10));
  }
  return out;
}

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
    this.eqPreampGain = null;
    this.filters = [];
    this.filtersPass2 = [];
    this.userCompInput = null;
    this.userCompDryGain = null;
    this.userCompWetGain = null;
    this.userCompressor = null;
    this.userCompMakeupGain = null;
    this.userCompOut = null;
    this.spatialInput = null;
    this.spatialDryGain = null;
    this.spatialDampFilter = null;
    this.spatialConvolver = null;
    this.spatialWetGain = null;
    this.spatialOut = null;
    this._spatialIrTimer = null;
    this._spatialIrKey = "";
    this.widenInput = null;
    this.widenBypassGain = null;
    this.widenEnableGain = null;
    this.widenDelayL = null;
    this.widenDelayR = null;
    this.widenFbL = null;
    this.widenFbR = null;
    this.widenCrossLR = null;
    this.widenCrossRL = null;
    this.widenDryL = null;
    this.widenDryR = null;
    this.widenOut = null;
    this.pitchInput = null;
    this.pitchOut = null;
    this.pitchWorkletNode = null;
    this._pitchWorkletLoading = false;
    this.pitchWorkletReady = false;
    this.compressor = null;
    this.normGain = null;
    this.safetyLimiter = null;
    this.analyser = null;
    this.masterGain = null;
    this.crossfade = false;
    this.crossfadeDuration = 4.0;
    this.normalizeVolume = false;
    this.isDucked = false;
    this._preDuckVolume = 0.85;
    this.eqGains = new Array(EQ_BANDS.length).fill(0);
    this.eqPreset = "Flat";
    this.customPresets = {};
    this.effects = defaultAudioEffects();
    this.playbackRate = 1.0;
    this.preservesPitch = true;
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

  needsDspChain() {
    const eqFx = this.effects.eq || {};
    const hasCustomEq =
      eqFx.enabled !== false &&
      (this.eqGains.some((g) => Math.abs(Number(g) || 0) > 0.01) ||
        Math.abs(Number(eqFx.preamp) || 0) > 0.01);
    const hasFx = Boolean(
      this.effects.compressor?.enabled ||
      this.effects.spatializer?.enabled ||
      this.effects.widener?.enabled ||
      (this.effects.pitch?.enabled && Math.abs(Number(this.effects.pitch.semitones) || 0) > 0.01)
    );
    return Boolean(hasCustomEq || hasFx || this.normalizeVolume);
  }

  needsWebAudioGraph() {
    const hasCustomWebOut =
      !this.hasAndroidAudioBridge() &&
      this.outputDeviceId &&
      this.outputDeviceId !== "default";
    return Boolean(
      this.needsDspChain() ||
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
      if (!this._dspConnected && this.needsDspChain()) {
        this._ensureDspChain();
      }
      if (this._dspConnected && this.effects.pitch?.enabled && !this.pitchWorkletReady && !this._pitchWorkletLoading) {
        this._initPitchWorklet();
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

      this.masterGain = this.ctx.createGain();
      this.masterGain.gain.value = this.isDucked ? 0.25 : 1.0;

      // Minimal core graph: primaryGain/fadeDeckGain -> analyser -> masterGain -> destination
      this.source.connect(this.primaryGain);
      this.fadeSource.connect(this.fadeDeckGain);
      this.primaryGain.connect(this.analyser);
      this.fadeDeckGain.connect(this.analyser);
      this.analyser.connect(this.masterGain);
      this.masterGain.connect(this.ctx.destination);
      this._dspConnected = false;

      if (this.needsDspChain()) {
        this._ensureDspChain();
      }
      this._syncVisualizerState();
    } catch (err) {
      console.warn("Web Audio DSP no disponible:", err);
    }
  }

  _ensureDspChain() {
    if (!this.ctx || this._dspConnected) return;
    try {
      // 1. Preamp + 10-Band VLC Equalizer (Pass 1 + optional Pass 2)
      this.eqPreampGain = this.ctx.createGain();
      this.eqPreampGain.gain.value = 1.0;

      const makeEqBank = () =>
        EQ_BANDS.map((freq, idx) => {
          const f = this.ctx.createBiquadFilter();
          f.type = idx === 0 ? "lowshelf" : idx === EQ_BANDS.length - 1 ? "highshelf" : "peaking";
          f.frequency.value = freq;
          f.Q.value = idx === 0 || idx === EQ_BANDS.length - 1 ? 0.75 : 1.4;
          f.gain.value = 0;
          return f;
        });

      this.filters = makeEqBank();
      this.filtersPass2 = makeEqBank();

      let node = this.eqPreampGain;
      for (const f of this.filters) {
        node.connect(f);
        node = f;
      }
      for (const f of this.filtersPass2) {
        node.connect(f);
        node = f;
      }

      // 2. User Dynamic Range Compressor (VLC 7-slider model with clean dry/wet bypass)
      this.userCompInput = this.ctx.createGain();
      this.userCompDryGain = this.ctx.createGain();
      this.userCompWetGain = this.ctx.createGain();
      this.userCompressor = this.ctx.createDynamicsCompressor();
      this.userCompMakeupGain = this.ctx.createGain();
      this.userCompOut = this.ctx.createGain();

      node.connect(this.userCompInput);
      this.userCompInput.connect(this.userCompDryGain);
      this.userCompDryGain.connect(this.userCompOut);
      this.userCompInput.connect(this.userCompressor);
      this.userCompressor.connect(this.userCompMakeupGain);
      this.userCompMakeupGain.connect(this.userCompWetGain);
      this.userCompWetGain.connect(this.userCompOut);
      node = this.userCompOut;

      // 3. Spatializer (VLC 5-slider room reverb: size, width, wet, dry, damp)
      this.spatialInput = this.ctx.createGain();
      this.spatialDryGain = this.ctx.createGain();
      this.spatialDampFilter = this.ctx.createBiquadFilter();
      this.spatialDampFilter.type = "lowpass";
      this.spatialDampFilter.frequency.value = 9000;
      this.spatialConvolver = this.ctx.createConvolver();
      this.spatialConvolver.normalize = true;
      this.spatialWetGain = this.ctx.createGain();
      this.spatialOut = this.ctx.createGain();

      node.connect(this.spatialInput);
      this.spatialInput.connect(this.spatialDryGain);
      this.spatialDryGain.connect(this.spatialOut);
      this.spatialInput.connect(this.spatialDampFilter);
      this.spatialDampFilter.connect(this.spatialConvolver);
      this.spatialConvolver.connect(this.spatialWetGain);
      this.spatialWetGain.connect(this.spatialOut);
      node = this.spatialOut;

      // 4. Stereo Widener (exact VLC stereo_widen graph: Haas delay + feedback + L/R crossfeed + dry mix)
      this.widenInput = this.ctx.createGain();
      this.widenBypassGain = this.ctx.createGain();
      this.widenEnableGain = this.ctx.createGain();
      this.widenOut = this.ctx.createGain();

      const splitter = this.ctx.createChannelSplitter(2);
      const merger = this.ctx.createChannelMerger(2);
      this.widenDelayL = this.ctx.createDelay(0.15);
      this.widenDelayR = this.ctx.createDelay(0.15);
      this.widenFbL = this.ctx.createGain();
      this.widenFbR = this.ctx.createGain();
      this.widenCrossLR = this.ctx.createGain();
      this.widenCrossRL = this.ctx.createGain();
      this.widenDryL = this.ctx.createGain();
      this.widenDryR = this.ctx.createGain();

      node.connect(this.widenInput);
      this.widenInput.connect(this.widenBypassGain);
      this.widenBypassGain.connect(this.widenOut);

      this.widenInput.connect(this.widenEnableGain);
      this.widenEnableGain.connect(splitter);
      // Direct dry paths
      splitter.connect(this.widenDryL, 0);
      splitter.connect(this.widenDryR, 1);
      this.widenDryL.connect(merger, 0, 0);
      this.widenDryR.connect(merger, 0, 1);
      // Delayed feedback + crossfeed paths
      splitter.connect(this.widenDelayL, 0);
      splitter.connect(this.widenDelayR, 1);
      this.widenDelayL.connect(this.widenFbL);
      this.widenFbL.connect(this.widenDelayL);
      this.widenDelayR.connect(this.widenFbR);
      this.widenFbR.connect(this.widenDelayR);
      this.widenDelayL.connect(this.widenCrossLR);
      this.widenCrossLR.connect(merger, 0, 1);
      this.widenDelayR.connect(this.widenCrossRL);
      this.widenCrossRL.connect(merger, 0, 0);
      merger.connect(this.widenOut);
      node = this.widenOut;

      // 5. Pitch Shifter slot (AudioWorklet hot-swaps into pitchInput -> pitchOut)
      this.pitchInput = this.ctx.createGain();
      this.pitchOut = this.ctx.createGain();
      node.connect(this.pitchInput);
      this.pitchInput.connect(this.pitchOut);
      node = this.pitchOut;

      // 6. Auto-Volume Normalizer + Transparent Safety Brickwall Limiter + Analyser + Master
      this.compressor = this.ctx.createDynamicsCompressor();
      this.normGain = this.ctx.createGain();
      this.safetyLimiter = this.ctx.createDynamicsCompressor();
      this.safetyLimiter.threshold.value = -1.0;
      this.safetyLimiter.knee.value = 2.0;
      this.safetyLimiter.ratio.value = 20.0;
      this.safetyLimiter.attack.value = 0.002;
      this.safetyLimiter.release.value = 0.08;

      node.connect(this.compressor);
      this.compressor.connect(this.normGain);
      this.normGain.connect(this.safetyLimiter);
      this.safetyLimiter.connect(this.analyser);

      // Re-route primaryGain/fadeDeckGain from direct analyser bypass into the DSP chain
      try {
        this.primaryGain.disconnect(this.analyser);
      } catch (_) {}
      try {
        this.fadeDeckGain.disconnect(this.analyser);
      } catch (_) {}
      this.primaryGain.connect(this.eqPreampGain);
      this.fadeDeckGain.connect(this.eqPreampGain);
      this._dspConnected = true;

      this._applyAllEffectParams(true);
      this._applyNormalizationParams();
      if (this.effects.pitch?.enabled) {
        this._initPitchWorklet();
      }
    } catch (err) {
      console.warn("Web Audio DSP chain no disponible:", err);
    }
  }

  async _initPitchWorklet() {
    if (!this.ctx || !this.ctx.audioWorklet || !this.pitchInput || !this.pitchOut || this._pitchWorkletLoading || this.pitchWorkletReady) return;
    this._pitchWorkletLoading = true;
    try {
      await this.ctx.audioWorklet.addModule("/static/js/pitch_shifter_worklet.js");
      if (!this.ctx || !this.pitchInput || !this.pitchOut) return;
      const node = new AudioWorkletNode(this.ctx, "dsound-pitch-shifter", {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        outputChannelCount: [2],
      });
      this.pitchInput.disconnect();
      this.pitchInput.connect(node);
      node.connect(this.pitchOut);
      this.pitchWorkletNode = node;
      this.pitchWorkletReady = true;
      this._applyPitchParams();
    } catch (err) {
      console.warn("Pitch Shifter AudioWorklet no disponible:", err);
      this.pitchWorkletReady = false;
    } finally {
      this._pitchWorkletLoading = false;
    }
  }

  _dbToGain(db) {
    return Math.pow(10, (Number(db) || 0) / 20);
  }

  _applyAllEffectParams(immediate = false) {
    this._applyEqParams(immediate);
    this._applyUserCompressorParams();
    this._applySpatializerParams(immediate);
    this._applyWidenerParams();
    this._applyPitchParams();
  }

  _applyEqParams(immediate = false) {
    if (!this.ctx || !this.filters.length) return;
    const now = this.ctx.currentTime;
    const eq = this.effects.eq || { enabled: true, twoPass: false, preamp: 0 };
    const enabled = eq.enabled !== false;
    const twoPass = Boolean(eq.twoPass);
    const preampGain = enabled ? this._dbToGain(Math.max(-20, Math.min(20, Number(eq.preamp) || 0))) : 1.0;

    try {
      if (this.eqPreampGain) {
        if (immediate) this.eqPreampGain.gain.setValueAtTime(preampGain, now);
        else this.eqPreampGain.gain.setTargetAtTime(preampGain, now, 0.02);
      }
      for (let i = 0; i < this.filters.length; i++) {
        const g = enabled ? Math.max(-20, Math.min(20, Number(this.eqGains[i]) || 0)) : 0;
        const g2 = enabled && twoPass ? g : 0;
        if (immediate) {
          this.filters[i].gain.setValueAtTime(g, now);
          if (this.filtersPass2[i]) this.filtersPass2[i].gain.setValueAtTime(g2, now);
        } else {
          this.filters[i].gain.setTargetAtTime(g, now, 0.02);
          if (this.filtersPass2[i]) this.filtersPass2[i].gain.setTargetAtTime(g2, now, 0.02);
        }
      }
    } catch (_) {}
  }

  _applyUserCompressorParams() {
    if (!this.ctx || !this.userCompressor) return;
    const now = this.ctx.currentTime;
    const c = this.effects.compressor || defaultAudioEffects().compressor;
    const enabled = Boolean(c.enabled);
    const rmsPeak = Math.max(0, Math.min(1, Number(c.rmsPeak) || 0));
    const attackMs = Math.max(1.5, Math.min(400, Number(c.attack) || 25));
    const releaseMs = Math.max(2.0, Math.min(800, Number(c.release) || 100));
    const threshold = Math.max(-30, Math.min(0, Number(c.threshold) ?? -11));
    const ratio = Math.max(1, Math.min(20, Number(c.ratio) || 4));
    const knee = Math.max(1, Math.min(10, Number(c.knee) || 5));
    const makeupDb = Math.max(0, Math.min(24, Number(c.makeupGain) || 0));

    // RMS/Peak blend smoothly scales integration attack/release & knee softness
    const effAttack = Math.min(1.0, (attackMs / 1000) * (1.0 + rmsPeak * 2.0));
    const effRelease = Math.min(1.0, (releaseMs / 1000) * (1.0 + rmsPeak * 0.8));
    const effKnee = Math.min(40, knee * (1.0 + rmsPeak * 1.3));

    try {
      this.userCompDryGain.gain.setTargetAtTime(enabled ? 0.0 : 1.0, now, 0.025);
      this.userCompWetGain.gain.setTargetAtTime(enabled ? 1.0 : 0.0, now, 0.025);
      this.userCompressor.threshold.setTargetAtTime(threshold, now, 0.025);
      this.userCompressor.knee.setTargetAtTime(effKnee, now, 0.025);
      this.userCompressor.ratio.setTargetAtTime(ratio, now, 0.025);
      this.userCompressor.attack.setTargetAtTime(effAttack, now, 0.025);
      this.userCompressor.release.setTargetAtTime(effRelease, now, 0.025);
      this.userCompMakeupGain.gain.setTargetAtTime(this._dbToGain(makeupDb), now, 0.025);
    } catch (_) {}
  }

  _buildSpatialImpulse(size, width, damp) {
    if (!this.ctx) return null;
    const sr = this.ctx.sampleRate || 44100;
    const sizeNorm = Math.max(0, Math.min(10, Number(size) || 0)) / 10;
    const widthNorm = Math.max(0, Math.min(10, Number(width) || 0)) / 10;
    const dampNorm = Math.max(0, Math.min(10, Number(damp) || 0)) / 10;
    const duration = 0.25 + sizeNorm * 3.1;
    const length = Math.max(1024, Math.floor(sr * duration));
    const buf = this.ctx.createBuffer(2, length, sr);
    const chL = buf.getChannelData(0);
    const chR = buf.getChannelData(1);

    // Deterministic fast PRNG for consistent acoustic response
    let seed = 0x51a7c3d1;
    const rand = () => {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      return (seed / 0xffffffff) * 2 - 1;
    };

    const decayPow = 2.1 + dampNorm * 2.2;
    const lpAlpha = Math.max(0.05, 1.0 - dampNorm * 0.82);
    let prevL = 0;
    let prevR = 0;

    for (let i = 0; i < length; i++) {
      const t = i / length;
      const env = Math.pow(1.0 - t, decayPow);
      const nMono = rand();
      const nL = rand();
      const nR = rand();
      const rawL = (nMono * (1 - widthNorm) + nL * widthNorm) * env;
      const rawR = (nMono * (1 - widthNorm) + nR * widthNorm) * env;
      // Progressive one-pole lowpass for room air absorption
      prevL += lpAlpha * (rawL - prevL);
      prevR += lpAlpha * (rawR - prevR);
      chL[i] = prevL;
      chR[i] = prevR;
    }

    // Subtle early reflections for natural room depth
    const reflections = [0.011, 0.019, 0.029, 0.043];
    reflections.forEach((sec, idx) => {
      const pos = Math.floor(sec * sr * (0.6 + sizeNorm * 0.6));
      if (pos < length) {
        const amp = (0.35 - idx * 0.06) * (1 - dampNorm * 0.25);
        chL[pos] += idx % 2 === 0 ? amp : amp * (1 - widthNorm * 0.5);
        chR[pos] += idx % 2 === 1 ? amp : amp * (1 - widthNorm * 0.5);
      }
    });
    return buf;
  }

  _applySpatializerParams(immediate = false) {
    if (!this.ctx || !this.spatialConvolver) return;
    const now = this.ctx.currentTime;
    const sp = this.effects.spatializer || defaultAudioEffects().spatializer;
    const enabled = Boolean(sp.enabled);
    const size = Math.max(0, Math.min(10, Number(sp.size) ?? 8));
    const width = Math.max(0, Math.min(10, Number(sp.width) ?? 10));
    const wet = Math.max(0, Math.min(10, Number(sp.wet) ?? 4));
    const dry = Math.max(0, Math.min(10, Number(sp.dry) ?? 5));
    const damp = Math.max(0, Math.min(10, Number(sp.damp) ?? 5));

    // Dry = 5.0 maps to unity gain (1.0) when enabled; bypass = 1.0 dry, 0.0 wet
    const dryVal = enabled ? Math.max(0, Math.min(1.8, dry / 5.0)) : 1.0;
    const wetVal = enabled ? Math.max(0, Math.min(1.4, (wet / 10.0) * 1.15)) : 0.0;
    const dampFreq = 18000 * Math.pow(0.09, damp / 10.0); // 18kHz down to ~1.6kHz

    try {
      this.spatialDryGain.gain.setTargetAtTime(dryVal, now, 0.03);
      this.spatialWetGain.gain.setTargetAtTime(wetVal, now, 0.03);
      this.spatialDampFilter.frequency.setTargetAtTime(dampFreq, now, 0.03);
    } catch (_) {}

    const irKey = `${size.toFixed(1)}|${width.toFixed(1)}|${damp.toFixed(1)}`;
    if (enabled && irKey !== this._spatialIrKey) {
      const rebuild = () => {
        if (!this.ctx || !this.spatialConvolver) return;
        this._spatialIrKey = irKey;
        try {
          this.spatialConvolver.buffer = this._buildSpatialImpulse(size, width, damp);
        } catch (_) {}
      };
      clearTimeout(this._spatialIrTimer);
      if (immediate || !this.spatialConvolver.buffer) {
        rebuild();
      } else {
        this._spatialIrTimer = setTimeout(rebuild, 85);
      }
    }
  }

  _applyWidenerParams() {
    if (!this.ctx || !this.widenDelayL) return;
    const now = this.ctx.currentTime;
    const w = this.effects.widener || defaultAudioEffects().widener;
    const enabled = Boolean(w.enabled);
    const delaySec = Math.max(0.001, Math.min(0.1, (Number(w.delay) || 20) / 1000));
    const fb = Math.max(0, Math.min(0.82, Number(w.feedback) || 0));
    const cross = Math.max(0, Math.min(0.8, Number(w.crossfeed) || 0));
    const dry = Math.max(0, Math.min(1.0, Number(w.dryMix) ?? 0.8));

    try {
      this.widenBypassGain.gain.setTargetAtTime(enabled ? 0.0 : 1.0, now, 0.025);
      this.widenEnableGain.gain.setTargetAtTime(enabled ? 1.0 : 0.0, now, 0.025);
      this.widenDelayL.delayTime.setTargetAtTime(delaySec, now, 0.02);
      this.widenDelayR.delayTime.setTargetAtTime(delaySec, now, 0.02);
      this.widenFbL.gain.setTargetAtTime(enabled ? fb : 0.0, now, 0.025);
      this.widenFbR.gain.setTargetAtTime(enabled ? fb : 0.0, now, 0.025);
      this.widenCrossLR.gain.setTargetAtTime(enabled ? cross : 0.0, now, 0.025);
      this.widenCrossRL.gain.setTargetAtTime(enabled ? cross : 0.0, now, 0.025);
      this.widenDryL.gain.setTargetAtTime(dry, now, 0.025);
      this.widenDryR.gain.setTargetAtTime(dry, now, 0.025);
    } catch (_) {}
  }

  _applyPitchParams() {
    const p = this.effects.pitch || defaultAudioEffects().pitch;
    const enabled = Boolean(p.enabled);
    const semitones = Math.max(-12, Math.min(12, Number(p.semitones) || 0));
    const ratio = Math.pow(2, semitones / 12);

    if (this.pitchWorkletNode && this.ctx) {
      const now = this.ctx.currentTime;
      try {
        this.pitchWorkletNode.parameters.get("enabled")?.setValueAtTime(enabled ? 1.0 : 0.0, now);
        this.pitchWorkletNode.parameters.get("pitchRatio")?.setValueAtTime(ratio, now);
      } catch (_) {}
    } else if (enabled && this.ctx && !this._pitchWorkletLoading) {
      this._initPitchWorklet();
    }
  }

  setEffectsConfig(cfg) {
    const base = defaultAudioEffects();
    const src = cfg && typeof cfg === "object" ? cfg : {};
    this.effects = {
      eq: { ...base.eq, ...(src.eq || {}) },
      compressor: { ...base.compressor, ...(src.compressor || {}) },
      spatializer: { ...base.spatializer, ...(src.spatializer || {}) },
      widener: { ...base.widener, ...(src.widener || {}) },
      pitch: { ...base.pitch, ...(src.pitch || {}) },
    };
    if (this.needsDspChain() && (!this.audio.paused || this.ctx)) {
      this.ensureGraph();
    }
    if (this.ctx) {
      this._applyAllEffectParams(false);
    }
  }

  getEffectsConfig() {
    return {
      eq: { ...this.effects.eq },
      compressor: { ...this.effects.compressor },
      spatializer: { ...this.effects.spatializer },
      widener: { ...this.effects.widener },
      pitch: { ...this.effects.pitch },
    };
  }

  updateEffectSection(section, patch) {
    if (!this.effects[section]) return;
    this.effects[section] = { ...this.effects[section], ...(patch || {}) };
    if (this.needsWebAudioGraph()) {
      this.ensureGraph();
    }
    if (section === "eq") this._applyEqParams(false);
    else if (section === "compressor") this._applyUserCompressorParams();
    else if (section === "spatializer") this._applySpatializerParams(false);
    else if (section === "widener") this._applyWidenerParams();
    else if (section === "pitch") this._applyPitchParams();
  }

  resetEffectSection(section) {
    const defaults = defaultAudioEffects();
    if (section === "eq") {
      this.effects.eq = { ...defaults.eq, enabled: this.effects.eq.enabled };
      this.applyPreset("Flat");
      this._applyEqParams(false);
      return;
    }
    if (defaults[section]) {
      const wasEnabled = Boolean(this.effects[section]?.enabled);
      this.effects[section] = { ...defaults[section], enabled: wasEnabled };
      this._applyAllEffectParams(false);
    }
  }

  disableAllEffects() {
    this.effects.eq.enabled = false;
    this.effects.compressor.enabled = false;
    this.effects.spatializer.enabled = false;
    this.effects.widener.enabled = false;
    this.effects.pitch.enabled = false;
    this._applyAllEffectParams(false);
  }

  getActiveEffectsCount() {
    let count = 0;
    if (
      this.effects.eq?.enabled &&
      (this.eqGains.some((g) => Math.abs(Number(g) || 0) > 0.05) ||
        Math.abs(Number(this.effects.eq.preamp) || 0) > 0.05)
    ) {
      count += 1;
    }
    if (this.effects.compressor?.enabled) count += 1;
    if (this.effects.spatializer?.enabled) count += 1;
    if (this.effects.widener?.enabled) count += 1;
    if (this.effects.pitch?.enabled && Math.abs(Number(this.effects.pitch.semitones) || 0) > 0.01) count += 1;
    return count;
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
    if (this.normalizeVolume && (!this.audio.paused || this.ctx)) {
      this.ensureGraph();
    }
    this._applyNormalizationParams();
  }

  setCrossfade(enabled) {
    this.crossfade = Boolean(enabled);
    if (this.crossfade && (!this.audio.paused || this.ctx)) {
      this.ensureGraph();
    }
    if (!this.crossfade) {
      this.stopFadeDeck();
      this.resetGain();
    }
  }

  setCrossfadeDuration(seconds) {
    const val = Number(seconds);
    if (!Number.isFinite(val)) return;
    this.crossfadeDuration = Math.max(1.0, Math.min(12.0, Math.round(val * 2) / 2));
  }

  _buildEqualPowerCurve(mode = "out", startGain = 1.0, endGain = 0.0, steps = 64) {
    const curve = new Float32Array(steps);
    for (let i = 0; i < steps; i++) {
      const t = i / (steps - 1);
      if (mode === "in") {
        const s = Math.sin(t * Math.PI * 0.5);
        curve[i] = startGain + (endGain - startGain) * s;
      } else {
        const c = Math.cos(t * Math.PI * 0.5);
        curve[i] = endGain + (startGain - endGain) * c;
      }
    }
    return curve;
  }

  _applyGainCurve(gainParam, mode, startGain, endGain, durationSec) {
    const now = this.ctx.currentTime;
    const dur = Math.max(0.15, durationSec);
    gainParam.cancelScheduledValues(now);
    gainParam.setValueAtTime(startGain, now);
    try {
      const curve = this._buildEqualPowerCurve(mode, startGain, endGain, 64);
      gainParam.setValueCurveAtTime(curve, now, dur);
    } catch (_) {
      gainParam.linearRampToValueAtTime(endGain, now + dur);
    }
  }

  stopFadeDeck() {
    if (this._fadeCleanupTimer) {
      clearTimeout(this._fadeCleanupTimer);
      this._fadeCleanupTimer = null;
    }
    if (this._fadeOverlapListener && this.fadeDeck) {
      try {
        this.fadeDeck.removeEventListener("loadedmetadata", this._fadeOverlapListener);
      } catch (_) {}
      this._fadeOverlapListener = null;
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
  handoffToFadeDeck(durationSec = this.crossfadeDuration) {
    const fadeDur = Math.max(0.5, Number(durationSec) || this.crossfadeDuration || 4.0);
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
      this._applyPreservesPitch();
      const curPos = this.audio.currentTime || 0;
      let started = false;
      const startOverlap = () => {
        if (started || this.fadeDeck.src !== srcToClone) return;
        started = true;
        if (this._fadeOverlapListener) {
          try {
            this.fadeDeck.removeEventListener("loadedmetadata", this._fadeOverlapListener);
          } catch (_) {}
          this._fadeOverlapListener = null;
        }
        if (this._fadeCleanupTimer) {
          clearTimeout(this._fadeCleanupTimer);
          this._fadeCleanupTimer = null;
        }
        try {
          if (curPos > 0 && Number.isFinite(this.fadeDeck.duration) && curPos < this.fadeDeck.duration - 0.2) {
            this.fadeDeck.currentTime = curPos;
          }
          this._applyGainCurve(this.fadeDeckGain.gain, "out", 1.0, 0.0, fadeDur);
          this.fadeDeck.play().catch(() => this.stopFadeDeck());
          this._fadeCleanupTimer = setTimeout(() => this.stopFadeDeck(), Math.round(fadeDur * 1000) + 250);
        } catch (_) {
          this.stopFadeDeck();
        }
      };
      if (this.fadeDeck.readyState >= 1) {
        startOverlap();
      } else {
        this._fadeOverlapListener = startOverlap;
        this.fadeDeck.addEventListener("loadedmetadata", startOverlap, { once: true });
        if (this._fadeCleanupTimer) {
          clearTimeout(this._fadeCleanupTimer);
          this._fadeCleanupTimer = null;
        }
        this._fadeCleanupTimer = setTimeout(() => {
          if (!started) this.stopFadeDeck();
        }, 1800);
      }
      return true;
    } catch (_) {
      return false;
    }
  }

  fadeIn(durationSec = this.crossfadeDuration) {
    if (!this.crossfade || !this.primaryGain || !this.ctx) return;
    try {
      const fadeDur = Math.max(0.25, Number(durationSec) || this.crossfadeDuration || 4.0);
      this._applyGainCurve(this.primaryGain.gain, "in", 0.0, 1.0, fadeDur);
    } catch (_) {}
  }

  fadeOut(durationSec = this.crossfadeDuration) {
    if (!this.crossfade || !this.primaryGain || !this.ctx) return;
    try {
      const fadeDur = Math.max(0.2, Number(durationSec) || this.crossfadeDuration || 4.0);
      const cur = Math.max(0.02, Math.min(1.0, this.primaryGain.gain.value || 1.0));
      this._applyGainCurve(this.primaryGain.gain, "out", cur, 0.001, fadeDur);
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
    const out = {};
    if (map && typeof map === "object") {
      for (const [k, v] of Object.entries(map)) {
        if (Array.isArray(v)) out[k] = normalizeEqGains(v);
      }
    }
    this.customPresets = out;
  }

  getPresetGains(name) {
    if (EQ_PRESETS[name]) return EQ_PRESETS[name];
    if (this.customPresets && Array.isArray(this.customPresets[name])) return this.customPresets[name];
    return null;
  }

  setBandGain(index, gainDb) {
    if (index < 0 || index >= EQ_BANDS.length) return;
    const val = Math.max(-20, Math.min(20, Number(gainDb) || 0));
    this.eqGains[index] = val;
    this.eqPreset = "Personalizado";
    if (this.needsDspChain() && (!this.audio.paused || this.ctx)) {
      this.ensureGraph();
    }
    this._applyEqParams(false);
  }

  setAllBandGains(gains) {
    this.eqGains = normalizeEqGains(gains);
    if (this.needsDspChain() && (!this.audio.paused || this.ctx)) {
      this.ensureGraph();
    }
    this._applyEqParams(false);
  }

  applyPreset(name) {
    const gains = this.getPresetGains(name) || EQ_PRESETS.Flat;
    this.eqPreset = this.getPresetGains(name) ? name : "Flat";
    this.eqGains = normalizeEqGains(gains);
    if (this.needsDspChain() && (!this.audio.paused || this.ctx)) {
      this.ensureGraph();
    }
    this._applyEqParams(false);
  }

  _applyPreservesPitch() {
    const val = Boolean(this.preservesPitch);
    for (const el of [this.audio, this.fadeDeck]) {
      if (!el) continue;
      try {
        if ("preservesPitch" in el) el.preservesPitch = val;
        if ("mozPreservesPitch" in el) el.mozPreservesPitch = val;
        if ("webkitPreservesPitch" in el) el.webkitPreservesPitch = val;
      } catch (_) {}
    }
  }

  setPreservesPitch(preserve) {
    this.preservesPitch = Boolean(preserve);
    this._applyPreservesPitch();
  }

  setPlaybackRate(rate) {
    const clamped = Math.max(0.25, Math.min(2.5, Number(rate) || 1.0));
    this.playbackRate = Math.round(clamped * 100) / 100;
    this.audio.playbackRate = this.playbackRate;
    this._applyPreservesPitch();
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

    if (
      typeof window !== "undefined" &&
      window.pywebview &&
      window.pywebview.api &&
      typeof window.pywebview.api.update_playback_state === "function"
    ) {
      try {
        window.pywebview.api.update_playback_state(
          String(track.title || "DSoundPro"),
          String(track.artist || "DSoundPro"),
          Boolean(isPlaying)
        );
      } catch (_) {}
    }
  }
}
