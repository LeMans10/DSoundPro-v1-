/* ==========================================================================
   DSoundPro — Full Spotify-Grade SPA Controller (Desktop + Mobile)
   ========================================================================== */

const FALLBACK_COVER = "/static/icons/icon-192.png";

function getTrackCover(track) {
  if (!track) return FALLBACK_COVER;
  const raw = track.cover_url || "";
  const isDl = Boolean(
    track.is_downloaded ||
      track.has_local_file ||
      (track.id && typeof state !== "undefined" && state.downloadedIds && state.downloadedIds.has(track.id))
  );
  if (isDl && track.id) {
    return `/api/tracks/${encodeURIComponent(track.id)}/cover`;
  }
  return raw || FALLBACK_COVER;
}

function trackCoverImgAttrs(track) {
  const src = getTrackCover(track);
  const remote = track && track.cover_url && track.cover_url !== src ? track.cover_url : "";
  return `src="${esc(src)}"${remote ? ` data-fallback-cover="${esc(remote)}"` : ""}`;
}

// Global capture fallback for any broken <img> (e.g. offline remote cover or MP3 without embedded art)
document.addEventListener(
  "error",
  (e) => {
    const img = e.target;
    if (!img || img.tagName !== "IMG") return;
    const remoteFallback = img.dataset.fallbackCover || "";
    if (
      remoteFallback &&
      !img.dataset.coverFallbackTried &&
      !(typeof state !== "undefined" && state.isOffline)
    ) {
      img.dataset.coverFallbackTried = "1";
      img.src = remoteFallback;
      return;
    }
    if (!img.dataset.coverDefaultApplied) {
      img.dataset.coverDefaultApplied = "1";
      img.src = FALLBACK_COVER;
    }
  },
  true
);

const THEME_PALETTES = [
  {
    id: "indigo",
    name: "Azul Índigo",
    tag: "Predeterminado",
    accent: "#2b59ff",
    bright: "#6088ff",
    deep: "#12267a",
    rgb: "43, 89, 255",
    brightRgb: "96, 136, 255",
    contrast: "#ffffff",
  },
  {
    id: "spotify",
    name: "Verde Spotify",
    tag: "Clásico vibrante",
    accent: "#1ed760",
    bright: "#2ef272",
    deep: "#0f5132",
    rgb: "30, 215, 96",
    brightRgb: "46, 242, 114",
    contrast: "#070908",
  },
  {
    id: "pastel-pink",
    name: "Rosa Pastel",
    tag: "Suave & estético",
    accent: "#f9a8d4",
    bright: "#fbcfe8",
    deep: "#be185d",
    rgb: "249, 168, 212",
    brightRgb: "251, 207, 232",
    contrast: "#180a12",
  },
  {
    id: "royal-purple",
    name: "Morado Real",
    tag: "Púrpura profundo",
    accent: "#9333ea",
    bright: "#c084fc",
    deep: "#4c1d95",
    rgb: "147, 51, 234",
    brightRgb: "192, 132, 252",
    contrast: "#ffffff",
  },
  {
    id: "youtube-red",
    name: "Rojo YouTube",
    tag: "Intenso & directo",
    accent: "#ff0033",
    bright: "#ff4d6d",
    deep: "#99001f",
    rgb: "255, 0, 51",
    brightRgb: "255, 77, 109",
    contrast: "#ffffff",
  },
  {
    id: "sun-yellow",
    name: "Amarillo Sol",
    tag: "Luminoso & cálido",
    accent: "#facc15",
    bright: "#fde047",
    deep: "#a16207",
    rgb: "250, 204, 21",
    brightRgb: "253, 224, 71",
    contrast: "#141105",
  },
  {
    id: "suspicious-orange",
    name: "Naranja Sospechoso",
    tag: "Negro & ámbar intenso",
    accent: "#ffa31a",
    bright: "#ffbd59",
    deep: "#995c00",
    rgb: "255, 163, 26",
    brightRgb: "255, 189, 89",
    contrast: "#0b0800",
  },
];

const THEME_MAP = Object.fromEntries(THEME_PALETTES.map((t) => [t.id, t]));
const DEFAULT_THEME_ID = "indigo";

const state = {
  view: "home",
  viewHistory: [],
  settingsTab: "appearance",
  activePlaylistId: null,
  activeArtist: null,
  activeAlbumId: null,
  libraryTab: "likes",
  downloadsTab: "songs", // "songs" | "artists" | "albums"
  batchSelect: { active: false, scope: "", playlistId: "", ids: new Set() },
  searchQuery: "",
  searchMode: "all", // "all" | "youtube"
  searchResults: null,
  homeData: null,
  forYouData: null,
  tasteSummary: null,
  profiles: [],
  activeProfileId: "default",
  playlists: [],
  likedIds: new Set(),
  likedTracks: [],
  downloadedIds: new Set(),
  downloadedTracks: [],
  downloadJobs: [],
  settings: {
    download_format: "mp3",
    download_bitrate: "320",
    eq_preset: "Flat",
    eq_gains: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    custom_eq_presets: {},
    audio_effects: {},
    autoplay_radio: true,
    crossfade: false,
    normalize_volume: false,
    censorship_filter: false,
    audio_cache_mb: 300,
    audio_output_id: "default",
    audio_output_label: "",
    theme_color: DEFAULT_THEME_ID,
    dynamic_ambient: false,
  },
  isOffline: typeof navigator !== "undefined" ? !navigator.onLine : false,
  dragQueueIdx: null,
  studioFxTab: "eq",

  // Player & Smart Up-Next Radio state
  queue: [],
  queueIndex: -1,
  queueSource: { type: "radio", label: "", seedTrack: null },
  radio: {
    mode: "mix", // "mix" | "discover" | "artist"
    seedTrack: null,
    reason: "",
    loading: false,
    refilling: false,
    requestSeq: 0,
  },
  currentTrack: null,
  isPlaying: false,
  isBuffering: false,
  shuffle: false,
  repeatMode: "off", // "off" | "all" | "one"
  isMuted: false,
  lastVolume: 0.85,

  // Lyrics state
  lyrics: { trackId: null, synced: [], plain: "", found: false, loading: false },
  activeLyricIdx: -1,

  // Panels
  rightOpen: false,
  rightTab: "queue",
  fsOpen: false,
  fsMode: "player",

  // Track registry for clean DOM click delegation
  trackMap: new Map(),
  collectionFilter: {
    likes: { q: "", sort: "default" },
    playlist: { q: "", sort: "default" },
    downloads: { q: "", sort: "default" },
  },
  _playSeq: 0,
  _pendingResumeTime: 0,
  _sessionRestored: false,
  _playTracker: {
    trackId: null,
    completedSent: false,
    retried: false,
    prefetchedNextId: null,
    consecutiveErrors: 0,
    crossfadeFadingOut: false,
  },
};

const audioEngine = new AudioEngine();
const audio = audioEngine.audio;
let dlPollTimer = null;
let searchDebounce = null;
let isSeeking = false;

// --------------------------------------------------------------------------
// Helpers
// --------------------------------------------------------------------------

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function safeHexColor(val, fallback = "#1e4fa3") {
  const s = String(val || "").trim();
  return /^#[0-9a-fA-F]{3,8}$/.test(s) ? s : fallback;
}

function safeGradient(val, fallback = "linear-gradient(135deg,#1e4fa3,#0b2254)") {
  const s = String(val || "").trim();
  if (/^linear-gradient\(\s*\d{1,3}deg\s*,\s*(?:#[0-9a-fA-F]{3,8}\s*,\s*){1,3}#[0-9a-fA-F]{3,8}\s*\)$/i.test(s)) {
    return s;
  }
  return safeHexColor(s, fallback);
}

function fmtFans(n) {
  const v = Number(n) || 0;
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M seguidores`;
  if (v >= 1_000) return `${Math.round(v / 1_000)}K seguidores`;
  return v > 0 ? `${v} seguidores` : "Artista";
}

function isTrackOfflineReady(track) {
  if (!track) return false;
  return Boolean(track.is_downloaded || track.has_local_file || String(track.id || "").startsWith("local:"));
}

function fmtTime(sec) {
  if (!Number.isFinite(sec) || sec < 0) return "0:00";
  const s = Math.floor(sec);
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${r < 10 ? "0" : ""}${r}`;
}

function fmtBytes(bytes) {
  if (!bytes) return "";
  const mb = bytes / (1024 * 1024);
  return mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.round(bytes / 1024)} KB`;
}

function triggerHaptic(style = "tick") {
  if (window.DSoundAndroid && typeof window.DSoundAndroid.haptic === "function") {
    try {
      window.DSoundAndroid.haptic(style);
    } catch (_) {}
  }
}

function renderSkeletonMarkup(kind = "collection") {
  if (kind === "home") {
    return `
      <div class="skel-box skel-hero"></div>
      <div class="skel-quick-grid">${'<div class="skel-box skel-quick"></div>'.repeat(6)}</div>
      <div class="skel-cards-grid">${'<div class="skel-box skel-card"></div>'.repeat(6)}</div>
    `;
  }
  if (kind === "search") {
    return `
      <div class="skel-cards-grid">${'<div class="skel-box skel-card"></div>'.repeat(4)}</div>
      <div class="skel-rows">${'<div class="skel-box skel-row"></div>'.repeat(6)}</div>
    `;
  }
  return `
    <div class="skel-box skel-hero"></div>
    <div class="skel-rows">${'<div class="skel-box skel-row"></div>'.repeat(7)}</div>
  `;
}

function renderErrorCard(container, title, detail, onRetry) {
  container.innerHTML = `
    <div class="error-state-card">
      <div class="error-state-icon"><i class="fa-solid fa-wifi" aria-hidden="true"></i></div>
      <h3>${esc(title)}</h3>
      <p>${esc(detail || "No se pudo completar la solicitud.")}</p>
      ${onRetry ? `<button class="pill-btn accent-pill" id="btn-retry-view"><i class="fa-solid fa-arrows-rotate" aria-hidden="true"></i> Reintentar</button>` : ""}
    </div>
  `;
  const retryBtn = $("#btn-retry-view", container);
  if (retryBtn && typeof onRetry === "function") {
    retryBtn.onclick = () => onRetry();
  }
}

function getGreeting() {
  const h = new Date().getHours();
  if (h < 12) return "Buenos días";
  if (h < 19) return "Buenas tardes";
  return "Buenas noches";
}

const COLLECTION_LIST_KEYS = new Set(["playlist", "likes", "downloads"]);

function registerTrack(track) {
  if (!track || !track.id) return track;
  state.trackMap.set(track.id, track);
  if (state.trackMap.size > 900) {
    const keep = new Set(state.likedIds);
    if (state.currentTrack?.id) keep.add(state.currentTrack.id);
    for (const q of state.queue) {
      if (q?.id) keep.add(q.id);
    }
    for (const key of state.trackMap.keys()) {
      if (state.trackMap.size <= 650) break;
      if (!keep.has(key)) state.trackMap.delete(key);
    }
  }
  return track;
}

function cloneQueueTrack(track, kind = "radio") {
  return { ...track, _queueKind: kind };
}

function canonicalTrackKeyJS(track) {
  if (!track) return "";
  const norm = (s) =>
    String(s || "")
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
  const artist = norm(track.artist)
    .replace(" - topic", "")
    .split(/\s*(?:,|&|;|\/|\bfeat\.?\b|\bft\.?\b|\bwith\b|\bx\b)\s*/i)[0]
    .replace(/[^a-z0-9]+/g, "");
  const title = norm(track.title)
    .replace(/[\(\[\{].*?[\)\]\}]/g, " ")
    .replace(/\b(?:feat\.?|ft\.?|official\s+audio|official\s+video|lyrics|remastered(?:\s+\d{4})?)\b/gi, " ")
    .replace(/[^a-z0-9]+/g, "");
  return `${artist}::${title}`;
}

function showToast(msg, opts = {}) {
  const wrap = $("#toast-container");
  const el = document.createElement("div");
  const hasAction = Boolean(opts && opts.actionLabel && typeof opts.onAction === "function");
  el.className = hasAction ? "toast toast-with-action" : "toast";
  const textSpan = document.createElement("span");
  textSpan.textContent = msg;
  el.appendChild(textSpan);

  let dismissed = false;
  const removeToast = () => {
    if (dismissed) return;
    dismissed = true;
    el.style.opacity = "0";
    el.style.transition = "opacity 0.25s";
    setTimeout(() => el.remove(), 260);
  };

  if (hasAction) {
    const actBtn = document.createElement("button");
    actBtn.type = "button";
    actBtn.className = "toast-action-btn";
    actBtn.textContent = opts.actionLabel;
    actBtn.onclick = () => {
      removeToast();
      try {
        opts.onAction();
      } catch (_) {}
    };
    el.appendChild(actBtn);
  }
  wrap.appendChild(el);
  const ttl = Number(opts?.durationMs) || (hasAction ? 4800 : 2900);
  setTimeout(removeToast, ttl);
}

function updateSliderFill(input) {
  if (!input) return;
  const min = Number(input.min) || 0;
  const max = Number(input.max) || 100;
  const val = Number(input.value) || 0;
  const pct = max > min ? ((val - min) / (max - min)) * 100 : 0;
  input.style.setProperty("--pct", `${pct}%`);
}

function applyThemeColor(themeId) {
  const theme = THEME_MAP[themeId] || THEME_MAP[DEFAULT_THEME_ID];
  const root = document.documentElement;
  root.style.setProperty("--accent", theme.accent);
  root.style.setProperty("--accent-bright", theme.bright);
  root.style.setProperty("--accent-deep", theme.deep);
  root.style.setProperty("--accent-rgb", theme.rgb);
  root.style.setProperty("--accent-bright-rgb", theme.brightRgb);
  root.style.setProperty("--accent-contrast", theme.contrast);
  root.style.setProperty("--accent-dim", `rgba(${theme.rgb}, 0.16)`);
  if (!state.settings.dynamic_ambient || !state.currentTrack) {
    root.style.setProperty("--ambient-rgb", theme.rgb);
  }
  audioEngine.setThemeColors(theme.rgb, theme.brightRgb);
  try {
    localStorage.setItem("dsoundpro_theme", theme.id);
  } catch (_) {}
  return theme;
}

function setAmbientFromTrack(track) {
  if (!state.settings.dynamic_ambient) {
    const theme = THEME_MAP[state.settings.theme_color] || THEME_MAP[DEFAULT_THEME_ID];
    document.documentElement.style.setProperty("--ambient-rgb", theme.rgb);
    return;
  }
  const palette = [
    "99, 102, 241",
    "30, 215, 96",
    "249, 168, 212",
    "147, 51, 234",
    "255, 0, 51",
    "6, 182, 212",
    "249, 115, 22",
  ];
  const seed = (track?.title || "DSoundPro")
    .split("")
    .reduce((acc, ch) => acc + ch.charCodeAt(0), 0);
  const rgb = palette[seed % palette.length];
  document.documentElement.style.setProperty("--ambient-rgb", rgb);
}

// --------------------------------------------------------------------------
// Initialization & Data Sync
// --------------------------------------------------------------------------

async function syncAllAppData(opts = {}) {
  const [homeData, likesRes, dlRes, settingsRes, profRes] = await Promise.all([
    API.getHome(),
    API.getLikes(),
    API.getDownloads(),
    API.getSettings(),
    API.getProfiles().catch(() => ({ active_id: "default", profiles: [{ id: "default", name: "Principal", avatar_color: "#1e4fa3" }] })),
  ]);
  state.homeData = homeData;
  state.playlists = homeData.playlists || [];
  state.likedTracks = likesRes.tracks || [];
  state.likedIds = new Set(state.likedTracks.map((t) => t.id));
  state.downloadedTracks = dlRes.tracks || [];
  state.downloadedIds = new Set(state.downloadedTracks.map((t) => t.id));
  state.downloadJobs = dlRes.jobs || [];
  state.profiles = profRes.profiles || [];
  state.activeProfileId = profRes.active_id || "default";
  state.settings = {
    download_format: "mp3",
    download_bitrate: "320",
    eq_preset: "Flat",
    eq_gains: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    custom_eq_presets: {},
    audio_effects: {},
    autoplay_radio: true,
    crossfade: false,
    normalize_volume: false,
    censorship_filter: false,
    audio_cache_mb: 300,
    audio_output_id: "default",
    audio_output_label: "",
    theme_color: DEFAULT_THEME_ID,
    dynamic_ambient: false,
    telemetry_enabled: true,
    telemetry_notice_seen: false,
    telemetry_dsn: "",
    telemetry_channel: "beta",
    ...(settingsRes.settings || {}),
  };
  if (window.DSoundTelemetry) {
    window.DSoundTelemetry.setEnabled(Boolean(state.settings.telemetry_enabled));
    window.DSoundTelemetry.addBreadcrumb("app", "Settings loaded", {
      channel: state.settings.telemetry_channel || "beta",
    });
  }
  audioEngine.setCrossfade(Boolean(state.settings.crossfade));
  audioEngine.setNormalizeVolume(Boolean(state.settings.normalize_volume));
  audioEngine.setCustomPresets(state.settings.custom_eq_presets || {});
  audioEngine.setLikeStateResolver((tr) => Boolean(tr && state.likedIds.has(tr.id)));
  if (state.settings.audio_output_id && state.settings.audio_output_id !== "default") {
    audioEngine
      .setAudioOutput(state.settings.audio_output_id, state.settings.audio_output_label || "")
      .catch(() => {});
  }
  applyThemeColor(state.settings.theme_color || DEFAULT_THEME_ID);

  // Apply saved audio effects & 10-band EQ settings (auto-migrates legacy 5-band curves)
  audioEngine.setEffectsConfig(state.settings.audio_effects || {});
  if (state.settings.eq_preset && audioEngine.getPresetGains(state.settings.eq_preset)) {
    audioEngine.applyPreset(state.settings.eq_preset);
  } else if (Array.isArray(state.settings.eq_gains) && state.settings.eq_gains.length > 0) {
    audioEngine.setAllBandGains(state.settings.eq_gains);
    audioEngine.eqPreset = "Personalizado";
  }

  updateTopbarProfileUI();
  renderSidebarPlaylists();
  updateDownloadBadge();
  renderCurrentView();
  maybeStartDownloadPolling();

  if (!state._sessionRestored && !state.currentTrack) {
    state._sessionRestored = true;
    restorePlaybackSession();
  }

  if (!state._telemetryNoticeChecked) {
    state._telemetryNoticeChecked = true;
    maybeShowTelemetryConsentModal();
  }

  // Load personalized "Recomendado para ti" & taste summary in parallel (non-blocking)
  if (!opts.skipForYou) {
    loadForYouAsync();
  }
}

async function loadForYouAsync() {
  try {
    const data = await API.getForYou(12);
    state.forYouData = data;
    if (state.view === "home") {
      renderHomeView($("#main-content"));
    }
  } catch (_) {}
}

function getActiveProfileObj() {
  return (
    state.profiles.find((p) => p.id === state.activeProfileId) ||
    state.profiles[0] || { id: "default", name: "Principal", avatar_color: "#1e4fa3" }
  );
}

function updateTopbarProfileUI() {
  const prof = getActiveProfileObj();
  const av = $("#topbar-profile-avatar");
  const nm = $("#topbar-profile-name");
  if (av) {
    av.textContent = (prof.name || "P").trim().charAt(0).toUpperCase() || "P";
    av.style.background = safeHexColor(prof.avatar_color, "var(--accent)");
  }
  if (nm) {
    nm.textContent = prof.name || "Principal";
  }
}

function updateOfflineBanner() {
  const banner = $("#offline-banner");
  if (!banner) return;
  banner.hidden = !state.isOffline;
}

function bindOfflineEvents() {
  updateOfflineBanner();
  const goDl = $("#btn-offline-go-downloads");
  if (goDl) goDl.onclick = () => navigate("downloads");
  window.addEventListener("offline", () => {
    state.isOffline = true;
    updateOfflineBanner();
    showToast("Sin conexión a Internet — reproduciendo solo descargas locales");
  });
  window.addEventListener("online", () => {
    state.isOffline = false;
    updateOfflineBanner();
    showToast("Conexión restaurada");
  });
}

async function initApp() {
  if (typeof window.DSoundAndroid !== "undefined") {
    document.body.classList.add("is-android-app");
  }
  // Apply cached theme immediately before network calls for zero color flash
  let initialTheme = DEFAULT_THEME_ID;
  try {
    initialTheme = localStorage.getItem("dsoundpro_theme") || DEFAULT_THEME_ID;
  } catch (_) {}
  applyThemeColor(initialTheme);

  registerServiceWorker();
  bindOfflineEvents();
  bindGlobalEvents();
  bindAudioEvents();
  audioEngine.registerVisualizer($("#fs-visualizer"));

  try {
    await syncAllAppData();
  } catch (err) {
    $("#main-content").innerHTML = `
      <div class="empty-state">
        <h3>No se pudo conectar con el servidor DSoundPro</h3>
        <p>${esc(err.message)}</p>
        <button class="pill-btn accent-pill" onclick="location.reload()">Reintentar</button>
      </div>`;
  }
}

function registerServiceWorker() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
}

async function refreshSidebarAndMeta() {
  try {
    const [plRes, likesRes, dlRes] = await Promise.all([
      API.getPlaylists(),
      API.getLikes(),
      API.getDownloads(),
    ]);
    state.playlists = plRes.playlists || [];
    state.likedTracks = likesRes.tracks || [];
    state.likedIds = new Set(state.likedTracks.map((t) => t.id));
    state.downloadedTracks = dlRes.tracks || [];
    state.downloadedIds = new Set(state.downloadedTracks.map((t) => t.id));
    state.downloadJobs = dlRes.jobs || [];
    renderSidebarPlaylists();
    updateDownloadBadge();
  } catch (_) {}
}

function updateDownloadBadge() {
  const badge = $("#nav-dl-badge");
  const activeCount = state.downloadJobs.filter((j) =>
    ["queued", "downloading", "converting", "tagging"].includes(j.status)
  ).length;
  const total = activeCount > 0 ? activeCount : state.downloadedTracks.length;
  if (total > 0) {
    badge.hidden = false;
    badge.textContent = activeCount > 0 ? `${activeCount}↓` : String(total);
  } else {
    badge.hidden = true;
  }
}

function renderSidebarPlaylists() {
  $("#sidebar-likes-count").textContent = `${state.likedTracks.length} canciones`;
  const list = $("#sidebar-playlists");
  list.innerHTML = state.playlists
    .map((pl) => {
      const active = state.view === "playlist" && state.activePlaylistId === pl.id ? "active" : "";
      const art = pl.cover_url
        ? `<img src="${esc(pl.cover_url)}" alt="" />`
        : `<span style="color:#fff">♫</span>`;
      return `
        <button class="playlist-mini-item ${active}" data-open-playlist="${esc(pl.id)}">
          <div class="playlist-mini-art" style="background:${safeGradient(pl.cover_gradient)}">${art}</div>
          <div class="playlist-mini-meta">
            <span class="playlist-mini-title">${esc(pl.name)}</span>
            <span class="playlist-mini-sub">Playlist • ${pl.track_count || 0} canciones</span>
          </div>
        </button>`;
    })
    .join("");
}

// --------------------------------------------------------------------------
// Navigation & View Rendering
// --------------------------------------------------------------------------

function triggerTabAnimation(el, cls = "view-tab-enter") {
  if (!el) return;
  el.classList.remove("view-tab-enter", "subtab-enter", "swipe-in-right", "swipe-in-left");
  void el.offsetWidth;
  el.classList.add(cls);
}

function navigate(view, opts = {}) {
  const changed =
    state.view !== view ||
    (opts.playlistId && opts.playlistId !== state.activePlaylistId) ||
    (opts.albumId && opts.albumId !== state.activeAlbumId) ||
    (opts.artist && JSON.stringify(opts.artist) !== JSON.stringify(state.activeArtist));
  if (!opts.skipHistory && changed) {
    state.viewHistory.push({
      view: state.view,
      playlistId: state.activePlaylistId,
      artist: state.activeArtist,
      albumId: state.activeAlbumId,
    });
    if (state.viewHistory.length > 25) state.viewHistory.shift();
  }
  state.view = view;
  if (opts.playlistId !== undefined) state.activePlaylistId = opts.playlistId;
  if (opts.artist !== undefined) state.activeArtist = opts.artist;
  if (opts.albumId !== undefined) state.activeAlbumId = opts.albumId;

  $$(".nav-item, .mnav-item").forEach((el) => {
    const match = el.dataset.view === view || (view === "liked" && el.dataset.view === "library");
    el.classList.toggle("active", match);
  });
  renderSidebarPlaylists();
  renderCurrentView({ animate: true, animClass: opts.animClass });
  $("#main-content").scrollTo({ top: 0, behavior: "instant" });
}

async function renderCurrentView(opts = {}) {
  const main = $("#main-content");
  if (state.view === "home") {
    renderHomeView(main);
  } else if (state.view === "search") {
    renderSearchView(main);
  } else if (state.view === "library") {
    await renderLibraryView(main);
  } else if (state.view === "liked") {
    await renderLikedView(main);
  } else if (state.view === "downloads") {
    await renderDownloadsView(main);
  } else if (state.view === "playlist") {
    await renderPlaylistView(main, state.activePlaylistId);
  } else if (state.view === "smart-playlist") {
    renderSmartPlaylistView(main, state._activeSmartPlaylist);
  } else if (state.view === "artist") {
    await renderArtistView(main, state.activeArtist);
  } else if (state.view === "album") {
    await renderAlbumView(main, state.activeAlbumId);
  } else if (state.view === "settings") {
    await renderSettingsView(main);
  }
  if (opts.animate) {
    triggerTabAnimation(main, opts.animClass || "view-tab-enter");
  }
}

// --- HOME VIEW ---
function renderHomeView(container) {
  const data = state.homeData;
  if (!data) return;

  const recent = data.recently_played || [];
  const trending = data.trending || [];
  const artists = data.top_artists || [];
  const mixes = data.curated_mixes || [];
  const forYouTracks = state.forYouData?.tracks || [];
  const forYouSub = state.forYouData?.subtitle || "";

  recent.forEach(registerTrack);
  trending.forEach(registerTrack);
  forYouTracks.forEach(registerTrack);

  // Quick picks: liked + playlists + recent tracks (up to 6)
  const quickCards = [
    {
      title: "Tus Me Gusta",
      artHtml: `<div class="quick-card-art liked-art"><i class="fa-solid fa-heart" aria-hidden="true" style="font-size:1.25rem;color:#fff"></i></div>`,
      attrs: `data-quick-view="liked"`,
    },
    {
      title: "Descargas Offline (MP3)",
      artHtml: `<div class="quick-card-art" style="background:linear-gradient(135deg,var(--accent),var(--accent-deep))"><i class="fa-solid fa-download" aria-hidden="true" style="font-size:1.25rem;color:var(--accent-contrast)"></i></div>`,
      attrs: `data-quick-view="downloads"`,
    },
    ...state.playlists.slice(0, 2).map((pl) => ({
      title: pl.name,
      artHtml: pl.cover_url
        ? `<div class="quick-card-art"><img src="${esc(pl.cover_url)}" alt=""/></div>`
        : `<div class="quick-card-art" style="background:${esc(pl.cover_gradient)}"><i class="fa-solid fa-music" aria-hidden="true" style="font-size:1.15rem;color:#fff"></i></div>`,
      attrs: `data-open-playlist="${esc(pl.id)}"`,
    })),
    ...recent.slice(0, 2).map((t) => ({
      title: t.title,
      artHtml: `<div class="quick-card-art"><img ${trackCoverImgAttrs(t)} alt=""/></div>`,
      attrs: `data-play-track="${esc(t.id)}"`,
    })),
  ].slice(0, 6);

  const heroTrack = state.currentTrack || recent[0] || forYouTracks[0] || trending[0] || null;
  if (heroTrack) registerTrack(heroTrack);
  const heroIsCur = Boolean(state.currentTrack && heroTrack && state.currentTrack.id === heroTrack.id);
  const heroEyebrow = heroIsCur
    ? state.isPlaying
      ? "Reproduciendo ahora"
      : "Continuar escuchando"
    : recent.length
    ? "Tu última escucha"
    : "Destacado para ti";

  container.innerHTML = `
    <div class="greeting-header">
      <div>
        <h1 class="greeting-title">${getGreeting()}</h1>
        <p class="greeting-sub">Tu música en audio oficial y sin conexión.</p>
      </div>
    </div>

    ${
      heroTrack
        ? `
      <section class="home-resume-hero">
        <img class="home-resume-art" ${trackCoverImgAttrs(heroTrack)} alt="${esc(heroTrack.title)}" />
        <div class="home-resume-meta">
          <div class="home-resume-eyebrow">
            <i class="fa-solid ${heroIsCur && state.isPlaying ? "fa-wave-square" : "fa-headphones"}" aria-hidden="true"></i>
            <span>${esc(heroEyebrow)}</span>
          </div>
          <h2 class="home-resume-title">${esc(heroTrack.title)}</h2>
          <p class="home-resume-artist">${esc(heroTrack.artist)}</p>
          <div class="home-resume-actions">
            <button class="pill-btn accent-pill" id="btn-home-hero-play">
              <i class="fa-solid ${heroIsCur && state.isPlaying ? "fa-pause" : "fa-play"}" aria-hidden="true"></i>
              <span>${heroIsCur ? (state.isPlaying ? "Pausar" : "Reanudar") : "Reproducir"}</span>
            </button>
            <button class="pill-btn ghost-pill" id="btn-home-hero-radio">
              <i class="fa-solid fa-radio" aria-hidden="true"></i>
              <span>Mix similar</span>
            </button>
          </div>
        </div>
      </section>`
        : ""
    }

    <div class="quick-grid">
      ${quickCards
        .map(
          (c) => `
        <div class="quick-card" ${c.attrs}>
          ${c.artHtml}
          <span class="quick-card-title">${esc(c.title)}</span>
          <span class="floating-play"><i class="fa-solid fa-play" aria-hidden="true"></i></span>
        </div>`
        )
        .join("")}
    </div>

    ${
      recent.length
        ? `
      <section class="section-block">
        <div class="section-head">
          <h2 class="section-title">Escuchado recientemente</h2>
        </div>
        <div class="cards-grid">
          ${recent.slice(0, 8).map((t) => renderTrackCard(t, "recent")).join("")}
        </div>
      </section>`
        : ""
    }

    ${
      forYouTracks.length
        ? `
      <section class="section-block" id="home-for-you-section">
        <div class="section-head">
          <div>
            <h2 class="section-title">Recomendado para ti</h2>
            ${forYouSub ? `<p class="greeting-sub" style="margin-top:2px">${esc(forYouSub)}</p>` : ""}
          </div>
          <div class="section-head-actions">
            <button class="section-link" id="btn-refresh-for-you" title="Ver otras recomendaciones">
              <i class="fa-solid fa-arrows-rotate" aria-hidden="true"></i> Actualizar
            </button>
            <button class="section-link" id="btn-play-for-you">Reproducir mix</button>
          </div>
        </div>
        <div class="cards-grid">
          ${forYouTracks.slice(0, 8).map((t) => renderTrackCard(t, "foryou")).join("")}
        </div>
      </section>`
        : ""
    }

    <section class="section-block">
      <div class="section-head">
        <h2 class="section-title">Mixes hechos para ti</h2>
      </div>
      <div class="mixes-grid">
        ${mixes
          .map(
            (m) => `
          <div class="mix-card" style="background:${esc(m.gradient)}" data-run-query="${esc(m.query)}">
            <h3>${esc(m.title)}</h3>
            <p>${esc(m.subtitle)}</p>
          </div>`
          )
          .join("")}
      </div>
    </section>

    <section class="section-block">
      <div class="section-head">
        <h2 class="section-title">Tendencias Globales</h2>
        <button class="section-link" id="btn-play-all-trending">Reproducir todo</button>
      </div>
      <div class="cards-grid">
        ${trending.slice(0, 12).map((t) => renderTrackCard(t, "trending")).join("")}
      </div>
    </section>

    ${
      artists.length
        ? `
      <section class="section-block">
        <div class="section-head">
          <h2 class="section-title">Artistas populares</h2>
        </div>
        <div class="cards-grid">
          ${artists
            .slice(0, 8)
            .map(
              (a) => `
            <div class="media-card" data-open-artist-name="${esc(a.name)}" data-open-artist-id="${esc(a.id || "")}">
              <div class="media-card-art round">
                <img src="${esc(a.picture_url || FALLBACK_COVER)}" alt="${esc(a.name)}" loading="lazy" />
                <span class="floating-play"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.14v14l11-7-11-7z"/></svg></span>
              </div>
              <div class="media-card-title">${esc(a.name)}</div>
              <div class="media-card-sub">Artista</div>
            </div>`
            )
            .join("")}
        </div>
      </section>`
        : ""
    }
  `;

  const heroPlayBtn = $("#btn-home-hero-play", container);
  if (heroPlayBtn && heroTrack) {
    heroPlayBtn.onclick = () => {
      triggerHaptic("tap");
      if (state.currentTrack && state.currentTrack.id === heroTrack.id) {
        togglePlayPause();
      } else {
        playTrack(heroTrack, null, { startRadio: true });
      }
    };
  }
  const heroRadioBtn = $("#btn-home-hero-radio", container);
  if (heroRadioBtn && heroTrack) {
    heroRadioBtn.onclick = () => {
      triggerHaptic("tap");
      playTrack(heroTrack, null, { startRadio: true, forceRadio: true });
      showToast(`Iniciando mix similar a "${heroTrack.title}"`);
    };
  }

  const refreshForYouBtn = $("#btn-refresh-for-you", container);
  if (refreshForYouBtn) {
    refreshForYouBtn.onclick = async () => {
      if (refreshForYouBtn.disabled) return;
      refreshForYouBtn.disabled = true;
      refreshForYouBtn.innerHTML = `<i class="fa-solid fa-arrows-rotate fa-spin" aria-hidden="true"></i> Buscando...`;
      triggerHaptic("tick");
      try {
        const excludeIds = (state.forYouData?.tracks || []).map((t) => t.id).filter(Boolean);
        const fresh = await API.getForYou(12, { refresh: true, excludeIds });
        if (fresh && Array.isArray(fresh.tracks) && fresh.tracks.length) {
          state.forYouData = fresh;
          renderHomeView(container);
          const sec = $("#home-for-you-section", container);
          if (sec) triggerTabAnimation(sec, "subtab-enter");
          showToast("✓ Nuevas recomendaciones cargadas");
        } else {
          showToast("No se encontraron nuevas recomendaciones ahora");
          refreshForYouBtn.disabled = false;
          refreshForYouBtn.innerHTML = `<i class="fa-solid fa-arrows-rotate" aria-hidden="true"></i> Actualizar`;
        }
      } catch (err) {
        showToast(`No se pudieron actualizar: ${err.message}`);
        refreshForYouBtn.disabled = false;
        refreshForYouBtn.innerHTML = `<i class="fa-solid fa-arrows-rotate" aria-hidden="true"></i> Actualizar`;
      }
    };
  }
  const playForYouBtn = $("#btn-play-for-you", container);
  if (playForYouBtn) {
    playForYouBtn.onclick = () => {
      if (forYouTracks.length) playTrack(forYouTracks[0], forYouTracks, { sourceLabel: "Recomendado para ti" });
    };
  }
  const playTrendingBtn = $("#btn-play-all-trending", container);
  if (playTrendingBtn) {
    playTrendingBtn.onclick = () => {
      if (trending.length) playTrack(trending[0], trending, { sourceLabel: "Tendencias Globales" });
    };
  }
}

function renderTrackCard(track, listKey = "") {
  const isLocal = track.is_downloaded || track.has_local_file;
  return `
    <div class="media-card" data-play-track="${esc(track.id)}" data-list-key="${esc(listKey)}" data-ctx-track="${esc(track.id)}">
      <div class="media-card-art">
        <img ${trackCoverImgAttrs(track)} alt="${esc(track.title)}" loading="lazy" />
        ${isLocal ? `<span class="media-card-badge">MP3 ✓</span>` : ""}
        <span class="floating-play"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.14v14l11-7-11-7z"/></svg></span>
      </div>
      <div class="media-card-title">${esc(track.title)}</div>
      <div class="media-card-sub">${esc(track.artist)}</div>
    </div>`;
}

// --- SEARCH HISTORY & COLLECTION FILTER/SORT HELPERS ---
function _searchHistKey() {
  return `dsoundpro_search_hist_${state.activeProfileId || "default"}`;
}

function getSearchHistory() {
  try {
    const raw = localStorage.getItem(_searchHistKey());
    const arr = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr) ? arr.filter((x) => typeof x === "string" && x.trim()).slice(0, 12) : [];
  } catch (_) {
    return [];
  }
}

function addSearchHistory(query) {
  const q = (query || "").trim();
  if (q.length < 2) return;
  try {
    const cur = getSearchHistory().filter((x) => x.toLowerCase() !== q.toLowerCase());
    cur.unshift(q);
    localStorage.setItem(_searchHistKey(), JSON.stringify(cur.slice(0, 12)));
  } catch (_) {}
}

function removeSearchHistory(query) {
  try {
    const cur = getSearchHistory().filter((x) => x.toLowerCase() !== String(query || "").toLowerCase());
    localStorage.setItem(_searchHistKey(), JSON.stringify(cur));
  } catch (_) {}
}

function clearSearchHistory() {
  try {
    localStorage.removeItem(_searchHistKey());
  } catch (_) {}
}

function applyCollectionFilterSort(tracks, scopeKey) {
  const cfg = state.collectionFilter[scopeKey] || { q: "", sort: "default" };
  const q = (cfg.q || "").trim().toLowerCase();
  let list = tracks.slice();
  if (q) {
    list = list.filter(
      (t) =>
        String(t.title || "").toLowerCase().includes(q) ||
        String(t.artist || "").toLowerCase().includes(q) ||
        String(t.album || "").toLowerCase().includes(q)
    );
  }
  if (cfg.sort === "title") {
    list.sort((a, b) => String(a.title || "").localeCompare(String(b.title || ""), "es"));
  } else if (cfg.sort === "artist") {
    list.sort((a, b) => String(a.artist || "").localeCompare(String(b.artist || ""), "es"));
  } else if (cfg.sort === "duration") {
    list.sort((a, b) => (Number(b.duration) || 0) - (Number(a.duration) || 0));
  }
  return list;
}

function renderCollectionToolbar(scopeKey) {
  const cfg = state.collectionFilter[scopeKey] || { q: "", sort: "default" };
  return `
    <div class="collection-toolbar">
      <div class="collection-filter-wrap">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="11" cy="11" r="7.5"/><path d="M20 20l-4.2-4.2" stroke-linecap="round"/></svg>
        <input type="text" class="collection-filter-input" data-col-filter="${scopeKey}" value="${esc(cfg.q)}" placeholder="Filtrar por canción, artista o álbum..." />
      </div>
      <select class="styled-select collection-sort-select" data-col-sort="${scopeKey}">
        <option value="default" ${cfg.sort === "default" ? "selected" : ""}>Orden original</option>
        <option value="title" ${cfg.sort === "title" ? "selected" : ""}>Título (A-Z)</option>
        <option value="artist" ${cfg.sort === "artist" ? "selected" : ""}>Artista (A-Z)</option>
        <option value="duration" ${cfg.sort === "duration" ? "selected" : ""}>Mayor duración</option>
      </select>
    </div>`;
}

function bindCollectionToolbar(container, scopeKey, rerenderFn) {
  const inp = $(`[data-col-filter="${scopeKey}"]`, container);
  const sel = $(`[data-col-sort="${scopeKey}"]`, container);
  if (inp) {
    inp.oninput = () => {
      const pos = inp.selectionStart || inp.value.length;
      state.collectionFilter[scopeKey].q = inp.value;
      rerenderFn();
      const fresh = $(`[data-col-filter="${scopeKey}"]`, container);
      if (fresh) {
        fresh.focus();
        try {
          fresh.setSelectionRange(pos, pos);
        } catch (_) {}
      }
    };
  }
  if (sel) {
    sel.onchange = () => {
      state.collectionFilter[scopeKey].sort = sel.value;
      rerenderFn();
    };
  }
}

// --- SEARCH VIEW ---
function renderSearchView(container) {
  const genres = state.homeData?.genres || [];
  const res = state.searchResults;

  const modeBar = `
    <div class="sub-tabs" style="margin-bottom:16px">
      <button class="sub-tab ${state.searchMode === "all" ? "active" : ""}" data-search-mode="all">Catálogo HD</button>
      <button class="sub-tab ${state.searchMode === "lyrics" ? "active" : ""}" data-search-mode="lyrics"><i class="fa-solid fa-microphone-lines" aria-hidden="true"></i> Por Letra</button>
      <button class="sub-tab ${state.searchMode === "youtube" ? "active" : ""}" data-search-mode="youtube">YouTube / URL Directa</button>
    </div>`;

  if (!state.searchQuery) {
    const recentSearches = getSearchHistory();
    const historyBlock = recentSearches.length
      ? `
        <section class="section-block" style="margin-bottom:22px">
          <div class="section-head" style="margin-bottom:10px">
            <h2 class="section-title" style="font-size:1rem">Búsquedas recientes</h2>
            <button class="section-link" id="btn-clear-search-hist">Limpiar</button>
          </div>
          <div class="search-history-chips">
            ${recentSearches
              .map(
                (q) => `<span class="preset-chip custom-eq-chip" data-run-query="${esc(q)}"><span>🕒 ${esc(q)}</span><button class="preset-del-x" data-del-search-hist="${esc(q)}" title="Quitar">&times;</button></span>`
              )
              .join("")}
          </div>
        </section>`
      : "";

    container.innerHTML = `
      <div class="section-head"><h1 class="greeting-title">Explorar géneros</h1></div>
      ${modeBar}
      ${historyBlock}
      <p class="greeting-sub" style="margin-bottom:18px">Escribe el nombre de una canción, artista, álbum o pega un enlace de YouTube arriba.</p>
      <div class="genres-grid">
        ${genres
          .map(
            (g) => `
          <div class="genre-tile" style="background:linear-gradient(135deg, ${g.color}, ${g.accent})" data-run-query="${esc(g.query)}">
            <span>${esc(g.name)}</span>
          </div>`
          )
          .join("")}
      </div>`;

    const clrHist = $("#btn-clear-search-hist", container);
    if (clrHist) {
      clrHist.onclick = () => {
        clearSearchHistory();
        renderSearchView(container);
      };
    }
    $$("[data-del-search-hist]", container).forEach((btn) => {
      btn.onclick = (ev) => {
        ev.stopPropagation();
        removeSearchHistory(btn.dataset.delSearchHist);
        renderSearchView(container);
      };
    });
    return;
  }

  if (!res || res.loading) {
    container.innerHTML = `${modeBar}${renderSkeletonMarkup("search")}`;
    return;
  }

  if (res.error) {
    container.innerHTML = `${modeBar}<div id="search-error-host"></div>`;
    renderErrorCard(
      $("#search-error-host", container),
      "No se pudo completar la búsqueda",
      res.error,
      () => performSearch(state.searchQuery, state.searchMode)
    );
    return;
  }

  const tracks = res.tracks || [];
  const artists = res.artists || [];
  tracks.forEach(registerTrack);

  const topTracks = artists.length > 0 && tracks.length > 0 ? tracks.slice(0, 3) : [];
  const restTracks = artists.length > 0 && tracks.length > 0 ? tracks.slice(3) : tracks;

  container.innerHTML = `
    <div class="section-head">
      <h1 class="section-title">Resultados para "${esc(state.searchQuery)}"</h1>
      ${tracks.length ? `<button class="pill-btn accent-pill" id="btn-play-search-all">Reproducir resultados</button>` : ""}
    </div>
    ${modeBar}
    ${
      topTracks.length
        ? `
      <section class="section-block">
        <h3 class="section-title" style="font-size:1.05rem;margin-bottom:10px">Mejores resultados</h3>
        <div class="track-list">${topTracks.map((t, i) => renderTrackRow(t, i, "search")).join("")}</div>
      </section>`
        : ""
    }
    ${
      artists.length
        ? `
      <section class="section-block">
        <h3 class="section-title" style="font-size:1.05rem;margin-bottom:12px">Artistas</h3>
        <div class="cards-grid">
          ${artists
            .slice(0, 6)
            .map(
              (a) => `
            <div class="media-card" data-open-artist-name="${esc(a.name)}" data-open-artist-id="${esc(a.id || "")}">
              <div class="media-card-art round">
                <img src="${esc(a.picture_url || FALLBACK_COVER)}" alt="${esc(a.name)}" loading="lazy" />
              </div>
              <div class="media-card-title">${esc(a.name)}</div>
              <div class="media-card-sub">Artista</div>
            </div>`
            )
            .join("")}
        </div>
      </section>`
        : ""
    }
    ${
      restTracks.length || !topTracks.length
        ? `
      <section class="section-block">
        <h3 class="section-title" style="font-size:1.05rem;margin-bottom:10px">${topTracks.length ? `Más canciones (${restTracks.length})` : `Canciones (${tracks.length})`}</h3>
        ${
          restTracks.length
            ? `<div class="track-list">${restTracks
                .map((t, i) => renderTrackRow(t, topTracks.length ? i + 3 : i, "search"))
                .join("")}</div>`
            : `<div class="empty-state"><p>No encontramos canciones. Prueba cambiar a modo <strong>YouTube / URL Directa</strong> arriba.</p></div>`
        }
      </section>`
        : ""
    }
  `;

  const playAllBtn = $("#btn-play-search-all", container);
  if (playAllBtn) {
    playAllBtn.onclick = () => playTrack(tracks[0], tracks, { sourceLabel: `Búsqueda: ${state.searchQuery}` });
  }
}

async function performSearch(query, mode = state.searchMode) {
  state.searchQuery = (query || "").trim();
  state.searchMode = mode;
  $("#global-search-input").value = state.searchQuery;
  $("#btn-clear-search").hidden = !state.searchQuery;

  if (state.view !== "search") {
    navigate("search");
  }
  if (!state.searchQuery) {
    state.searchResults = null;
    renderCurrentView();
    return;
  }

  state.searchResults = { loading: true, tracks: [], artists: [] };
  renderCurrentView();
  addSearchHistory(state.searchQuery);

  if (state._searchAbortCtrl) {
    try { state._searchAbortCtrl.abort(); } catch (_) {}
  }
  const abortCtrl = new AbortController();
  state._searchAbortCtrl = abortCtrl;

  try {
    const data = await API.search(state.searchQuery, state.searchMode, { signal: abortCtrl.signal });
    if (abortCtrl.signal.aborted) return;
    state.searchResults = data;
    if (state.view === "search") renderCurrentView();
  } catch (err) {
    if (err?.name === "AbortError" || abortCtrl.signal.aborted) return;
    state.searchResults = { tracks: [], artists: [], error: err.message };
    if (state.view === "search") renderCurrentView();
  }
}

// --- LIBRARY VIEW ---
async function renderLibraryView(container) {
  await refreshSidebarAndMeta();
  const [histRes, statsRes, smartRes] = await Promise.all([
    API.getHistory().catch(() => ({ recently_played: [], most_played: [] })),
    state.libraryTab === "stats" ? API.getListeningStats().catch(() => null) : Promise.resolve(null),
    state.libraryTab === "playlists" ? API.getSmartPlaylists().catch(() => ({ smart_playlists: [] })) : Promise.resolve({ smart_playlists: [] }),
  ]);
  const smartPlaylists = smartRes?.smart_playlists || [];
  smartPlaylists.forEach((sp) => (sp.tracks || []).forEach(registerTrack));
  const recent = histRes.recently_played || [];
  const most = histRes.most_played || [];
  recent.forEach(registerTrack);
  most.forEach(registerTrack);
  state.likedTracks.forEach(registerTrack);
  if (statsRes?.top_tracks) statsRes.top_tracks.forEach(registerTrack);

  let bodyHtml = "";
  if (state.libraryTab === "likes") {
    bodyHtml = state.likedTracks.length
      ? `<div class="track-list">${state.likedTracks.map((t, i) => renderTrackRow(t, i, "likes")).join("")}</div>`
      : `<div class="empty-state"><p>Aún no tienes canciones en Me Gusta. Toca el corazón en cualquier canción.</p></div>`;
  } else if (state.libraryTab === "playlists") {
    const renderSmartArt = (sp) => {
      const covers = [];
      const seenCov = new Set();
      for (const tr of sp.tracks || []) {
        const c = getTrackCover(tr);
        if (c && c !== FALLBACK_COVER && !seenCov.has(c)) {
          seenCov.add(c);
          covers.push(c);
          if (covers.length >= 4) break;
        }
      }
      if (covers.length >= 2) {
        while (covers.length < 4) covers.push(covers[covers.length % seenCov.size]);
        return `<div class="smart-mosaic">${covers
          .map((c) => `<img src="${esc(c)}" alt="" loading="lazy" />`)
          .join("")}</div>`;
      }
      return `<i class="fa-solid ${esc(sp.icon || "fa-wand-magic-sparkles")}" aria-hidden="true" style="font-size:2.3rem;opacity:0.9"></i>`;
    };
    const smartSectionHtml = smartPlaylists.length
      ? `
        <h3 class="section-title" style="font-size:1.05rem;margin-bottom:12px">Playlists Inteligentes (Automáticas)</h3>
        <div class="cards-grid" style="margin-bottom:26px">
          ${smartPlaylists
            .map(
              (sp, spIdx) => `
            <div class="media-card smart-pl-card" data-open-smart-pl="${spIdx}">
              <div class="media-card-art" style="background:${safeGradient(sp.gradient)};display:flex;align-items:center;justify-content:center">
                ${renderSmartArt(sp)}
                <span class="floating-play"><i class="fa-solid fa-play" aria-hidden="true"></i></span>
              </div>
              <div class="media-card-title">${esc(sp.name)}</div>
              <div class="media-card-sub">${(sp.tracks || []).length} canciones • ${esc(sp.subtitle || "")}</div>
            </div>`
            )
            .join("")}
        </div>
        <h3 class="section-title" style="font-size:1.05rem;margin-bottom:12px">Tus Playlists</h3>`
      : "";

    bodyHtml = `
      ${smartSectionHtml}
      <div class="cards-grid">
        <div class="media-card" id="card-create-pl" style="border:1px dashed rgba(var(--accent-rgb),0.5);display:flex;flex-direction:column;justify-content:center;align-items:center;min-height:210px;text-align:center">
          <div style="width:54px;height:54px;border-radius:50%;background:var(--accent-dim);color:var(--accent);display:flex;align-items:center;justify-content:center;font-size:1.5rem;margin-bottom:10px"><i class="fa-solid fa-plus" aria-hidden="true"></i></div>
          <div class="media-card-title">Crear Playlist</div>
          <div class="media-card-sub">Organiza tu música</div>
        </div>
        ${state.playlists
          .map(
            (pl) => `
          <div class="media-card" data-open-playlist="${esc(pl.id)}">
            <div class="media-card-art" style="background:${safeGradient(pl.cover_gradient)};display:flex;align-items:center;justify-content:center">
              ${pl.cover_url ? `<img src="${esc(pl.cover_url)}" alt="" />` : `<i class="fa-solid fa-music" aria-hidden="true" style="font-size:2.4rem;opacity:0.75"></i>`}
              <span class="floating-play"><i class="fa-solid fa-play" aria-hidden="true"></i></span>
            </div>
            <div class="media-card-title">${esc(pl.name)}</div>
            <div class="media-card-sub">${pl.track_count || 0} canciones${pl.auto_offline ? " • Offline" : ""}</div>
          </div>`
          )
          .join("")}
      </div>`;
  } else if (state.libraryTab === "stats") {
    const st = statsRes || { total_plays: 0, total_minutes: 0, total_hours: 0, likes_count: 0, downloads_count: 0, streak_days: 0, top_artists: [], top_tracks: [] };
    const timeLabel = st.total_hours >= 1 ? `${st.total_hours} h` : `${st.total_minutes} min`;
    bodyHtml = `
      <div class="stats-kpi-grid">
        <div class="stats-kpi-card">
          <div class="stats-kpi-val">${esc(timeLabel)}</div>
          <div class="stats-kpi-lbl"><i class="fa-solid fa-headphones" aria-hidden="true"></i> Tiempo escuchado</div>
        </div>
        <div class="stats-kpi-card">
          <div class="stats-kpi-val">${st.total_plays}</div>
          <div class="stats-kpi-lbl"><i class="fa-solid fa-play" aria-hidden="true"></i> Reproducciones</div>
        </div>
        <div class="stats-kpi-card">
          <div class="stats-kpi-val">${st.streak_days} d</div>
          <div class="stats-kpi-lbl"><i class="fa-solid fa-fire" aria-hidden="true"></i> Racha diaria</div>
        </div>
        <div class="stats-kpi-card">
          <div class="stats-kpi-val">${st.likes_count}</div>
          <div class="stats-kpi-lbl"><i class="fa-solid fa-heart" aria-hidden="true"></i> Me Gusta</div>
        </div>
      </div>
      ${
        st.top_artists.length
          ? `
        <h3 class="section-title" style="font-size:1.05rem;margin-bottom:10px">Tus Top Artistas</h3>
        <div class="stats-artists-row">
          ${st.top_artists
            .map(
              (a, i) => `
            <div class="stats-artist-pill" data-open-artist-name="${esc(a.artist)}" data-open-artist-id="">
              <img src="${esc(a.cover_url || FALLBACK_COVER)}" alt="" />
              <div class="stats-artist-meta">
                <div class="stats-artist-name">#${i + 1} ${esc(a.artist)}</div>
                <div class="stats-artist-plays">${a.plays} reproducciones</div>
              </div>
            </div>`
            )
            .join("")}
        </div>`
          : ""
      }
      <h3 class="section-title" style="font-size:1.05rem;margin-bottom:10px">Tus Canciones Más Repetidas</h3>
      ${
        st.top_tracks.length
          ? `<div class="track-list">${st.top_tracks.map((t, i) => renderTrackRow(t, i, "statsTop")).join("")}</div>`
          : `<div class="empty-state"><p>Escucha algunas canciones para ver tu resumen musical aquí.</p></div>`
      }
    `;
  } else {
    bodyHtml = `
      ${
        most.length
          ? `<h3 class="section-title" style="font-size:1.05rem;margin-bottom:10px">Tus más escuchadas</h3>
             <div class="track-list" style="margin-bottom:24px">${most.map((t, i) => renderTrackRow(t, i, "most")).join("")}</div>`
          : ""
      }
      <h3 class="section-title" style="font-size:1.05rem;margin-bottom:10px">Historial reciente</h3>
      ${
        recent.length
          ? `<div class="track-list">${recent.map((t, i) => renderTrackRow(t, i, "history")).join("")}</div>`
          : `<div class="empty-state"><p>Tu historial de reproducción aparecerá aquí.</p></div>`
      }`;
  }

  container.innerHTML = `
    <div class="section-head">
      <h1 class="greeting-title">Tu Biblioteca</h1>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <button class="pill-btn ghost-pill" id="btn-lib-import-yt"><i class="fa-solid fa-share-nodes" aria-hidden="true"></i> Importar (Spotify / Deezer / YT)</button>
        <button class="pill-btn accent-pill" id="btn-lib-new-pl"><i class="fa-solid fa-plus" aria-hidden="true"></i> Nueva Playlist</button>
      </div>
    </div>
    <div class="sub-tabs">
      <button class="sub-tab ${state.libraryTab === "likes" ? "active" : ""}" data-lib-tab="likes">Me Gusta (${state.likedTracks.length})</button>
      <button class="sub-tab ${state.libraryTab === "playlists" ? "active" : ""}" data-lib-tab="playlists">Playlists (${state.playlists.length})</button>
      <button class="sub-tab ${state.libraryTab === "history" ? "active" : ""}" data-lib-tab="history">Historial</button>
      <button class="sub-tab ${state.libraryTab === "stats" ? "active" : ""}" data-lib-tab="stats"><i class="fa-solid fa-fire" aria-hidden="true"></i> Resumen</button>
    </div>
    ${bodyHtml}
  `;

  state._tempLists = { likes: state.likedTracks, most, history: recent, statsTop: statsRes?.top_tracks || [] };
  const impYt = $("#btn-lib-import-yt", container);
  if (impYt) impYt.onclick = openImportYoutubePlaylistModal;
  const newPl = $("#btn-lib-new-pl", container);
  if (newPl) newPl.onclick = openCreatePlaylistModal;
  const cardPl = $("#card-create-pl", container);
  if (cardPl) cardPl.onclick = openCreatePlaylistModal;
  $$("[data-open-smart-pl]", container).forEach((el) => {
    el.onclick = () => {
      const sp = smartPlaylists[Number(el.dataset.openSmartPl)];
      if (!sp) return;
      state._activeSmartPlaylist = sp;
      navigate("smart-playlist");
    };
  });
}

function renderSmartPlaylistView(container, sp) {
  if (!sp) {
    navigate("library");
    return;
  }
  const tracks = sp.tracks || [];
  tracks.forEach(registerTrack);
  state._tempLists = { smartPl: tracks };
  container.innerHTML = `
    <div class="view-hero" style="background:linear-gradient(135deg, rgba(var(--accent-rgb),0.32), rgba(18,18,22,0.95))">
      <div class="view-hero-art" style="background:${safeGradient(sp.gradient)};display:flex;align-items:center;justify-content:center">
        <i class="fa-solid ${esc(sp.icon || "fa-music")}" aria-hidden="true" style="font-size:3.4rem;color:#fff;opacity:0.92"></i>
      </div>
      <div class="view-hero-meta">
        <span class="hero-kicker">PLAYLIST INTELIGENTE • 100% LOCAL</span>
        <h1 class="hero-title">${esc(sp.name)}</h1>
        <p class="hero-desc">${esc(sp.subtitle || "")} • ${tracks.length} canciones</p>
        <div class="hero-actions">
          ${tracks.length ? `<button class="pill-btn accent-pill" id="btn-smart-pl-play"><i class="fa-solid fa-play" aria-hidden="true"></i> Reproducir</button>` : ""}
          ${tracks.length ? `<button class="pill-btn ghost-pill" id="btn-smart-pl-save"><i class="fa-solid fa-floppy-disk" aria-hidden="true"></i> Guardar como Playlist</button>` : ""}
        </div>
      </div>
    </div>
    ${
      tracks.length
        ? `<div class="track-list">${tracks.map((t, i) => renderTrackRow(t, i, "smartPl")).join("")}</div>`
        : `<div class="empty-state"><p>Todavía no hay suficientes pistas aquí. Sigue escuchando música y esta lista se llenará sola.</p></div>`
    }
  `;
  const playBtn = $("#btn-smart-pl-play", container);
  if (playBtn) playBtn.onclick = () => playTrack(tracks[0], tracks, { sourceLabel: sp.name });
  const saveBtn = $("#btn-smart-pl-save", container);
  if (saveBtn) {
    saveBtn.onclick = async () => {
      saveBtn.disabled = true;
      try {
        const created = await API.createPlaylist(sp.name, sp.subtitle || "Playlist Inteligente DSoundPro");
        await API.addTracksBatch(created.playlist.id, tracks.slice(0, 300));
        await refreshSidebarAndMeta();
        showToast(`✓ "${sp.name}" guardada en Tus Playlists (${Math.min(tracks.length, 300)})`);
      } catch (err) {
        showToast(`Error guardando: ${err.message}`);
      } finally {
        saveBtn.disabled = false;
      }
    };
  }
}

// --- LIKED SONGS VIEW ---
async function renderLikedView(container) {
  await refreshSidebarAndMeta();
  state.likedTracks.forEach(registerTrack);

  const drawLikes = () => {
    const shown = applyCollectionFilterSort(state.likedTracks, "likes");
    state._tempLists = { likes: shown };
    container.innerHTML = `
      <div class="view-hero" style="background:linear-gradient(135deg, rgba(79,70,229,0.55), rgba(147,51,234,0.35), rgba(18,18,22,0.95))">
        <div class="view-hero-art liked-art">
          <svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54z"/></svg>
        </div>
        <div class="view-hero-meta">
          <span class="hero-kicker">COLECCIÓN PRIVADA</span>
          <h1 class="hero-title">Tus Me Gusta</h1>
          <p class="hero-desc">${state.likedTracks.length} canciones favoritas listas para reproducir o descargar en MP3.</p>
          <div class="hero-actions">
            <button class="pill-btn accent-pill" id="btn-play-likes">▶ Reproducir</button>
            <button class="pill-btn ghost-pill" id="btn-shuffle-likes">🔀 Aleatorio</button>
            ${state.likedTracks.length ? `<button class="pill-btn ghost-pill" id="btn-dl-all-likes"><i class="fa-solid fa-download" aria-hidden="true"></i> Descargar todas (MP3)</button>` : ""}
          </div>
        </div>
      </div>
      ${state.likedTracks.length ? renderCollectionToolbar("likes") : ""}
      ${
        shown.length
          ? `<div class="track-list" id="likes-track-list"></div>`
          : `<div class="empty-state"><p>${state.likedTracks.length ? "Ninguna canción coincide con tu filtro." : "Marca canciones con ♥ y aparecerán aquí al instante."}</p></div>`
      }
    `;

    if (shown.length) {
      renderProgressiveTrackList($("#likes-track-list", container), shown, "likes");
    }
    bindCollectionToolbar(container, "likes", drawLikes);
    $("#btn-play-likes", container).onclick = () => {
      if (shown.length) playTrack(shown[0], shown, { sourceLabel: "Tus Me Gusta" });
    };
    $("#btn-shuffle-likes", container).onclick = () => {
      if (shown.length) {
        state.shuffle = true;
        updateTransportUI();
        const idx = Math.floor(Math.random() * shown.length);
        playTrack(shown[idx], shown, { sourceLabel: "Tus Me Gusta" });
      }
    };
    const dlAll = $("#btn-dl-all-likes", container);
    if (dlAll) dlAll.onclick = () => downloadBatch(shown);
  };

  drawLikes();
}

// --- PLAYLIST DETAIL VIEW ---
async function renderPlaylistView(container, playlistId) {
  let pl;
  try {
    const res = await API.getPlaylist(playlistId);
    pl = res.playlist;
  } catch (err) {
    navigate("library");
    return;
  }

  const tracks = pl.tracks || [];
  tracks.forEach(registerTrack);
  state._activePlaylistName = pl.name;

  const drawPlaylist = () => {
    const cfg = state.collectionFilter.playlist || { q: "", sort: "default" };
    const isDefaultOrder = !cfg.q.trim() && cfg.sort === "default";
    const shown = applyCollectionFilterSort(tracks, "playlist");
    state._tempLists = { playlist: shown };

    container.innerHTML = `
      <div class="view-hero" style="background:linear-gradient(135deg, rgba(var(--accent-rgb),0.3), rgba(18,18,22,0.94))">
        <div class="view-hero-art" style="background:${safeGradient(pl.cover_gradient)}">
          ${pl.cover_url ? `<img src="${esc(pl.cover_url)}" alt="" />` : `<span style="font-size:4rem">♫</span>`}
        </div>
        <div class="view-hero-meta">
          <span class="hero-kicker">PLAYLIST</span>
          <h1 class="hero-title">${esc(pl.name)}</h1>
          <p class="hero-desc">${esc(pl.description || "Tu playlist personalizada en DSoundPro")} • ${tracks.length} canciones</p>
          <div class="hero-actions">
            <button class="pill-btn accent-pill" id="btn-pl-play"><i class="fa-solid fa-play" aria-hidden="true"></i> Reproducir</button>
            <button class="pill-btn ghost-pill ${pl.auto_offline ? "offline-on" : ""}" id="btn-pl-offline" title="Descarga automáticamente cualquier canción en esta playlist">
              <i class="fa-solid ${pl.auto_offline ? "fa-circle-check" : "fa-download"}" aria-hidden="true"></i>
              <span>${pl.auto_offline ? "Disponible sin conexión" : "Sincronizar offline"}</span>
            </button>
            ${tracks.length ? `<button class="pill-btn ghost-pill" id="btn-pl-dl-all"><i class="fa-solid fa-download" aria-hidden="true"></i> Descargar (MP3)</button>` : ""}
            ${tracks.length ? `<button class="pill-btn ghost-pill ${state.batchSelect.active && state.batchSelect.scope === "playlist" && state.batchSelect.playlistId === pl.id ? "offline-on" : ""}" id="btn-pl-batch-toggle"><i class="fa-solid fa-list-check" aria-hidden="true"></i> ${state.batchSelect.active && state.batchSelect.scope === "playlist" && state.batchSelect.playlistId === pl.id ? "Listo" : "Seleccionar"}</button>` : ""}
            <button class="pill-btn ghost-pill" id="btn-pl-edit"><i class="fa-solid fa-pen" aria-hidden="true"></i> Editar</button>
            <button class="pill-btn danger-pill" id="btn-pl-delete">Eliminar</button>
          </div>
        </div>
      </div>
      ${tracks.length ? renderCollectionToolbar("playlist") : ""}
      ${
        shown.length
          ? `<div class="track-list" id="playlist-track-list"></div>`
          : `<div class="empty-state">
               <p>${tracks.length ? "Ninguna canción coincide con tu filtro." : "Esta playlist aún está vacía. Busca canciones y pulsa <strong>⋯ → Añadir a playlist</strong>."}</p>
               ${tracks.length ? "" : `<button class="pill-btn accent-pill" onclick="navigate('search')">Buscar música</button>`}
             </div>`
      }
      <div id="pl-batch-bar-host"></div>
    `;

    const isPlBatch = Boolean(
      state.batchSelect.active && state.batchSelect.scope === "playlist" && state.batchSelect.playlistId === pl.id
    );
    if (shown.length) {
      renderProgressiveTrackList($("#playlist-track-list", container), shown, "playlist", {
        playlistId: pl.id,
        playlistLen: isDefaultOrder && !isPlBatch ? shown.length : 0,
        batchMode: isPlBatch,
      });
    }
    if (isPlBatch) {
      renderBatchActionBar($("#pl-batch-bar-host", container), shown, {
        scope: "playlist",
        playlistId: pl.id,
        onRefresh: () => renderPlaylistView(container, pl.id),
      });
    }
    bindCollectionToolbar(container, "playlist", drawPlaylist);
    const batchBtn = $("#btn-pl-batch-toggle", container);
    if (batchBtn) {
      batchBtn.onclick = () => {
        if (isPlBatch) {
          state.batchSelect = { active: false, scope: "", playlistId: "", ids: new Set() };
        } else {
          state.batchSelect = { active: true, scope: "playlist", playlistId: pl.id, ids: new Set() };
        }
        drawPlaylist();
      };
    }
    $("#btn-pl-play", container).onclick = () => {
      if (shown.length) playTrack(shown[0], shown, { sourceLabel: pl.name });
    };
    const dlBtn = $("#btn-pl-dl-all", container);
    if (dlBtn) dlBtn.onclick = () => downloadBatch(shown);

    const offBtn = $("#btn-pl-offline", container);
    if (offBtn) {
      offBtn.onclick = async () => {
        const nextVal = !Boolean(pl.auto_offline);
        triggerHaptic("confirm");
        try {
          const res = await API.setPlaylistAutoOffline(pl.id, nextVal);
          pl.auto_offline = Boolean(res?.playlist?.auto_offline);
          drawPlaylist();
          await refreshSidebarAndMeta();
          if (pl.auto_offline) {
            const q = Number(res?.queued_downloads || 0);
            if (q > 0) maybeStartDownloadPolling();
            showToast(q > 0 ? `Offline activado: descargando ${q} pista(s)...` : "Playlist disponible sin conexión");
          } else {
            showToast("Sincronización offline automática desactivada");
          }
        } catch (err) {
          showToast(`Error: ${err.message}`);
        }
      };
    }

    $("#btn-pl-edit", container).onclick = () => openEditPlaylistModal(pl);
    $("#btn-pl-delete", container).onclick = async () => {
      const ok = await openConfirmModal({
        title: "Eliminar playlist",
        message: `¿Eliminar la playlist "${pl.name}"? Esta acción no borra tus archivos descargados.`,
        confirmLabel: "Eliminar",
        danger: true,
      });
      if (!ok) return;
      await API.deletePlaylist(pl.id);
      showToast("Playlist eliminada");
      await refreshSidebarAndMeta();
      navigate("library");
    };
  };

  drawPlaylist();
}

// --- ARTIST & ALBUM DETAIL VIEWS ---
async function renderArtistView(container, artistRef) {
  if (!artistRef || (!artistRef.id && !artistRef.name)) {
    navigate("home");
    return;
  }
  container.innerHTML = renderSkeletonMarkup("collection");
  try {
    const data = await API.getArtist({ id: artistRef.id || "", name: artistRef.name || "" });
    const artist = data.artist || { name: artistRef.name || "Artista" };
    const topTracks = data.top_tracks || [];
    const albums = data.albums || [];
    const related = data.related_artists || [];
    topTracks.forEach(registerTrack);
    state._tempLists = { artistTop: topTracks };

    container.innerHTML = `
      <div class="view-hero" style="background:linear-gradient(135deg, rgba(var(--accent-rgb),0.36), rgba(18,18,22,0.95))">
        <div class="view-hero-art round">
          <img src="${esc(artist.picture_url || FALLBACK_COVER)}" alt="${esc(artist.name)}" />
        </div>
        <div class="view-hero-meta">
          <span class="hero-kicker">ARTISTA</span>
          <h1 class="hero-title">${esc(artist.name)}</h1>
          <p class="hero-desc">${esc(fmtFans(artist.fans))}</p>
          <div class="hero-actions">
            ${topTracks.length ? `<button class="pill-btn accent-pill" id="btn-art-play">▶ Reproducir</button>` : ""}
            ${topTracks.length ? `<button class="pill-btn ghost-pill" id="btn-art-radio"><i class="fa-solid fa-radio" aria-hidden="true"></i> Radio del artista</button>` : ""}
          </div>
        </div>
      </div>

      ${
        topTracks.length
          ? `<section class="section-block">
               <h2 class="section-title" style="margin-bottom:10px">Populares</h2>
               <div class="track-list">${topTracks.map((t, i) => renderTrackRow(t, i, "artistTop")).join("")}</div>
             </section>`
          : ""
      }

      ${
        albums.length
          ? `<section class="section-block">
               <h2 class="section-title" style="margin-bottom:12px">Álbumes y EPs</h2>
               <div class="cards-grid">
                 ${albums
                   .map(
                     (al) => `
                   <div class="media-card" data-open-album="${esc(al.id)}">
                     <div class="media-card-art">
                       <img src="${esc(al.cover_url || FALLBACK_COVER)}" alt="${esc(al.title)}" loading="lazy" />
                       <span class="floating-play"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.14v14l11-7-11-7z"/></svg></span>
                     </div>
                     <div class="media-card-title">${esc(al.title)}</div>
                     <div class="media-card-sub">${esc((al.release_date || "").slice(0, 4) || al.record_type || "Álbum")}</div>
                   </div>`
                   )
                   .join("")}
               </div>
             </section>`
          : ""
      }

      ${
        related.length
          ? `<section class="section-block">
               <h2 class="section-title" style="margin-bottom:12px">Artistas similares</h2>
               <div class="cards-grid">
                 ${related
                   .map(
                     (r) => `
                   <div class="media-card" data-open-artist-name="${esc(r.name)}" data-open-artist-id="${esc(r.id || "")}">
                     <div class="media-card-art round">
                       <img src="${esc(r.picture_url || FALLBACK_COVER)}" alt="${esc(r.name)}" loading="lazy" />
                     </div>
                     <div class="media-card-title">${esc(r.name)}</div>
                     <div class="media-card-sub">${esc(fmtFans(r.fans))}</div>
                   </div>`
                   )
                   .join("")}
               </div>
             </section>`
          : ""
      }
    `;

    const playBtn = $("#btn-art-play", container);
    if (playBtn) playBtn.onclick = () => playTrack(topTracks[0], topTracks, { sourceLabel: artist.name });
    const radioBtn = $("#btn-art-radio", container);
    if (radioBtn) {
      radioBtn.onclick = () => {
        playTrack(topTracks[0], null, { startRadio: true, forceRadio: true, radioMode: "artist" });
        showToast(`📻 Iniciando radio de ${artist.name}`);
      };
    }
  } catch (err) {
    renderErrorCard(container, "No se pudo cargar el artista", err.message, () =>
      renderArtistView(container, artistRef)
    );
  }
}

async function renderAlbumView(container, albumId) {
  if (!albumId) {
    navigate("home");
    return;
  }
  container.innerHTML = renderSkeletonMarkup("collection");
  try {
    const data = await API.getAlbum(albumId);
    const al = data.album || {};
    const tracks = data.tracks || [];
    tracks.forEach(registerTrack);
    state._tempLists = { album: tracks };

    container.innerHTML = `
      <div class="view-hero" style="background:linear-gradient(135deg, rgba(var(--accent-rgb),0.32), rgba(18,18,22,0.95))">
        <div class="view-hero-art">
          <img src="${esc(al.cover_url || FALLBACK_COVER)}" alt="${esc(al.title || "")}" />
        </div>
        <div class="view-hero-meta">
          <span class="hero-kicker">ÁLBUM</span>
          <h1 class="hero-title">${esc(al.title || "Álbum")}</h1>
          <p class="hero-desc">
            <span class="artist-link" data-open-artist-name="${esc(al.artist || "")}" data-open-artist-id="${esc(al.artist_id || "")}">${esc(al.artist || "")}</span>
            ${al.release_date ? ` • ${esc(al.release_date.slice(0, 4))}` : ""} • ${tracks.length} canciones
          </p>
          <div class="hero-actions">
            ${tracks.length ? `<button class="pill-btn accent-pill" id="btn-alb-play">▶ Reproducir Álbum</button>` : ""}
            ${tracks.length ? `<button class="pill-btn ghost-pill" id="btn-alb-dl"><i class="fa-solid fa-download" aria-hidden="true"></i> Descargar Todo</button>` : ""}
          </div>
        </div>
      </div>
      ${
        tracks.length
          ? `<div class="track-list">${tracks.map((t, i) => renderTrackRow(t, i, "album")).join("")}</div>`
          : `<div class="empty-state"><p>No encontramos pistas para este álbum.</p></div>`
      }
    `;

    const playBtn = $("#btn-alb-play", container);
    if (playBtn) playBtn.onclick = () => playTrack(tracks[0], tracks, { sourceLabel: al.title || "Álbum" });
    const dlBtn = $("#btn-alb-dl", container);
    if (dlBtn) dlBtn.onclick = () => downloadBatch(tracks);
  } catch (err) {
    renderErrorCard(container, "No se pudo cargar el álbum", err.message, () =>
      renderAlbumView(container, albumId)
    );
  }
}

function renderDownloadJobsMarkup(activeJobs) {
  if (!activeJobs || !activeJobs.length) return "";
  return `
    <div class="jobs-list">
      ${activeJobs
        .map(
          (j) => `
        <div class="job-card ${j.status === "error" ? "error" : ""}">
          <img class="track-thumb" src="${esc(j.cover_url || FALLBACK_COVER)}" alt="" />
          <div class="job-info">
            <div class="track-row-title">${esc(j.title)} — <span style="color:var(--text-secondary)">${esc(j.artist)}</span></div>
            <div style="font-size:0.76rem;color:var(--text-secondary);margin-top:2px">${esc(j.message)} (${j.progress}%)</div>
            <div class="job-progress-bar"><div class="job-progress-fill" style="width:${j.progress}%"></div></div>
          </div>
          ${
            j.status === "error"
              ? `<div class="job-actions">
                   <button class="icon-btn" data-retry-job="${esc(j.track_id)}" title="Reintentar descarga"><i class="fa-solid fa-rotate-right" aria-hidden="true"></i></button>
                   <button class="icon-btn" data-dismiss-job="${esc(j.track_id)}" title="Descartar aviso"><i class="fa-solid fa-xmark" aria-hidden="true"></i></button>
                 </div>`
              : ""
          }
        </div>`
        )
        .join("")}
    </div>`;
}

// --- DOWNLOADS VIEW (Universal Offline MP3/M4A Manager) ---
async function renderDownloadsView(container) {
  const res = await API.getDownloads();
  state.downloadedTracks = res.tracks || [];
  state.downloadedIds = new Set(state.downloadedTracks.map((t) => t.id));
  state.downloadJobs = res.jobs || [];
  state.downloadedTracks.forEach(registerTrack);
  state._tempLists = { downloads: state.downloadedTracks };
  updateDownloadBadge();

  const activeJobs = state.downloadJobs.filter((j) =>
    ["queued", "downloading", "converting", "tagging", "error"].includes(j.status)
  );

  const drawDownloads = () => {
    const shown = applyCollectionFilterSort(state.downloadedTracks, "downloads");
    state._tempLists = { downloads: shown };
    const dlTab = state.downloadsTab || "songs";
    const isDlBatch = Boolean(state.batchSelect.active && state.batchSelect.scope === "downloads" && dlTab === "songs");

    // Build offline Artist and Album groupings cleanly in memory
    const artistGroupsMap = new Map();
    const albumGroupsMap = new Map();
    for (const tr of shown) {
      const aName = (tr.artist || "Artista desconocido").trim();
      const aKey = aName.toLowerCase();
      if (!artistGroupsMap.has(aKey)) artistGroupsMap.set(aKey, { name: aName, tracks: [], coverTrack: tr });
      artistGroupsMap.get(aKey).tracks.push(tr);

      const alName = (tr.album || "Sin álbum").trim();
      const alKey = `${alName.toLowerCase()}::${aKey}`;
      if (!albumGroupsMap.has(alKey)) albumGroupsMap.set(alKey, { name: alName, artist: aName, tracks: [], coverTrack: tr });
      albumGroupsMap.get(alKey).tracks.push(tr);
    }
    const artistGroups = [...artistGroupsMap.values()].sort((a, b) => b.tracks.length - a.tracks.length || a.name.localeCompare(b.name));
    const albumGroups = [...albumGroupsMap.values()].sort((a, b) => b.tracks.length - a.tracks.length || a.name.localeCompare(b.name));

    let dlBodyHtml = "";
    if (!shown.length) {
      dlBodyHtml = `<div class="empty-state">
        <p>${state.downloadedTracks.length ? "Ninguna pista coincide con tu filtro." : "Todavía no has descargado canciones. Pulsa <strong>⬇</strong> en cualquier canción o usa <strong>Escanear Música Local</strong>."}</p>
        ${state.downloadedTracks.length ? "" : `<button class="pill-btn accent-pill" onclick="navigate('search')">Buscar canciones para descargar</button>`}
      </div>`;
    } else if (dlTab === "artists") {
      dlBodyHtml = `<div class="cards-grid">
        ${artistGroups
          .map(
            (g, gIdx) => `
          <div class="media-card" data-play-dl-artist="${gIdx}">
            <div class="media-card-art" style="border-radius:50%">
              <img ${trackCoverImgAttrs(g.coverTrack)} alt="${esc(g.name)}" loading="lazy" />
              <span class="floating-play"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.14v14l11-7-11-7z"/></svg></span>
            </div>
            <div class="media-card-title" style="text-align:center">${esc(g.name)}</div>
            <div class="media-card-sub" style="text-align:center">${g.tracks.length} canción(es) offline</div>
          </div>`
          )
          .join("")}
      </div>`;
    } else if (dlTab === "albums") {
      dlBodyHtml = `<div class="cards-grid">
        ${albumGroups
          .map(
            (g, gIdx) => `
          <div class="media-card" data-play-dl-album="${gIdx}">
            <div class="media-card-art">
              <img ${trackCoverImgAttrs(g.coverTrack)} alt="${esc(g.name)}" loading="lazy" />
              <span class="floating-play"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.14v14l11-7-11-7z"/></svg></span>
            </div>
            <div class="media-card-title">${esc(g.name)}</div>
            <div class="media-card-sub">${esc(g.artist)} • ${g.tracks.length} pista(s)</div>
          </div>`
          )
          .join("")}
      </div>`;
    } else {
      dlBodyHtml = `<div class="track-list" id="downloads-track-list"></div><div id="dl-batch-bar-host"></div>`;
    }

    container.innerHTML = `
      <div class="view-hero" style="background:linear-gradient(135deg, rgba(var(--accent-rgb),0.34), rgba(var(--accent-bright-rgb),0.14), rgba(18,18,22,0.95))">
        <div class="view-hero-art" style="background:linear-gradient(135deg,var(--accent),var(--accent-deep))">
          <svg viewBox="0 0 24 24" fill="none" stroke="var(--accent-contrast)" stroke-width="2.2"><path d="M12 3v12m0 0l-4.5-4.5M12 15l4.5-4.5M4 19h16" stroke-linecap="round" stroke-linejoin="round"/></svg>
        </div>
        <div class="view-hero-meta">
          <span class="hero-kicker">DESCARGAS UNIVERSALES • SIN DRM</span>
          <h1 class="hero-title">Descargas &amp; Música Local</h1>
          <p class="hero-desc">Archivos estándar MP3/M4A con portada y metadatos ID3 incrustados. Úsalos en VLC, celulares, USB de auto o cualquier reproductor.</p>
          <div class="hero-actions">
            ${shown.length ? `<button class="pill-btn accent-pill" id="btn-dl-play-all">▶ Reproducir Offline</button>` : ""}
            <button class="pill-btn ghost-pill" id="btn-dl-scan-device"><i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i> Escanear Música Local</button>
            <button class="pill-btn ghost-pill" id="btn-dl-local-folders"><i class="fa-solid fa-folder-tree" aria-hidden="true"></i> Elegir carpetas</button>
            <button class="pill-btn ghost-pill" id="btn-dl-upload"><i class="fa-solid fa-arrow-up-from-bracket" aria-hidden="true"></i> Importar MP3 / WAV</button>
            ${shown.length && dlTab === "songs" ? `<button class="pill-btn ghost-pill ${isDlBatch ? "offline-on" : ""}" id="btn-dl-batch-toggle"><i class="fa-solid fa-list-check" aria-hidden="true"></i> ${isDlBatch ? "Listo" : "Seleccionar"}</button>` : ""}
            <button class="pill-btn ghost-pill" id="btn-dl-open-folder"><i class="fa-solid fa-folder-open" aria-hidden="true"></i> Carpeta</button>
          </div>
        </div>
      </div>

      <div class="dl-settings-bar">
        <div class="dl-setting-group">
          <strong>Formato universal:</strong>
          <select id="sel-dl-format" class="styled-select">
            <option value="mp3" ${state.settings.download_format === "mp3" ? "selected" : ""}>MP3 (100% compatible con todo)</option>
            <option value="m4a" ${state.settings.download_format === "m4a" ? "selected" : ""}>M4A AAC (Apple / Alta eficiencia)</option>
          </select>
          <select id="sel-dl-bitrate" class="styled-select">
            <option value="320" ${state.settings.download_bitrate === "320" ? "selected" : ""}>320 kbps (Calidad Estudio)</option>
            <option value="192" ${state.settings.download_bitrate === "192" ? "selected" : ""}>192 kbps (Equilibrado)</option>
            <option value="128" ${state.settings.download_bitrate === "128" ? "selected" : ""}>128 kbps (Ligero)</option>
          </select>
        </div>
        <div style="font-size:0.76rem;color:var(--text-muted)">
          Carpeta: <code>${esc(res.downloads_dir || "downloads/")}</code>
        </div>
      </div>

      <div id="dl-jobs-section">${renderDownloadJobsMarkup(activeJobs)}</div>

      ${
        state.downloadedTracks.length
          ? `<div class="sub-tabs" style="margin-bottom:12px">
               <button class="sub-tab ${dlTab === "songs" ? "active" : ""}" data-dl-tab="songs">Canciones (${shown.length})</button>
               <button class="sub-tab ${dlTab === "artists" ? "active" : ""}" data-dl-tab="artists">Artistas (${artistGroups.length})</button>
               <button class="sub-tab ${dlTab === "albums" ? "active" : ""}" data-dl-tab="albums">Álbumes (${albumGroups.length})</button>
             </div>
             ${renderCollectionToolbar("downloads")}`
          : ""
      }
      ${dlBodyHtml}
    `;

    $$("[data-dl-tab]", container).forEach((b) => {
      b.onclick = () => {
        state.downloadsTab = b.dataset.dlTab;
        if (state.downloadsTab !== "songs" && state.batchSelect.scope === "downloads") {
          state.batchSelect = { active: false, scope: "", playlistId: "", ids: new Set() };
        }
        drawDownloads();
      };
    });
    $$("[data-play-dl-artist]", container).forEach((card) => {
      card.onclick = () => {
        const g = artistGroups[Number(card.dataset.playDlArtist)];
        if (g && g.tracks.length) playTrack(g.tracks[0], g.tracks, { sourceLabel: `${g.name} (Offline)` });
      };
    });
    $$("[data-play-dl-album]", container).forEach((card) => {
      card.onclick = () => {
        const g = albumGroups[Number(card.dataset.playDlAlbum)];
        if (g && g.tracks.length) playTrack(g.tracks[0], g.tracks, { sourceLabel: `${g.name} (Offline)` });
      };
    });

    if (shown.length && dlTab === "songs") {
      renderProgressiveTrackList($("#downloads-track-list", container), shown, "downloads", {
        isDownloadsView: true,
        batchMode: isDlBatch,
      });
      if (isDlBatch) {
        renderBatchActionBar($("#dl-batch-bar-host", container), shown, {
          scope: "downloads",
          onRefresh: () => renderDownloadsView(container),
        });
      }
    }
    const dlBatchBtn = $("#btn-dl-batch-toggle", container);
    if (dlBatchBtn) {
      dlBatchBtn.onclick = () => {
        if (isDlBatch) {
          state.batchSelect = { active: false, scope: "", playlistId: "", ids: new Set() };
        } else {
          state.batchSelect = { active: true, scope: "downloads", playlistId: "", ids: new Set() };
        }
        drawDownloads();
      };
    }
    bindCollectionToolbar(container, "downloads", drawDownloads);
    const playAll = $("#btn-dl-play-all", container);
    if (playAll) {
      playAll.onclick = () => playTrack(shown[0], shown, { sourceLabel: "Descargas Offline" });
    }
    const foldersBtn = $("#btn-dl-local-folders", container);
    if (foldersBtn) {
      foldersBtn.onclick = () => openLocalFoldersModal(container);
    }
    const scanBtn = $("#btn-dl-scan-device", container);
    if (scanBtn) {
      scanBtn.onclick = async () => {
        scanBtn.disabled = true;
        scanBtn.textContent = "Escaneando...";
        try {
          const r = await API.scanDeviceMusic();
          const prunedMsg = r.pruned_count ? `, ${r.pruned_count} filtrada(s)` : "";
          showToast(`✓ Escaneo listo: ${r.scanned_count || 0} nueva(s)${prunedMsg} (${r.total_local || 0} en total)`);
          await refreshSidebarAndMeta();
          await renderDownloadsView(container);
        } catch (err) {
          scanBtn.disabled = false;
          scanBtn.innerHTML = `<i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i> Escanear Música Local`;
          showToast(`No se pudo escanear: ${err.message}`);
        }
      };
    }
    $("#btn-dl-open-folder", container).onclick = async () => {
      const r = await API.openDownloadsFolder();
      showToast(r.opened ? "Carpeta de descargas abierta" : `Ruta: ${r.path}`);
    };
    $("#btn-dl-upload", container).onclick = () => $("#local-file-input").click();

    $("#sel-dl-format", container).onchange = async (e) => {
      state.settings.download_format = e.target.value;
      await API.saveSettings({ download_format: e.target.value });
      showToast(`Formato de descarga: ${e.target.value.toUpperCase()}`);
    };
    $("#sel-dl-bitrate", container).onchange = async (e) => {
      state.settings.download_bitrate = e.target.value;
      await API.saveSettings({ download_bitrate: e.target.value });
      showToast(`Calidad de descarga: ${e.target.value} kbps`);
    };
  };

  drawDownloads();
}

// --- SETTINGS, PROFILES, TASTE LEARNING & BACKUP VIEW ---
async function renderSettingsView(container) {
  const currentTheme = state.settings.theme_color || DEFAULT_THEME_ID;
  const autoplayOn = state.settings.autoplay_radio !== false;
  const crossfadeOn = Boolean(state.settings.crossfade);
  const normalizeOn = Boolean(state.settings.normalize_volume);
  const censorshipOn = Boolean(state.settings.censorship_filter);
  const dynamicAmbient = Boolean(state.settings.dynamic_ambient);
  const radioModes = [
    { id: "mix", label: "Mix (Equilibrado)" },
    { id: "discover", label: "Descubrir" },
    { id: "artist", label: "Más del artista" },
  ];

  // Fetch fresh taste summary + profiles + diagnostics + audio output devices
  const [tasteRes, profRes, diagRes, audioOutRes] = await Promise.all([
    API.getTasteSummary().catch(() => ({ top_artists: [], stats: {} })),
    API.getProfiles().catch(() => ({ active_id: state.activeProfileId, profiles: state.profiles })),
    API.getDiagnostics(false).catch(() => null),
    audioEngine
      .listAudioOutputs()
      .catch(() => ({ mode: "unsupported", activeId: "default", devices: [{ id: "default", label: "Predeterminado del sistema" }], needsPermission: false })),
  ]);
  const audioOutCaps = audioEngine.getAudioOutputCapabilities();
  const audioOutputs = audioOutRes?.devices || [{ id: "default", label: "Predeterminado del sistema" }];
  const activeOutputId = audioOutRes?.activeId || state.settings.audio_output_id || "default";
  const audioOutSubText =
    audioOutCaps.mode === "android"
      ? "Cambia entre altavoz del teléfono, auriculares con cable, USB o Bluetooth."
      : audioOutCaps.mode === "web"
        ? "Elige por qué altavoz, auriculares, monitor HDMI o Bluetooth suena DSoundPro en tu PC."
        : "Tu navegador móvil restringe el cambio directo; usa el panel de volumen del sistema o la app APK de Android.";
  state.tasteSummary = tasteRes;
  state.profiles = profRes.profiles || state.profiles;
  state.activeProfileId = profRes.active_id || state.activeProfileId;
  updateTopbarProfileUI();

  const topArtists = tasteRes.top_artists || [];
  const stats = tasteRes.stats || {};
  const activeProf = getActiveProfileObj();

  const activeSettingsTab = state.settingsTab || "appearance";
  const settingsTabs = [
    { id: "appearance", label: "Apariencia", icon: "fa-palette" },
    { id: "audio", label: "Audio", icon: "fa-sliders" },
    { id: "profiles", label: "Perfiles y Sync", icon: "fa-user" },
    { id: "system", label: "Sistema", icon: "fa-wave-square" },
  ];

  container.innerHTML = `
    <div class="greeting-header">
      <div>
        <h1 class="greeting-title">Configuración</h1>
        <p class="greeting-sub">Personaliza colores, audio, perfiles privados y diagnóstico.</p>
      </div>
    </div>

    <div class="settings-tabs-bar" role="tablist" aria-label="Secciones de configuración">
      ${settingsTabs
        .map(
          (tab) => `
        <button class="settings-tab-btn ${activeSettingsTab === tab.id ? "active" : ""}" data-settings-tab="${tab.id}" role="tab" aria-selected="${activeSettingsTab === tab.id}">
          <i class="fa-solid ${tab.icon}" aria-hidden="true"></i>
          <span>${tab.label}</span>
        </button>`
        )
        .join("")}
    </div>

    <div class="settings-layout">
      <section class="settings-card ${activeSettingsTab === "appearance" ? "" : "settings-panel-hidden"}" data-settings-panel="appearance">
        <div class="settings-card-head">
          <h2>Apariencia y Color de Acento</h2>
          <p>Elige el color principal de botones, controles, visualizador y resplandor ambiental.</p>
        </div>

        <div class="theme-cards-grid">
          ${THEME_PALETTES.map(
            (t) => `
            <button
              class="theme-card ${currentTheme === t.id ? "active" : ""}"
              data-pick-theme="${esc(t.id)}"
              style="--swatch-main:${t.accent};--swatch-bright:${t.bright};--swatch-deep:${t.deep}"
            >
              <div class="theme-swatch-row">
                <span class="theme-swatch"></span>
                <span class="theme-check">✓</span>
              </div>
              <div>
                <div class="theme-name">${esc(t.name)}</div>
                <div class="theme-tag">${esc(t.tag)}</div>
              </div>
            </button>`
          ).join("")}
        </div>

        <div class="settings-row" style="margin-top:16px">
          <div class="settings-row-meta">
            <div class="settings-row-title">Brillo ambiental dinámico por canción</div>
            <div class="settings-row-sub">Si está desactivado, el resplandor superior mantiene siempre tu color de tema elegido.</div>
          </div>
          <button class="autoplay-switch ${dynamicAmbient ? "on" : ""}" id="btn-set-dynamic-ambient" role="switch" aria-checked="${dynamicAmbient}">
            <span class="autoplay-knob"></span>
          </button>
        </div>
      </section>

      <section class="settings-card ${activeSettingsTab === "profiles" ? "" : "settings-panel-hidden"}" data-settings-panel="profiles">
        <div class="settings-card-head" style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">
          <div>
            <h2>Perfiles Locales y Algoritmo de Gustos</h2>
            <p>Cada perfil guarda sus propios gustos, playlists, Me Gusta, historial y color de tema (100% privados en tu dispositivo).</p>
          </div>
          <button class="pill-btn accent-pill" id="btn-set-new-profile">+ Nuevo Perfil</button>
        </div>

        <div class="profiles-grid">
          ${state.profiles
            .map((p) => {
              const isAct = p.id === state.activeProfileId;
              const initial = (p.name || "P").trim().charAt(0).toUpperCase() || "P";
              return `
                <div class="profile-card ${isAct ? "active" : ""}" data-switch-profile="${esc(p.id)}">
                  <div class="profile-card-avatar" style="background:${safeHexColor(p.avatar_color)}">${esc(initial)}</div>
                  <div class="profile-card-meta">
                    <div class="profile-card-name">${esc(p.name)}</div>
                    <div class="profile-card-sub">${isAct ? "Activo ahora" : "Tocar para cambiar"}</div>
                  </div>
                  ${
                    p.id !== "default"
                      ? `<button class="icon-btn-sm" data-del-profile="${esc(p.id)}" title="Eliminar perfil">&times;</button>`
                      : ""
                  }
                </div>`;
            })
            .join("")}
        </div>

        <div class="taste-summary-box">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px;flex-wrap:wrap">
            <strong style="font-size:0.86rem">Perfil musical aprendido de "${esc(activeProf.name)}"</strong>
            <button class="section-link" id="btn-reset-taste">Reiniciar algoritmo de gustos</button>
          </div>
          <div class="taste-stats-row">
            <span>Me Gusta: <strong>${stats.likes_count || 0}</strong></span>
            <span>Reproducciones: <strong>${stats.total_plays || 0}</strong></span>
            <span>Escuchas completas: <strong>${stats.completes || 0}</strong></span>
            <span>Skips evitados: <strong>${stats.skips || 0}</strong></span>
          </div>
          ${
            topArtists.length
              ? `<div class="taste-chips">${topArtists
                  .map((a) => `<span class="taste-chip">${esc(a.artist_name)}</span>`)
                  .join("")}</div>`
              : `<p style="font-size:0.78rem;color:var(--text-muted)">Aún estamos conociendo tus gustos. Escucha canciones completas o dale ♥ y verás aquí tus artistas favoritos.</p>`
          }
        </div>

        <div class="settings-row" style="margin-top:14px">
          <div class="settings-row-meta">
            <div class="settings-row-title">Respaldo y Sincronización (PC ↔ Android)</div>
            <div class="settings-row-sub">Sincroniza por Wi-Fi con 1 clic o exporta tus gustos, Me Gusta, playlists y tema en <code>.json</code>.</div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <button class="pill-btn accent-pill" id="btn-wifi-sync"><i class="fa-solid fa-arrows-rotate" aria-hidden="true"></i> Sincronizar por Wi-Fi</button>
            <button class="pill-btn ghost-pill" id="btn-export-profile"><i class="fa-solid fa-download" aria-hidden="true"></i> Exportar (.json)</button>
            <button class="pill-btn ghost-pill" id="btn-import-profile"><i class="fa-solid fa-upload" aria-hidden="true"></i> Importar (.json)</button>
          </div>
        </div>
      </section>

      <section class="settings-card ${activeSettingsTab === "audio" ? "" : "settings-panel-hidden"}" data-settings-panel="audio">
        <div class="settings-card-head">
          <h2>Reproducción y Radio "A continuación"</h2>
          <p>Controla la salida de audio, el ecualizador y cómo se construye tu lista automática.</p>
        </div>

        <div class="settings-row settings-row-stack">
          <div class="settings-row-meta">
            <div class="settings-row-title"><i class="fa-solid fa-headphones" aria-hidden="true"></i> Salida de audio</div>
            <div class="settings-row-sub" id="audio-output-sub">${esc(audioOutSubText)}</div>
          </div>
          <div class="audio-output-controls">
            <select id="set-audio-output" class="styled-select audio-output-select" ${audioOutCaps.canSetSink ? "" : "disabled"} aria-label="Salida de audio">
              ${audioOutputs
                .map(
                  (d) =>
                    `<option value="${esc(d.id)}" ${d.id === activeOutputId ? "selected" : ""}>${esc(d.label)}</option>`
                )
                .join("")}
            </select>
            ${
              audioOutCaps.mode === "android"
                ? `<button class="pill-btn ghost-pill" id="btn-audio-output-picker" title="Abrir selector nativo de salida de Android"><i class="fa-solid fa-sliders" aria-hidden="true"></i> Sistema</button>`
                : audioOutCaps.canSetSink
                  ? `<button class="pill-btn ghost-pill" id="btn-audio-output-picker" title="Detectar o elegir dispositivo de salida de audio"><i class="fa-solid fa-headphones" aria-hidden="true"></i> ${audioOutCaps.canSelectOutput ? "Elegir" : "Detectar"}</button>`
                  : ""
            }
            ${
              audioOutCaps.canSetSink
                ? `<button class="pill-btn ghost-pill audio-output-icon-btn" id="btn-audio-output-refresh" title="Actualizar lista de dispositivos" aria-label="Actualizar dispositivos de audio"><i class="fa-solid fa-arrows-rotate" aria-hidden="true"></i></button>`
                : ""
            }
          </div>
        </div>

        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Reproducción automática (Radio)</div>
            <div class="settings-row-sub">Genera canciones afines automáticamente y rellena la cola sin fin.</div>
          </div>
          <button class="autoplay-switch ${autoplayOn ? "on" : ""}" id="btn-set-autoplay" role="switch" aria-checked="${autoplayOn}">
            <span class="autoplay-knob"></span>
          </button>
        </div>

        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Crossfade (Doble deck sin silencio)</div>
            <div class="settings-row-sub">Solapa suavemente el final de una canción con el inicio de la siguiente.</div>
          </div>
          <button class="autoplay-switch ${crossfadeOn ? "on" : ""}" id="btn-set-crossfade" role="switch" aria-checked="${crossfadeOn}">
            <span class="autoplay-knob"></span>
          </button>
        </div>

        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Normalizar volumen (Compresor)</div>
            <div class="settings-row-sub">Equilibra el volumen entre canciones fuertes y suaves para evitar sobresaltos.</div>
          </div>
          <button class="autoplay-switch ${normalizeOn ? "on" : ""}" id="btn-set-normalize" role="switch" aria-checked="${normalizeOn}">
            <span class="autoplay-knob"></span>
          </button>
        </div>

        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Censura de canciones (Versión Clean)</div>
            <div class="settings-row-sub">Apagado por defecto (reproduce la versión original sin censura). Actívalo para preferir versiones censuradas / Radio Edit.</div>
          </div>
          <button class="autoplay-switch ${censorshipOn ? "on" : ""}" id="btn-set-censorship" role="switch" aria-checked="${censorshipOn}">
            <span class="autoplay-knob"></span>
          </button>
        </div>

        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Estilo predeterminado de Radio</div>
            <div class="settings-row-sub">Define qué tanto priorizar descubrimiento o canciones del mismo artista.</div>
          </div>
          <div class="preset-chips" style="margin:0">
            ${radioModes
              .map(
                (m) =>
                  `<button class="preset-chip ${state.radio.mode === m.id ? "active" : ""}" data-set-radio-mode="${m.id}">${m.label}</button>`
              )
              .join("")}
          </div>
        </div>

        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Ecualizador de 5 bandas y temporizador</div>
            <div class="settings-row-sub">Preset activo: <strong>${esc(audioEngine.eqPreset)}</strong> • Velocidad: <strong>${audioEngine.playbackRate}x</strong></div>
          </div>
          <button class="pill-btn ghost-pill" id="btn-set-open-eq">Abrir EQ &amp; Audio</button>
        </div>
      </section>

      <section class="settings-card ${activeSettingsTab === "audio" ? "" : "settings-panel-hidden"}" data-settings-panel="audio">
        <div class="settings-card-head">
          <h2>Descargas Universales (Sin DRM)</h2>
          <p>Formato y calidad predeterminados al guardar canciones en tu dispositivo.</p>
        </div>

        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Formato de audio</div>
            <div class="settings-row-sub">MP3 ofrece máxima compatibilidad; M4A AAC ocupa menos espacio.</div>
          </div>
          <select id="set-dl-format" class="styled-select">
            <option value="mp3" ${state.settings.download_format === "mp3" ? "selected" : ""}>MP3 (Universal)</option>
            <option value="m4a" ${state.settings.download_format === "m4a" ? "selected" : ""}>M4A AAC</option>
          </select>
        </div>

        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Calidad de descarga</div>
            <div class="settings-row-sub">Bitrate objetivo para la conversión de audio.</div>
          </div>
          <select id="set-dl-bitrate" class="styled-select">
            <option value="320" ${state.settings.download_bitrate === "320" ? "selected" : ""}>320 kbps (Estudio)</option>
            <option value="192" ${state.settings.download_bitrate === "192" ? "selected" : ""}>192 kbps (Equilibrado)</option>
            <option value="128" ${state.settings.download_bitrate === "128" ? "selected" : ""}>128 kbps (Ligero)</option>
          </select>
        </div>

        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Caché inteligente de audio (LRU)</div>
            <div class="settings-row-sub">Guarda automáticamente las pistas reproducidas para ahorrar datos y evitar cortes sin señal.</div>
          </div>
          <select id="set-audio-cache-mb" class="styled-select">
            <option value="0" ${Number(state.settings.audio_cache_mb ?? 300) === 0 ? "selected" : ""}>Desactivado</option>
            <option value="150" ${Number(state.settings.audio_cache_mb ?? 300) === 150 ? "selected" : ""}>150 MB</option>
            <option value="300" ${Number(state.settings.audio_cache_mb ?? 300) === 300 ? "selected" : ""}>300 MB (Recomendado)</option>
            <option value="500" ${Number(state.settings.audio_cache_mb ?? 300) === 500 ? "selected" : ""}>500 MB</option>
            <option value="1000" ${Number(state.settings.audio_cache_mb ?? 300) === 1000 ? "selected" : ""}>1 GB</option>
          </select>
        </div>
      </section>

      <section class="settings-card ${activeSettingsTab === "system" ? "" : "settings-panel-hidden"}" data-settings-panel="system">
        <div class="settings-card-head">
          <h2>Estado del Motor (Diagnóstico)</h2>
          <p>Salud del motor de audio, descargas y caché offline de letras y audio.</p>
        </div>
        <div class="taste-stats-row" style="margin-bottom:12px">
          <span>Versión: <strong>${esc(diagRes?.version || "V11.12.26")}</strong></span>
          <span>Plataforma: <strong>${esc(diagRes?.platform || "Local")}</strong></span>
          <span>yt-dlp: <strong>${esc(diagRes?.yt_dlp_version || "—")}</strong></span>
          <span>Descargas locales: <strong>${diagRes?.downloads_count ?? state.downloadedTracks.length}</strong></span>
          <span>Letras offline: <strong>${diagRes?.lyrics_cached_count ?? 0}</strong></span>
          <span id="diag-cache-stat">Caché audio: <strong>${diagRes?.audio_cache_mb_used ?? 0} MB (${diagRes?.audio_cache_count ?? 0})</strong></span>
        </div>
        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Limpiar caché temporal de audio</div>
            <div class="settings-row-sub">Libera espacio sin borrar tus descargas MP3 ni playlists.</div>
          </div>
          <button class="pill-btn ghost-pill" id="btn-clear-audio-cache"><i class="fa-solid fa-trash" aria-hidden="true"></i> Limpiar caché</button>
        </div>
        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Comprobar conectividad del catálogo</div>
            <div class="settings-row-sub" id="diag-probe-status">Verifica acceso en vivo al catálogo HD y motor de streaming.</div>
          </div>
          <button class="pill-btn ghost-pill" id="btn-diag-probe"><i class="fa-solid fa-wave-square" aria-hidden="true"></i> Probar conexión</button>
        </div>
        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Actualizar motor yt-dlp automáticamente</div>
            <div class="settings-row-sub">Comprueba PyPI cada 24 h en segundo plano, verifica SHA-256 y aplica parches sin reinstalar la app.</div>
          </div>
          <label class="switch">
            <input type="checkbox" id="set-auto-update-ytdlp" ${state.settings.auto_update_ytdlp !== false ? "checked" : ""} />
            <span class="slider"></span>
          </label>
        </div>
        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Motor de extracción (yt-dlp)</div>
            <div class="settings-row-sub" id="diag-ytdlp-status">Descarga y recarga yt-dlp en caliente con verificación SHA-256 y rollback automático.</div>
          </div>
          <div class="settings-inline-actions" style="display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end">
            <button class="pill-btn ghost-pill" id="btn-check-ytdlp"><i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i> Comprobar</button>
            <button class="pill-btn accent-pill" id="btn-update-ytdlp"><i class="fa-solid fa-cloud-arrow-down" aria-hidden="true"></i> Actualizar ahora</button>
            <button class="pill-btn ghost-pill" id="btn-rollback-ytdlp" hidden><i class="fa-solid fa-rotate-left" aria-hidden="true"></i> Restaurar</button>
          </div>
        </div>
      </section>

      <section class="settings-card ${activeSettingsTab === "system" ? "" : "settings-panel-hidden"}" data-settings-panel="system">
        <div class="settings-card-head">
          <h2>Telemetría y Reporte de Errores</h2>
          <p>Envía errores técnicos anónimos a tu servidor GlitchTip para detectar patrones de fallos y mejorar DSoundPro. Nunca se envían archivos locales, rutas personales, tokens ni tu historial musical.</p>
        </div>
        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Enviar reportes anónimos de errores</div>
            <div class="settings-row-sub">Canal actual: <strong>${esc((state.settings.telemetry_channel || "beta").toUpperCase())}</strong> • Estado: <strong id="telemetry-status-label">${state.settings.telemetry_enabled ? "Activada" : "Desactivada"}</strong></div>
          </div>
          <button class="autoplay-switch ${state.settings.telemetry_enabled ? "on" : ""}" id="btn-set-telemetry-enabled" role="switch" aria-checked="${Boolean(state.settings.telemetry_enabled)}">
            <span class="autoplay-knob"></span>
          </button>
        </div>
        <div class="settings-row" style="flex-direction:column;align-items:stretch;gap:8px">
          <div class="settings-row-meta">
            <div class="settings-row-title">Servidor de Telemetría (DSN GlitchTip / Sentry)</div>
            <div class="settings-row-sub">URL DSN obtenida en tu proyecto GlitchTip (ej. <code>https://&lt;clave&gt;@telemetry.tudominio.com/1</code>).</div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <input type="url" id="set-telemetry-dsn" class="styled-select" style="flex:1;min-width:220px" value="${esc(state.settings.telemetry_dsn || "")}" placeholder="https://<public_key>@telemetry.tudominio.com/1" />
            <button class="pill-btn accent-pill" id="btn-save-telemetry-dsn">Guardar DSN</button>
          </div>
        </div>
        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Verificar conexión con GlitchTip</div>
            <div class="settings-row-sub" id="telemetry-test-status">Envía un evento de prueba controlado para confirmar que tu servidor recibe telemetría.</div>
          </div>
          <button class="pill-btn ghost-pill" id="btn-telemetry-test"><i class="fa-solid fa-satellite-dish" aria-hidden="true"></i> Probar telemetría</button>
        </div>
        <div class="settings-row">
          <div class="settings-row-meta">
            <div class="settings-row-title">Reportar un problema o bug</div>
            <div class="settings-row-sub">Envía una descripción del fallo adjuntando diagnóstico técnico anónimo y últimas acciones.</div>
          </div>
          <button class="pill-btn ghost-pill" id="btn-open-bug-report"><i class="fa-solid fa-bug" aria-hidden="true"></i> Reportar bug</button>
        </div>
      </section>
    </div>
  `;

  $$("[data-settings-tab]", container).forEach((tabBtn) => {
    tabBtn.onclick = () => {
      const targetTab = tabBtn.dataset.settingsTab;
      state.settingsTab = targetTab;
      triggerHaptic("tick");
      $$("[data-settings-tab]", container).forEach((b) => {
        const isAct = b.dataset.settingsTab === targetTab;
        b.classList.toggle("active", isAct);
        b.setAttribute("aria-selected", String(isAct));
      });
      $$("[data-settings-panel]", container).forEach((panel) => {
        const show = panel.dataset.settingsPanel === targetTab;
        panel.classList.toggle("settings-panel-hidden", !show);
        if (show) triggerTabAnimation(panel, "subtab-enter");
      });
    };
  });

  $$("[data-pick-theme]", container).forEach((btn) => {
    btn.onclick = () => {
      const id = btn.dataset.pickTheme;
      state.settings.theme_color = id;
      const theme = applyThemeColor(id);
      $$("[data-pick-theme]", container).forEach((b) => {
        const active = b.dataset.pickTheme === id;
        b.classList.toggle("active", active);
        const check = b.querySelector(".theme-swatch-check");
        if (check) check.textContent = active ? "✓" : "";
      });
      showToast(`Tema aplicado: ${theme.name}`);
      API.saveSettings({ theme_color: id }).catch(() => {});
    };
  });

  $("#btn-set-new-profile", container).onclick = openCreateProfileModal;

  $$("[data-switch-profile]", container).forEach((card) => {
    card.onclick = async (e) => {
      if (e.target.closest("[data-del-profile]")) return;
      const pid = card.dataset.switchProfile;
      if (pid === state.activeProfileId) return;
      await performProfileSwitch(pid);
    };
  });

  $$("[data-del-profile]", container).forEach((btn) => {
    btn.onclick = async (e) => {
      e.stopPropagation();
      const pid = btn.dataset.delProfile;
      const target = state.profiles.find((p) => p.id === pid);
      const ok = await openConfirmModal({
        title: "Eliminar perfil",
        message: `¿Eliminar el perfil "${target?.name || pid}" y sus gustos/playlists privadas?`,
        confirmLabel: "Eliminar perfil",
        danger: true,
      });
      if (!ok) return;
      await API.deleteProfile(pid);
      showToast("Perfil eliminado");
      await syncAllAppData();
    };
  });

  $("#btn-reset-taste", container).onclick = async () => {
    const ok = await openConfirmModal({
      title: "Reiniciar gustos",
      message: "¿Reiniciar el algoritmo de gustos de este perfil? Tus playlists y descargas se conservan.",
      confirmLabel: "Reiniciar",
      danger: true,
    });
    if (!ok) return;
    await API.resetTaste();
    state.forYouData = null;
    showToast("Algoritmo de gustos reiniciado");
    await renderSettingsView(container);
  };

  $("#btn-export-profile", container).onclick = () => {
    const a = document.createElement("a");
    a.href = "/api/profiles/export";
    a.download = "";
    document.body.appendChild(a);
    a.click();
    a.remove();
    showToast("Exportando perfil (.json)...");
  };

  $("#btn-wifi-sync", container).onclick = openWifiSyncModal;
  $("#btn-import-profile", container).onclick = () => $("#profile-import-input").click();

  const syncSwitchEl = (sel, isOn) => {
    triggerHaptic("tick");
    const el = $(sel, container);
    if (!el) return;
    el.classList.toggle("on", Boolean(isOn));
    el.setAttribute("aria-checked", String(Boolean(isOn)));
  };

  $("#btn-set-dynamic-ambient", container).onclick = () => {
    const nextVal = !Boolean(state.settings.dynamic_ambient);
    state.settings.dynamic_ambient = nextVal;
    setAmbientFromTrack(state.currentTrack);
    syncSwitchEl("#btn-set-dynamic-ambient", nextVal);
    showToast(nextVal ? "Brillo dinámico por canción activado" : "Brillo sincronizado con tu color de tema");
    API.saveSettings({ dynamic_ambient: nextVal }).catch(() => {});
  };

  $("#btn-set-autoplay", container).onclick = () => {
    const nextVal = !(state.settings.autoplay_radio !== false);
    state.settings.autoplay_radio = nextVal;
    syncSwitchEl("#btn-set-autoplay", nextVal);
    renderRightPanelIfOpen();
    renderFsExtraIfOpen();
    showToast(nextVal ? "Radio automática activada" : "Radio automática desactivada");
    API.saveSettings({ autoplay_radio: nextVal }).catch(() => {});
  };

  $("#btn-set-crossfade", container).onclick = () => {
    const nextVal = !Boolean(state.settings.crossfade);
    state.settings.crossfade = nextVal;
    audioEngine.setCrossfade(nextVal);
    syncSwitchEl("#btn-set-crossfade", nextVal);
    showToast(nextVal ? "Crossfade doble deck activado" : "Crossfade desactivado");
    API.saveSettings({ crossfade: nextVal }).catch(() => {});
  };

  $("#btn-set-normalize", container).onclick = () => {
    const nextVal = !Boolean(state.settings.normalize_volume);
    state.settings.normalize_volume = nextVal;
    audioEngine.ensureGraph();
    audioEngine.setNormalizeVolume(nextVal);
    syncSwitchEl("#btn-set-normalize", nextVal);
    showToast(nextVal ? "Normalización de volumen activada" : "Normalización de volumen desactivada");
    API.saveSettings({ normalize_volume: nextVal }).catch(() => {});
  };

  $("#btn-set-censorship", container).onclick = () => {
    const nextVal = !Boolean(state.settings.censorship_filter);
    state.settings.censorship_filter = nextVal;
    syncSwitchEl("#btn-set-censorship", nextVal);
    showToast(nextVal ? "Censura activada: se priorizarán versiones Clean" : "Censura desactivada: reproducción sin censura");
    API.saveSettings({ censorship_filter: nextVal }).catch(() => {});
  };

  // --- Audio Output Device Switching (PC & Android) ---
  const outputSelectEl = $("#set-audio-output", container);
  const refreshAudioOutputList = async (silent = true) => {
    if (!outputSelectEl || !container.isConnected) return;
    try {
      const fresh = await audioEngine.listAudioOutputs();
      const devs = fresh.devices || [{ id: "default", label: "Predeterminado del sistema" }];
      const curId = fresh.activeId || state.settings.audio_output_id || "default";
      outputSelectEl.innerHTML = devs
        .map((d) => `<option value="${esc(d.id)}" ${d.id === curId ? "selected" : ""}>${esc(d.label)}</option>`)
        .join("");
      if (!silent) {
        showToast(`Dispositivos de audio actualizados (${devs.length})`);
      }
    } catch (_) {}
  };

  if (typeof state._unsubAudioOutputs === "function") {
    state._unsubAudioOutputs();
    state._unsubAudioOutputs = null;
  }
  if (outputSelectEl && audioOutCaps.canSetSink) {
    state._unsubAudioOutputs = audioEngine.onAudioOutputsChanged(() => refreshAudioOutputList(true));
    outputSelectEl.onchange = async () => {
      const targetId = outputSelectEl.value || "default";
      const targetLabel = outputSelectEl.options[outputSelectEl.selectedIndex]?.text || "";
      const res = await audioEngine.setAudioOutput(targetId, targetLabel, { fromUser: true });
      if (res && res.ok) {
        triggerHaptic("tick");
        state.settings.audio_output_id = res.id || targetId;
        state.settings.audio_output_label = res.label || targetLabel;
        API.saveSettings({
          audio_output_id: state.settings.audio_output_id,
          audio_output_label: state.settings.audio_output_label,
        }).catch(() => {});
        const extra = res.suggestSystemPicker
          ? ' (usa "Sistema" para elegir entre varios dispositivos externos)'
          : "";
        showToast(`Salida de audio: ${state.settings.audio_output_label}${extra}`);
      } else {
        showToast(res?.error || "No se pudo cambiar la salida de audio");
        await refreshAudioOutputList(true);
      }
    };
  }

  const outputPickerBtn = $("#btn-audio-output-picker", container);
  if (outputPickerBtn) {
    outputPickerBtn.onclick = async () => {
      triggerHaptic("tap");
      const res = await audioEngine.pickAudioOutput();
      if (res && res.openedSystemPicker) {
        showToast("Abriendo selector de salida de audio del teléfono...");
        setTimeout(() => refreshAudioOutputList(true), 1200);
        return;
      }
      if (res && res.ok && res.unlockedList) {
        await refreshAudioOutputList(true);
        const count = (res.devices || []).length;
        showToast(
          count > 1
            ? `Se detectaron ${count} salidas de audio. Elige una en la lista.`
            : "No se detectaron salidas adicionales en este equipo."
        );
        return;
      }
      if (res && res.ok && res.id) {
        state.settings.audio_output_id = res.id;
        state.settings.audio_output_label = res.label || "";
        API.saveSettings({
          audio_output_id: state.settings.audio_output_id,
          audio_output_label: state.settings.audio_output_label,
        }).catch(() => {});
        await refreshAudioOutputList(true);
        showToast(`Salida de audio: ${res.label || "Seleccionada"}`);
        return;
      }
      if (res && !res.cancelled) {
        showToast(res.error || "No se pudo abrir el selector de salida de audio");
      }
    };
  }

  const outputRefreshBtn = $("#btn-audio-output-refresh", container);
  if (outputRefreshBtn) {
    outputRefreshBtn.onclick = () => {
      triggerHaptic("tick");
      refreshAudioOutputList(false);
    };
  }

  const cacheSel = $("#set-audio-cache-mb", container);
  if (cacheSel) {
    cacheSel.onchange = () => {
      const val = Number(cacheSel.value);
      state.settings.audio_cache_mb = val;
      API.saveSettings({ audio_cache_mb: val }).catch(() => {});
      showToast(val > 0 ? `Caché de audio ajustado a ${val} MB` : "Caché de audio desactivado");
    };
  }

  const clrCacheBtn = $("#btn-clear-audio-cache", container);
  if (clrCacheBtn) {
    clrCacheBtn.onclick = async () => {
      try {
        const res = await API.clearAudioCache();
        const stEl = $("#diag-cache-stat", container);
        if (stEl) stEl.innerHTML = `Caché audio: <strong>${res.mb ?? 0} MB (${res.count ?? 0})</strong>`;
        showToast(`Caché limpiado (${res.removed || 0} archivo(s))`);
      } catch (err) {
        showToast(`Error: ${err.message}`);
      }
    };
  }

  const probeBtn = $("#btn-diag-probe", container);
  if (probeBtn) {
    probeBtn.onclick = async () => {
      probeBtn.disabled = true;
      probeBtn.textContent = "Probando...";
      const statusEl = $("#diag-probe-status", container);
      try {
        const res = await API.getDiagnostics(true);
        const ok = Boolean(res?.probe?.catalog_ok);
        if (statusEl) {
          statusEl.textContent = ok
            ? `✓ Conexión estable (yt-dlp ${res.yt_dlp_version}, catálogo HTTP ${res.probe.status_code})`
            : `⚠ Catálogo inaccesible: ${res?.probe?.error || "Sin respuesta"}`;
        }
        showToast(ok ? "✓ Motor y catálogo funcionando correctamente" : "Sin conexión con el catálogo");
      } catch (err) {
        if (statusEl) statusEl.textContent = `Error: ${err.message}`;
      } finally {
        probeBtn.disabled = false;
        probeBtn.innerHTML = `<i class="fa-solid fa-wave-square" aria-hidden="true"></i> Probar conexión`;
      }
    };
  }

  const telToggleBtn = $("#btn-set-telemetry-enabled", container);
  if (telToggleBtn) {
    telToggleBtn.onclick = async () => {
      const nextVal = !Boolean(state.settings.telemetry_enabled);
      state.settings.telemetry_enabled = nextVal;
      state.settings.telemetry_notice_seen = true;
      if (window.DSoundTelemetry) window.DSoundTelemetry.setEnabled(nextVal);
      syncSwitchEl("#btn-set-telemetry-enabled", nextVal);
      const lbl = $("#telemetry-status-label", container);
      if (lbl) lbl.textContent = nextVal ? "Activada" : "Desactivada";
      try {
        await API.saveSettings({ telemetry_enabled: nextVal, telemetry_notice_seen: true });
        showToast(nextVal ? "Telemetría anónima activada" : "Telemetría desactivada");
      } catch (err) {
        showToast(`Error guardando telemetría: ${err.message}`);
      }
    };
  }

  const saveDsnBtn = $("#btn-save-telemetry-dsn", container);
  if (saveDsnBtn) {
    saveDsnBtn.onclick = async () => {
      const dsnInput = $("#set-telemetry-dsn", container);
      const val = (dsnInput?.value || "").trim();
      if (val && !/^https?:\/\/.+/i.test(val)) {
        showToast("El DSN debe empezar con https:// o http://");
        return;
      }
      saveDsnBtn.disabled = true;
      try {
        const res = await API.saveSettings({ telemetry_dsn: val });
        state.settings.telemetry_dsn = res?.settings?.telemetry_dsn ?? val;
        showToast(val ? "DSN de telemetría guardado" : "DSN de telemetría limpiado");
      } catch (err) {
        showToast(`Error guardando DSN: ${err.message}`);
      } finally {
        saveDsnBtn.disabled = false;
      }
    };
  }

  const autoYtEl = $("#set-auto-update-ytdlp", container);
  if (autoYtEl) {
    autoYtEl.onchange = () => {
      const enabled = Boolean(autoYtEl.checked);
      state.settings.auto_update_ytdlp = enabled;
      API.saveSettings({ auto_update_ytdlp: enabled }).catch(() => {});
      showToast(enabled ? "Auto-actualización de yt-dlp activada" : "Auto-actualización de yt-dlp desactivada");
    };
  }

  const ytCheckBtn = $("#btn-check-ytdlp", container);
  const ytUpdateBtn = $("#btn-update-ytdlp", container);
  const ytRollbackBtn = $("#btn-rollback-ytdlp", container);
  const ytStatusEl = $("#diag-ytdlp-status", container);

  const syncYtdlpButtons = (info) => {
    if (ytRollbackBtn) ytRollbackBtn.hidden = !Boolean(info && info.override_active);
    if (info && info.current) {
      const cardVer = $("#diag-ytdlp-ver", container);
      if (cardVer) cardVer.textContent = info.current;
    }
  };

  // Silently fetch override status so "Restaurar" appears if an override is active
  API.checkYtdlpUpdate()
    .then((r) => {
      syncYtdlpButtons(r);
      if (ytStatusEl && !r.error) {
        const tag = r.override_active ? " • actualizado en app" : " • versión incluida";
        ytStatusEl.textContent = r.update_available
          ? `Nueva versión disponible: ${r.latest} (actual: ${r.current}${tag})`
          : `✓ Al día con yt-dlp ${r.current}${tag}`;
      }
    })
    .catch(() => {});

  if (ytCheckBtn) {
    ytCheckBtn.onclick = async () => {
      ytCheckBtn.disabled = true;
      ytCheckBtn.textContent = "Consultando...";
      try {
        const r = await API.checkYtdlpUpdate();
        syncYtdlpButtons(r);
        const tag = r.override_active ? " (actualizado en app)" : " (incluido)";
        const msg = r.error
          ? `No se pudo comprobar (${r.error})`
          : r.update_available
            ? `Nueva versión disponible: ${r.latest} (actual: ${r.current}${tag})`
            : `✓ Estás al día con yt-dlp ${r.current}${tag}`;
        if (ytStatusEl) ytStatusEl.textContent = msg;
        showToast(msg);
      } catch (err) {
        if (ytStatusEl) ytStatusEl.textContent = `No se pudo comprobar: ${err.message}`;
      } finally {
        ytCheckBtn.disabled = false;
        ytCheckBtn.innerHTML = `<i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i> Comprobar`;
      }
    };
  }

  const telTestBtn = $("#btn-telemetry-test", container);
  if (telTestBtn) {
    telTestBtn.onclick = async () => {
      telTestBtn.disabled = true;
      telTestBtn.textContent = "Enviando...";
      const stEl = $("#telemetry-test-status", container);
      try {
        const res = await API.testTelemetry();
        if (res.ok) {
          if (stEl) stEl.textContent = `✓ Evento recibido por GlitchTip (ID: ${res.event_id}, plataforma: ${res.platform})`;
          showToast("✓ Evento de prueba enviado a GlitchTip");
        } else {
          if (stEl) stEl.textContent = `⚠ ${res.detail || "No se pudo enviar el evento"}`;
          showToast(res.detail || "No se pudo enviar el evento de prueba");
        }
      } catch (err) {
        if (stEl) stEl.textContent = `Error: ${err.message}`;
        showToast(`Error: ${err.message}`);
      } finally {
        telTestBtn.disabled = false;
        telTestBtn.innerHTML = `<i class="fa-solid fa-satellite-dish" aria-hidden="true"></i> Probar telemetría`;
      }
    };
  }

  if (ytUpdateBtn) {
    ytUpdateBtn.onclick = async () => {
      ytUpdateBtn.disabled = true;
      if (ytCheckBtn) ytCheckBtn.disabled = true;
      ytUpdateBtn.innerHTML = `<i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i> Actualizando...`;
      if (ytStatusEl) ytStatusEl.textContent = "Descargando paquete oficial de PyPI y verificando SHA-256...";
      try {
        const r = await API.updateYtdlp();
        syncYtdlpButtons(r);
        const msg = r.message || `yt-dlp listo (${r.current})`;
        if (ytStatusEl) ytStatusEl.textContent = msg;
        showToast(msg);
      } catch (err) {
        const msg = `Error actualizando yt-dlp: ${err.message}`;
        if (ytStatusEl) ytStatusEl.textContent = msg;
        showToast(msg);
      } finally {
        ytUpdateBtn.disabled = false;
        if (ytCheckBtn) ytCheckBtn.disabled = false;
        ytUpdateBtn.innerHTML = `<i class="fa-solid fa-cloud-arrow-down" aria-hidden="true"></i> Actualizar ahora`;
      }
    };
  }

  const bugBtn = $("#btn-open-bug-report", container);
  if (bugBtn) {
    bugBtn.onclick = () => openBugReportModal();
  }

  if (ytRollbackBtn) {
    ytRollbackBtn.onclick = async () => {
      ytRollbackBtn.disabled = true;
      try {
        const r = await API.rollbackYtdlp();
        syncYtdlpButtons(r);
        const msg = r.message || `Versión original restaurada (${r.current})`;
        if (ytStatusEl) ytStatusEl.textContent = msg;
        showToast(msg);
      } catch (err) {
        showToast(`Error restaurando yt-dlp: ${err.message}`);
      } finally {
        ytRollbackBtn.disabled = false;
      }
    };
  }

  $$("[data-set-radio-mode]", container).forEach((btn) => {
    btn.onclick = () => {
      state.radio.mode = btn.dataset.setRadioMode;
      $$("[data-set-radio-mode]", container).forEach((b) =>
        b.classList.toggle("active", b.dataset.setRadioMode === state.radio.mode)
      );
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      showToast(`Estilo de radio: ${btn.textContent}`);
    };
  });

  $("#btn-set-open-eq", container).onclick = () => {
    if (window.innerWidth <= 768) {
      state.fsOpen = true;
      $("#fullscreen-player").classList.add("open");
      $("#fullscreen-player").setAttribute("aria-hidden", "false");
      state.fsMode = "eq";
      $$(".fs-mode-btn").forEach((x) => x.classList.remove("active"));
      $("#btn-fs-menu")?.classList.add("active");
      $("#fs-stage-player").hidden = true;
      $("#fs-stage-extra").hidden = false;
      renderFsExtraIfOpen();
    } else {
      openRightPanel("studio");
    }
  };

  $("#set-dl-format", container).onchange = async (e) => {
    state.settings.download_format = e.target.value;
    await API.saveSettings({ download_format: e.target.value });
    showToast(`Formato de descarga: ${e.target.value.toUpperCase()}`);
  };

  $("#set-dl-bitrate", container).onchange = async (e) => {
    state.settings.download_bitrate = e.target.value;
    await API.saveSettings({ download_bitrate: e.target.value });
    showToast(`Calidad de descarga: ${e.target.value} kbps`);
  };
}

async function performProfileSwitch(profileId) {
  try {
    const res = await API.switchProfile(profileId);
    state.forYouData = null;
    state.radio.requestSeq += 1;
    showToast(`Perfil activo: ${res.active_profile?.name || "Perfil"}`);
    await syncAllAppData();
  } catch (err) {
    showToast(`No se pudo cambiar de perfil: ${err.message}`);
  }
}

function openCreateProfileModal() {
  const colors = ["#1e4fa3", "#1ed760", "#f9a8d4", "#9333ea", "#ff0033", "#06b6d4", "#f97316"];
  let pickedColor = colors[0];
  openModal(`
    <div class="modal-header">
      <h3>Nuevo Perfil Local</h3>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <p style="font-size:0.82rem;color:var(--text-secondary);margin-bottom:14px">
      Tendrá su propio algoritmo de gustos, Me Gusta, playlists y color de tema separados.
    </p>
    <form id="form-new-profile">
      <div class="form-field">
        <label>Nombre del perfil</label>
        <input type="text" id="prof-name-in" required placeholder="Ej. Invitado, Trabajo, Gym..." maxlength="40" />
      </div>
      <div class="form-field">
        <label>Color de avatar</label>
        <div class="avatar-color-picks">
          ${colors
            .map(
              (c, i) =>
                `<button type="button" class="avatar-color-dot ${i === 0 ? "active" : ""}" data-prof-color="${c}" style="background:${c}"></button>`
            )
            .join("")}
        </div>
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:18px">
        <button type="button" class="pill-btn ghost-pill" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="pill-btn accent-pill">Crear y activar</button>
      </div>
    </form>
  `);
  $("#prof-name-in").focus();
  $$("[data-prof-color]", $("#modal-card")).forEach((dot) => {
    dot.onclick = () => {
      pickedColor = dot.dataset.profColor;
      $$("[data-prof-color]", $("#modal-card")).forEach((d) => d.classList.toggle("active", d === dot));
    };
  });
  $("#form-new-profile").onsubmit = async (e) => {
    e.preventDefault();
    const name = $("#prof-name-in").value.trim();
    if (!name) return;
    await API.createProfile(name, pickedColor, true);
    closeModal();
    state.forYouData = null;
    showToast(`Perfil "${name}" creado y activado`);
    await syncAllAppData();
  };
}

function openProfileSwitcherModal() {
  openModal(`
    <div class="modal-header">
      <h3>Cambiar Perfil</h3>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <p style="font-size:0.8rem;color:var(--text-secondary);margin-bottom:12px">
      Cada perfil mantiene sus gustos, playlists y apariencia por separado.
    </p>
    <div style="display:flex;flex-direction:column;gap:8px;margin-bottom:14px">
      ${state.profiles
        .map((p) => {
          const isAct = p.id === state.activeProfileId;
          const initial = (p.name || "P").trim().charAt(0).toUpperCase() || "P";
          return `
            <button class="profile-card ${isAct ? "active" : ""}" data-modal-switch-prof="${esc(p.id)}" style="width:100%;text-align:left">
              <div class="profile-card-avatar" style="background:${safeHexColor(p.avatar_color)}">${esc(initial)}</div>
              <div class="profile-card-meta">
                <div class="profile-card-name">${esc(p.name)}</div>
                <div class="profile-card-sub">${isAct ? "Activo ahora" : "Cambiar a este perfil"}</div>
              </div>
            </button>`;
        })
        .join("")}
    </div>
    <div style="display:flex;gap:8px">
      <button class="pill-btn accent-pill" style="flex:1;justify-content:center" id="btn-modal-new-prof">+ Nuevo perfil</button>
      <button class="pill-btn ghost-pill" id="btn-modal-go-settings">Gestionar</button>
    </div>
  `);
  $$("[data-modal-switch-prof]", $("#modal-card")).forEach((btn) => {
    btn.onclick = async () => {
      const pid = btn.dataset.modalSwitchProf;
      closeModal();
      if (pid !== state.activeProfileId) {
        await performProfileSwitch(pid);
      }
    };
  });
  $("#btn-modal-new-prof").onclick = () => {
    closeModal();
    openCreateProfileModal();
  };
  $("#btn-modal-go-settings").onclick = () => {
    closeModal();
    navigate("settings");
  };
}

// --- REUSABLE TRACK ROW ---
function renderProgressiveTrackList(hostEl, tracks, listKey, extra = {}, batchSize = 50) {
  if (!hostEl) return;
  if (state._listObserver) {
    try {
      state._listObserver.disconnect();
    } catch (_) {}
    state._listObserver = null;
  }
  if (!Array.isArray(tracks) || !tracks.length) {
    hostEl.innerHTML = "";
    return;
  }
  if (tracks.length <= 60 || typeof IntersectionObserver === "undefined") {
    hostEl.innerHTML = tracks.map((t, i) => renderTrackRow(t, i, listKey, extra)).join("");
    return;
  }
  let rendered = Math.min(batchSize, tracks.length);
  hostEl.innerHTML = tracks.slice(0, rendered).map((t, i) => renderTrackRow(t, i, listKey, extra)).join("");

  const sentinel = document.createElement("div");
  sentinel.style.height = "8px";
  sentinel.setAttribute("aria-hidden", "true");
  hostEl.appendChild(sentinel);

  const observer = new IntersectionObserver(
    (entries) => {
      if (!entries.some((en) => en.isIntersecting) || !hostEl.isConnected) return;
      const nextEnd = Math.min(tracks.length, rendered + batchSize);
      if (nextEnd <= rendered) return;
      const html = tracks.slice(rendered, nextEnd).map((t, offset) => renderTrackRow(t, rendered + offset, listKey, extra)).join("");
      sentinel.insertAdjacentHTML("beforebegin", html);
      rendered = nextEnd;
      if (rendered >= tracks.length) {
        observer.disconnect();
        sentinel.remove();
        if (state._listObserver === observer) state._listObserver = null;
      }
    },
    { root: $("#main-content") || null, rootMargin: "260px" }
  );
  observer.observe(sentinel);
  state._listObserver = observer;
}

function renderBatchActionBar(hostEl, tracks, { scope, playlistId = "", onRefresh }) {
  if (!hostEl) return;
  const selIds = state.batchSelect.ids;
  const selectedTracks = tracks.filter((t) => selIds.has(t.id));
  const count = selectedTracks.length;
  hostEl.innerHTML = `
    <div class="batch-action-bar">
      <div class="batch-action-group">
        <strong style="font-size:0.86rem">${count} seleccionada(s)</strong>
        <button type="button" class="pill-btn ghost-pill" id="btn-batch-all" style="padding:5px 10px;font-size:0.76rem">${count === tracks.length ? "Deseleccionar" : "Todas"}</button>
      </div>
      <div class="batch-action-group">
        <button type="button" class="pill-btn ghost-pill" id="btn-batch-add-pl" ${count ? "" : "disabled"}><i class="fa-solid fa-plus" aria-hidden="true"></i> A playlist</button>
        ${scope === "playlist" ? `<button type="button" class="pill-btn ghost-pill" id="btn-batch-dl" ${count ? "" : "disabled"}><i class="fa-solid fa-download" aria-hidden="true"></i> Descargar</button>` : ""}
        <button type="button" class="pill-btn danger-pill" id="btn-batch-remove" ${count ? "" : "disabled"}><i class="fa-solid fa-trash" aria-hidden="true"></i> ${scope === "playlist" ? "Quitar" : "Eliminar"}</button>
      </div>
    </div>
  `;

  $("#btn-batch-all", hostEl).onclick = () => {
    if (count === tracks.length) selIds.clear();
    else tracks.forEach((t) => selIds.add(t.id));
    onRefresh();
  };

  $("#btn-batch-add-pl", hostEl).onclick = () => {
    if (!selectedTracks.length) return;
    openBatchAddToPlaylistModal(selectedTracks);
  };

  const dlBtn = $("#btn-batch-dl", hostEl);
  if (dlBtn) {
    dlBtn.onclick = () => {
      if (!selectedTracks.length) return;
      downloadBatch(selectedTracks);
      state.batchSelect = { active: false, scope: "", playlistId: "", ids: new Set() };
    };
  }

  $("#btn-batch-remove", hostEl).onclick = async () => {
    if (!selectedTracks.length) return;
    if (scope === "playlist" && playlistId) {
      const ok = await openConfirmModal({
        title: "Quitar canciones",
        message: `¿Quitar ${selectedTracks.length} canción(es) de esta playlist?`,
        confirmLabel: "Quitar",
        danger: true,
      });
      if (!ok) return;
      for (const tr of selectedTracks) {
        await API.removeTrackFromPlaylist(playlistId, tr.id).catch(() => {});
      }
      state.batchSelect = { active: false, scope: "", playlistId: "", ids: new Set() };
      await refreshSidebarAndMeta();
      showToast(`✓ ${selectedTracks.length} canción(es) quitada(s)`);
      onRefresh();
    } else if (scope === "downloads") {
      const ok = await openConfirmModal({
        title: "Eliminar archivos descargados",
        message: `¿Eliminar ${selectedTracks.length} archivo(s) de audio del disco?`,
        confirmLabel: "Eliminar",
        danger: true,
      });
      if (!ok) return;
      for (const tr of selectedTracks) {
        await API.deleteDownload(tr.id).catch(() => {});
        state.downloadedIds.delete(tr.id);
      }
      state.batchSelect = { active: false, scope: "", playlistId: "", ids: new Set() };
      await refreshSidebarAndMeta();
      showToast(`✓ ${selectedTracks.length} archivo(s) eliminado(s)`);
      onRefresh();
    }
  };
}

function openBatchAddToPlaylistModal(tracks) {
  openModal(`
    <div class="modal-header">
      <h3>Añadir ${tracks.length} canción(es) a Playlist</h3>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <div style="display:flex;flex-direction:column;gap:8px;max-height:55vh;overflow-y:auto">
      ${
        state.playlists.length
          ? state.playlists
              .map(
                (pl) => `
            <button type="button" class="ctx-item" data-batch-pick-pl="${esc(pl.id)}" style="width:100%;justify-content:space-between;padding:10px 12px;border-radius:10px;background:rgba(255,255,255,0.04)">
              <span><i class="fa-solid fa-music fa-fw" aria-hidden="true"></i> ${esc(pl.name)}</span>
              <span style="font-size:0.75rem;color:var(--text-muted)">${pl.track_count || 0}</span>
            </button>`
              )
              .join("")
          : `<p style="color:var(--text-secondary);font-size:0.84rem">Aún no tienes playlists. Crea una primero.</p>`
      }
    </div>
  `);
  $$("[data-batch-pick-pl]").forEach((btn) => {
    btn.onclick = async () => {
      const pid = btn.dataset.batchPickPl;
      btn.disabled = true;
      try {
        await API.addTracksBatch(pid, tracks);
        closeModal();
        state.batchSelect = { active: false, scope: "", playlistId: "", ids: new Set() };
        await refreshSidebarAndMeta();
        showToast(`✓ ${tracks.length} canción(es) añadida(s) a la playlist`);
        renderCurrentView();
      } catch (err) {
        btn.disabled = false;
        showToast(`Error: ${err.message}`);
      }
    };
  });
}

function renderTrackRow(track, idx, listKey, extra = {}) {
  const isCurrent = state.currentTrack && state.currentTrack.id === track.id;
  const isLiked = state.likedIds.has(track.id) || track.is_liked;
  const isLocal = track.is_downloaded || track.has_local_file || state.downloadedIds.has(track.id);
  const inBatch = Boolean(extra.batchMode);
  const isBatchChecked = inBatch && state.batchSelect.ids.has(track.id);
  const activeJob = state.downloadJobs.find(
    (j) => j.track_id === track.id && ["queued", "downloading", "converting", "tagging"].includes(j.status)
  );

  const numCell = inBatch
    ? `<input type="checkbox" class="batch-check-input" data-batch-check="${esc(track.id)}" ${isBatchChecked ? "checked" : ""} aria-label="Seleccionar ${esc(track.title)}" />`
    : isCurrent
    ? `<div class="eq-bars ${state.isPlaying ? "" : "paused"}"><span></span><span></span><span></span></div>`
    : `<span>${idx + 1}</span>`;

  const downloadBtn = isLocal
    ? `<button class="icon-btn active" data-save-file="${esc(track.id)}" title="Guardar archivo ${esc((track.file_format || "MP3").toUpperCase())} en este dispositivo para otros reproductores">
         <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M5 13l4 4L19 7" stroke-linecap="round" stroke-linejoin="round"/></svg>
       </button>`
    : activeJob
    ? `<button class="icon-btn active" title="${esc(activeJob.message)} (${activeJob.progress}%)"><div class="mini-spinner" style="border-top-color:var(--accent);border-color:rgba(255,255,255,0.2)"></div></button>`
    : `<button class="icon-btn" data-dl-track="${esc(track.id)}" title="Descargar MP3 con portada y metadatos">
         <i class="fa-solid fa-download" aria-hidden="true"></i>
       </button>`;

  const extraBtn = extra.isDownloadsView
    ? `<button class="icon-btn" data-save-file="${esc(track.id)}" title="Descargar archivo a este dispositivo (Celular / PC)">
         <i class="fa-solid fa-download" aria-hidden="true"></i>
       </button>
       <button class="icon-btn" data-del-dl="${esc(track.id)}" title="Eliminar descarga">
         <i class="fa-solid fa-trash" aria-hidden="true"></i>
       </button>`
    : extra.playlistId
    ? `<div class="reorder-btns">
         ${idx > 0 ? `<button class="reorder-btn" data-pl-move-up="${idx}" data-pl-id="${esc(extra.playlistId)}" title="Subir">↑</button>` : ""}
         ${idx + 1 < (extra.playlistLen || 0) ? `<button class="reorder-btn" data-pl-move-down="${idx}" data-pl-id="${esc(extra.playlistId)}" title="Bajar">↓</button>` : ""}
       </div>
       <button class="icon-btn" data-rm-pl-track="${esc(track.id)}" data-pl-id="${esc(extra.playlistId)}" title="Quitar de la playlist">&times;</button>`
    : "";

  const canDragPlaylist = Boolean(extra.playlistId && extra.playlistLen > 1 && !inBatch);
  return `
    <div class="track-row ${isCurrent ? "playing" : ""} ${isBatchChecked ? "batch-selected" : ""} ${canDragPlaylist ? "pl-draggable-row" : ""}" ${canDragPlaylist ? `draggable="true" data-pl-drag-idx="${idx}" data-pl-drag-id="${esc(extra.playlistId)}"` : ""} data-ctx-track="${esc(track.id)}" data-row-idx="${idx + 1}">
      <div class="track-num">${numCell}</div>
      <div class="track-row-main" data-play-track="${esc(track.id)}" data-list-key="${esc(listKey)}">
        <img class="track-thumb" ${trackCoverImgAttrs(track)} alt="" loading="lazy" />
        <div class="track-text">
          <div class="track-row-title">${esc(track.title)}</div>
          <div class="track-row-artist">
            ${isLocal ? `<span class="dl-pill">${esc(track.file_format || "MP3")} ${fmtBytes(track.file_size)}</span>` : ""}
            <span class="artist-link" data-open-artist-name="${esc(track.artist)}" data-open-artist-id="${esc(track.artist_id || "")}">${esc(track.artist)}</span>
          </div>
        </div>
      </div>
      <div class="track-album">${esc(track.album || "")}</div>
      <div class="track-actions">
        <button class="icon-btn ${isLiked ? "liked" : ""}" data-like-track="${esc(track.id)}" title="Me gusta">
          <i class="${isLiked ? "fa-solid" : "fa-regular"} fa-heart" aria-hidden="true"></i>
        </button>
        ${extra.isDownloadsView ? extraBtn : `${downloadBtn}${extraBtn}`}
        <button class="icon-btn" data-open-ctx="${esc(track.id)}" title="Más opciones">
          <i class="fa-solid fa-ellipsis" aria-hidden="true"></i>
        </button>
      </div>
      <div class="track-dur">${track.duration ? fmtTime(track.duration) : "—"}</div>
    </div>`;
}

// --------------------------------------------------------------------------
// Playback Engine, Queue Controller & Algorithmic "Up Next" Radio
// --------------------------------------------------------------------------

function evaluateSkipBeforeSwitch(nextTrackId) {
  const prev = state.currentTrack;
  if (!prev || prev.id === nextTrackId) return;
  if (state._playTracker.trackId === prev.id && state._playTracker.completedSent) return;
  const cur = audio.currentTime || 0;
  const dur = Number.isFinite(audio.duration) ? audio.duration : prev.duration || 0;
  if (cur >= 2.0 && cur <= 22.0 && (!dur || cur / dur < 0.3)) {
    API.sendTrackFeedback(prev, "skip").catch(() => {});
  }
}

async function playTrack(track, contextList = null, opts = {}) {
  if (!track) return;
  if (state.isOffline && !isTrackOfflineReady(track)) {
    showToast(`Sin conexión: "${track.title}" no está descargada`);
    return;
  }
  if (!opts.skipCheckBypass) {
    evaluateSkipBeforeSwitch(track.id);
  }
  registerTrack(track);

  let shouldTriggerRadio = false;
  const radioEnabled = state.settings.autoplay_radio !== false;

  if (opts.fromQueueJump) {
    // Queue index already points to the target track
  } else if (Array.isArray(contextList) && contextList.length) {
    state.queue = contextList.map((t) => cloneQueueTrack(registerTrack(t), "collection"));
    let foundIdx = state.queue.findIndex((t) => t.id === track.id);
    if (foundIdx < 0) {
      state.queue.unshift(cloneQueueTrack(track, "collection"));
      foundIdx = 0;
    } else if (state.shuffle && foundIdx > 0) {
      // Keep the selected track at index 0 so every other song in the playlist
      // stays available in "A continuación" when playing in shuffle mode.
      const [started] = state.queue.splice(foundIdx, 1);
      state.queue.unshift(started);
      foundIdx = 0;
    }
    state.queueIndex = foundIdx;
    state.queueSource = {
      type: "collection",
      label: opts.sourceLabel || "Lista de reproducción",
      seedTrack: null,
    };
    state.radio.loading = false;
    state.radio.refilling = false;
    state.radio.requestSeq += 1;
  } else {
    // Single-song selection (Search, Home, History, "Play now", "Start Radio")
    // Build fresh session anchored on this song + algorithmic "A continuación"
    state.queue = [cloneQueueTrack(track, "radio")];
    state.queueIndex = 0;
    state.queueSource = {
      type: "radio",
      label: `Radio de ${track.title}`,
      seedTrack: track,
    };
    state.radio.seedTrack = track;
    state.radio.reason = `Basado en ${track.artist} • ${track.title}`;
    if (opts.radioMode) state.radio.mode = opts.radioMode;
    shouldTriggerRadio = Boolean(radioEnabled || opts.forceRadio);
    if (!shouldTriggerRadio) {
      state.radio.loading = false;
      state.radio.refilling = false;
      state.radio.requestSeq += 1;
    }
  }

  const reqSeq = ++state._playSeq;
  state.currentTrack = state.queue[state.queueIndex] || track;
  state._playTracker = {
    trackId: state.currentTrack.id,
    completedSent: false,
    retried: false,
    prefetchedNextId: null,
    consecutiveErrors: state._playTracker.consecutiveErrors || 0,
    crossfadeFadingOut: false,
  };
  state.isBuffering = true;
  state.isPlaying = false;
  setAmbientFromTrack(state.currentTrack);
  updatePlayerMetaUI();
  updatePlayPauseUI();
  highlightPlayingRows();
  renderRightPanelIfOpen();
  renderFsExtraIfOpen();

  // Launch algorithmic "A continuación" in parallel without delaying playback
  if (shouldTriggerRadio) {
    loadRadioUpNext(track, { replaceRadio: true, mode: state.radio.mode });
  } else {
    maybeRefillRadioQueue();
  }

  try {
    await API.prepareTrack(state.currentTrack);
    if (reqSeq !== state._playSeq) return;
    if (audioEngine.needsWebAudioGraph()) audioEngine.ensureGraph();
    if (audioEngine.crossfade) audioEngine.fadeIn(1.2);
    else audioEngine.resetGain();
    const bust = opts.cacheBust ? `?v=${encodeURIComponent(opts.cacheBust)}` : "";
    audio.src = `/api/stream/${encodeURIComponent(state.currentTrack.id)}${bust}`;
    audio.playbackRate = audioEngine.playbackRate;
    const startAt = Number(opts.startAt) || 0;
    if (startAt > 0) {
      const seekOnce = () => {
        if (reqSeq === state._playSeq && Number.isFinite(audio.duration) && startAt < audio.duration - 1) {
          audio.currentTime = startAt;
        }
      };
      audio.addEventListener("loadedmetadata", seekOnce, { once: true });
    }
    await audio.play();
    if (reqSeq !== state._playSeq) return;
    state._pendingResumeTime = 0;
    savePlaybackSession(true);
    API.recordPlay(state.currentTrack).catch(() => {});
    loadLyricsForTrack(state.currentTrack);
    audioEngine.updateMediaSession(state.currentTrack, {
      play: () => audio.play().catch(() => {}),
      pause: () => audio.pause(),
      prev: playPrevious,
      next: playNext,
    });
  } catch (err) {
    if (reqSeq !== state._playSeq) return;
    const msg = String(err?.message || "");
    const isHarmlessAbort =
      err?.name === "AbortError" ||
      /interrupted by a (?:new load|call to pause)/i.test(msg) ||
      /play\(\) request was interrupted/i.test(msg);
    if (isHarmlessAbort) return;

    state.isBuffering = false;
    updatePlayPauseUI();
    if (err?.name === "NotAllowedError") {
      showToast("Toca ▶ para iniciar la reproducción");
    } else if (state.isOffline) {
      showToast("Sin conexión: no se pudo cargar esta pista");
    }
  }
}

async function loadRadioUpNext(seedTrack, opts = {}) {
  if (!seedTrack) return;
  const {
    replaceRadio = true,
    append = false,
    mode = state.radio.mode || "mix",
    excludeCurrentUpcomingRadio = false,
    limit = 18,
  } = opts;

  let reqId;
  if (replaceRadio) {
    reqId = ++state.radio.requestSeq;
    state.radio.loading = true;
    state.radio.refilling = false;
    state.radio.seedTrack = seedTrack;
    state.radio.mode = mode;
  } else {
    if (state.radio.refilling || state.radio.loading) return;
    reqId = state.radio.requestSeq;
    state.radio.refilling = true;
  }
  renderRightPanelIfOpen();
  renderFsExtraIfOpen();

  // Collect exclusions so radio never repeats already played / manual / queued songs
  const excludeIds = new Set();
  const excludeKeys = new Set();
  state.queue.forEach((t, idx) => {
    const isPastOrCur = idx <= state.queueIndex;
    const isManual = t._queueKind === "manual";
    const isUpcomingRadio = idx > state.queueIndex && t._queueKind === "radio";
    if (isPastOrCur || isManual || append || (excludeCurrentUpcomingRadio && isUpcomingRadio)) {
      excludeIds.add(String(t.id));
      const ck = canonicalTrackKeyJS(t);
      if (ck && ck !== "::") excludeKeys.add(ck);
    }
  });

  try {
    const res = await API.getRadioUpNext(seedTrack, {
      exclude_ids: Array.from(excludeIds),
      exclude_keys: Array.from(excludeKeys),
      mode,
      limit,
    });

    // Discard stale responses if user picked another song meanwhile
    if (reqId !== state.radio.requestSeq) return;

    const incoming = (res.tracks || []).map((t) => cloneQueueTrack(registerTrack(t), "radio"));
    state.radio.reason = res.reason || `Basado en ${seedTrack.artist} • ${seedTrack.title}`;

    if (replaceRadio) {
      const historyAndCurrent = state.queue.slice(0, state.queueIndex + 1);
      const upcomingManual = state.queue
        .slice(state.queueIndex + 1)
        .filter((t) => t._queueKind === "manual");
      const manualIds = new Set(upcomingManual.map((t) => t.id));
      const filtered = incoming.filter((t) => !manualIds.has(t.id));
      state.queue = [...historyAndCurrent, ...upcomingManual, ...filtered];
      state.queueSource = {
        type: "radio",
        label: `Radio de ${seedTrack.title}`,
        seedTrack,
      };
    } else if (append && incoming.length) {
      const existingIds = new Set(state.queue.map((t) => t.id));
      const existingKeys = new Set(state.queue.map(canonicalTrackKeyJS));
      const fresh = incoming.filter(
        (t) => !existingIds.has(t.id) && !existingKeys.has(canonicalTrackKeyJS(t))
      );
      state.queue.push(...fresh);
      if (state.queueSource.type === "collection") {
        state.queueSource = {
          type: "radio",
          label: `Radio de ${seedTrack.title}`,
          seedTrack,
        };
      }
    }
  } catch (err) {
    if (reqId === state.radio.requestSeq && replaceRadio) {
      showToast("No se pudo generar la radio automática");
    }
  } finally {
    if (reqId === state.radio.requestSeq) {
      state.radio.loading = false;
      state.radio.refilling = false;
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
    }
  }
}

function maybeRefillRadioQueue() {
  if (state.settings.autoplay_radio === false) return;
  if (!state.currentTrack || state.radio.loading || state.radio.refilling) return;
  const remaining = state.queue.length - 1 - state.queueIndex;

  if (state.queueSource.type === "radio" && remaining <= 3) {
    const tailSeed = state.queue[state.queue.length - 1] || state.currentTrack;
    loadRadioUpNext(tailSeed, { replaceRadio: false, append: true, mode: state.radio.mode });
  } else if (
    state.queueSource.type === "collection" &&
    remaining === 0 &&
    state.repeatMode === "off"
  ) {
    loadRadioUpNext(state.currentTrack, { replaceRadio: false, append: true, mode: state.radio.mode });
  }
}

function togglePlayPause() {
  triggerHaptic("tap");
  if (!state.currentTrack) {
    const first = state.homeData?.trending?.[0] || state.downloadedTracks[0];
    if (first) playTrack(first, null, { startRadio: true });
    return;
  }
  audioEngine.ensureGraph();
  if (!audio.src || (state._pendingResumeTime > 0 && audio.readyState === 0)) {
    const resumeAt = state._pendingResumeTime || 0;
    state._pendingResumeTime = 0;
    playTrack(state.currentTrack, null, {
      fromQueueJump: true,
      startAt: resumeAt,
      skipCheckBypass: true,
    });
    return;
  }
  if (audio.paused) {
    audio.play().catch(() => {});
  } else {
    audio.pause();
  }
}

function promoteAndPlayQueueIndex(targetIdx) {
  if (!state.queue.length || targetIdx < 0 || targetIdx >= state.queue.length) return;
  if (targetIdx > state.queueIndex + 1) {
    // Move the target track right after the current track so all upcoming tracks
    // before targetIdx remain in "A continuación" instead of being dropped.
    const [chosen] = state.queue.splice(targetIdx, 1);
    const nextPos = state.queueIndex + 1;
    state.queue.splice(nextPos, 0, chosen);
    state.queueIndex = nextPos;
  } else {
    state.queueIndex = targetIdx;
  }
  playTrack(state.queue[state.queueIndex], null, { fromQueueJump: true });
}

function playNext() {
  if (!state.queue.length) return;
  if (state.repeatMode === "one") {
    audio.currentTime = 0;
    audio.play().catch(() => {});
    return;
  }
  if (state.isOffline) {
    const upcomingOffline = [];
    for (let i = state.queueIndex + 1; i < state.queue.length; i++) {
      if (isTrackOfflineReady(state.queue[i])) upcomingOffline.push(i);
    }
    if (upcomingOffline.length > 0) {
      const picked = state.shuffle
        ? upcomingOffline[Math.floor(Math.random() * upcomingOffline.length)]
        : upcomingOffline[0];
      promoteAndPlayQueueIndex(picked);
      return;
    }
    if (state.repeatMode === "all") {
      if (state.shuffle && state.queue.length > 1) {
        const cur = state.queue[state.queueIndex];
        const others = state.queue.filter((_, i) => i !== state.queueIndex);
        const offlineOthers = others.filter(isTrackOfflineReady);
        if (offlineOthers.length > 0) {
          state.queue = [cur, ...others];
          state.queueIndex = 0;
          const pool = [];
          for (let i = 1; i < state.queue.length; i++) {
            if (isTrackOfflineReady(state.queue[i])) pool.push(i);
          }
          promoteAndPlayQueueIndex(pool[Math.floor(Math.random() * pool.length)]);
          return;
        }
      }
      const wrapIdx = state.queue.findIndex(isTrackOfflineReady);
      if (wrapIdx >= 0) {
        state.queueIndex = wrapIdx;
        playTrack(state.queue[wrapIdx], null, { fromQueueJump: true });
        return;
      }
    }
    showToast("Sin conexión: no hay más canciones descargadas en la cola");
    return;
  }
  if (state.shuffle && state.queue.length > 1) {
    const upcomingCount = state.queue.length - 1 - state.queueIndex;
    if (upcomingCount > 0) {
      const pickedIdx = state.queueIndex + 1 + Math.floor(Math.random() * upcomingCount);
      promoteAndPlayQueueIndex(pickedIdx);
      return;
    }
    if (state.repeatMode === "all") {
      const cur = state.queue[state.queueIndex];
      const others = state.queue.filter((_, i) => i !== state.queueIndex);
      state.queue = [cur, ...others];
      state.queueIndex = 0;
      const pickedIdx = 1 + Math.floor(Math.random() * (state.queue.length - 1));
      promoteAndPlayQueueIndex(pickedIdx);
      return;
    }
    if (state.settings.autoplay_radio !== false && state.currentTrack) {
      loadRadioUpNext(state.currentTrack, { replaceRadio: false, append: true }).then(() => {
        if (state.queueIndex + 1 < state.queue.length) {
          state.queueIndex += 1;
          playTrack(state.queue[state.queueIndex], null, { fromQueueJump: true });
        }
      });
    }
    return;
  }
  let nextIdx = state.queueIndex + 1;
  if (nextIdx >= state.queue.length) {
    if (state.repeatMode === "all") {
      nextIdx = 0;
    } else if (state.settings.autoplay_radio !== false && state.currentTrack) {
      loadRadioUpNext(state.currentTrack, { replaceRadio: false, append: true }).then(() => {
        if (state.queueIndex + 1 < state.queue.length) {
          state.queueIndex += 1;
          playTrack(state.queue[state.queueIndex], null, { fromQueueJump: true });
        }
      });
      return;
    } else {
      return;
    }
  }
  state.queueIndex = nextIdx;
  playTrack(state.queue[nextIdx], null, { fromQueueJump: true });
}

function playPrevious() {
  if (!state.queue.length) return;
  if (audio.currentTime > 3) {
    audio.currentTime = 0;
    audioEngine.syncPlaybackNotification(state.currentTrack, state.isPlaying);
    return;
  }
  let prevIdx = state.queueIndex - 1;
  if (prevIdx < 0) prevIdx = state.repeatMode === "all" ? state.queue.length - 1 : 0;
  state.queueIndex = prevIdx;
  playTrack(state.queue[prevIdx], null, { fromQueueJump: true });
}

function addToQueue(track, playNextFlag = false) {
  registerTrack(track);
  const entry = cloneQueueTrack(track, "manual");
  if (!state.queue.length) {
    playTrack(track, null, { startRadio: true });
    return;
  }
  if (playNextFlag) {
    state.queue.splice(state.queueIndex + 1, 0, entry);
    showToast(`A continuación: ${track.title}`);
  } else {
    // Insert right after existing manual items, before auto-generated radio items
    let insertAt = state.queueIndex + 1;
    while (insertAt < state.queue.length && state.queue[insertAt]._queueKind === "manual") {
      insertAt += 1;
    }
    state.queue.splice(insertAt, 0, entry);
    showToast(`Añadido a tu cola: ${track.title}`);
  }
  renderRightPanelIfOpen();
  renderFsExtraIfOpen();
}

function moveQueueItem(fromIdx, toIdx) {
  const minIdx = state.queueIndex + 1;
  if (
    fromIdx < minIdx ||
    toIdx < minIdx ||
    fromIdx >= state.queue.length ||
    toIdx >= state.queue.length ||
    fromIdx === toIdx
  ) {
    return;
  }
  const [moved] = state.queue.splice(fromIdx, 1);
  state.queue.splice(toIdx, 0, moved);
  if (toIdx === minIdx || fromIdx === minIdx) {
    state._playTracker.prefetchedNextId = null;
  }
  renderRightPanelIfOpen();
  renderFsExtraIfOpen();
  savePlaybackSession(true);
}

let _lastSessionSaveTs = 0;
function _compactTrackForSession(t) {
  if (!t || !t.id) return null;
  return {
    id: t.id,
    title: t.title || "",
    artist: t.artist || "",
    artist_id: t.artist_id || "",
    album: t.album || "",
    duration: Number(t.duration) || 0,
    cover_url: t.cover_url || "",
    source: t.source || "online",
    youtube_id: t.youtube_id || "",
    preview_url: t.preview_url || "",
    is_downloaded: Boolean(t.is_downloaded),
    has_local_file: Boolean(t.has_local_file),
    file_format: t.file_format || "",
    file_size: Number(t.file_size) || 0,
    _queueKind: t._queueKind || "radio",
  };
}

function savePlaybackSession(force = false) {
  const now = Date.now();
  if (!force && now - _lastSessionSaveTs < 4000) return;
  _lastSessionSaveTs = now;
  try {
    if (!state.currentTrack) return;
    const startIdx = Math.max(0, state.queueIndex - 5);
    const slice = state.queue.slice(startIdx, startIdx + 40).map(_compactTrackForSession).filter(Boolean);
    const adjustedIdx = Math.max(0, state.queueIndex - startIdx);
    const payload = {
      currentTrack: _compactTrackForSession(state.currentTrack),
      currentTime: Math.floor(audio.currentTime || state._pendingResumeTime || 0),
      queue: slice,
      queueIndex: adjustedIdx < slice.length ? adjustedIdx : 0,
      queueSource: {
        type: state.queueSource?.type || "radio",
        label: state.queueSource?.label || "",
      },
      shuffle: Boolean(state.shuffle),
      repeatMode: state.repeatMode || "off",
      volume: Number.isFinite(audio.volume) ? audio.volume : 0.85,
      savedAt: now,
    };
    localStorage.setItem(`dsoundpro_session_v1_${state.activeProfileId || "default"}`, JSON.stringify(payload));
  } catch (_) {}
}

function restorePlaybackSession() {
  try {
    const raw = localStorage.getItem(`dsoundpro_session_v1_${state.activeProfileId || "default"}`);
    if (!raw) return;
    const data = JSON.parse(raw);
    if (!data || !data.currentTrack || !data.currentTrack.id) return;

    const queue = Array.isArray(data.queue) && data.queue.length ? data.queue : [data.currentTrack];
    queue.forEach(registerTrack);
    registerTrack(data.currentTrack);

    state.queue = queue;
    state.queueIndex = Math.max(0, Math.min(queue.length - 1, Number(data.queueIndex) || 0));
    state.currentTrack = state.queue[state.queueIndex] || data.currentTrack;
    state.queueSource = {
      type: data.queueSource?.type || "radio",
      label: data.queueSource?.label || "",
      seedTrack: state.currentTrack,
    };
    state.shuffle = Boolean(data.shuffle);
    state.repeatMode = ["off", "all", "one"].includes(data.repeatMode) ? data.repeatMode : "off";

    if (Number.isFinite(data.volume) && data.volume >= 0 && data.volume <= 1) {
      audio.volume = data.volume;
      const volSlider = $("#volume-slider");
      if (volSlider) {
        volSlider.value = data.volume;
        updateSliderFill(volSlider);
      }
    }

    const dur = Number(state.currentTrack.duration) || 0;
    const savedSec = Math.max(0, Number(data.currentTime) || 0);
    state._pendingResumeTime = dur > 5 && savedSec < dur - 3 ? savedSec : 0;

    setAmbientFromTrack(state.currentTrack);
    updatePlayerMetaUI();
    updateTransportUI();
    updatePlayPauseUI();
    highlightPlayingRows();

    $("#time-current").textContent = fmtTime(state._pendingResumeTime);
    $("#time-duration").textContent = fmtTime(dur);
    $("#fs-time-current").textContent = fmtTime(state._pendingResumeTime);
    $("#fs-time-duration").textContent = fmtTime(dur);
    const pct = dur > 0 ? (state._pendingResumeTime / dur) * 100 : 0;
    ["#seek-slider", "#fs-seek-slider"].forEach((sel) => {
      const s = $(sel);
      if (s) {
        s.value = pct;
        updateSliderFill(s);
      }
    });
    $("#mini-progress-fill").style.width = `${pct}%`;
  } catch (_) {}
}

window.__dsoundHandleBack = () => {
  const ctxMenu = $("#context-menu");
  if (ctxMenu && !ctxMenu.hidden) {
    ctxMenu.hidden = true;
    return "handled";
  }
  const modal = $("#modal-overlay");
  if (modal && !modal.hidden) {
    closeModal();
    return "handled";
  }
  if (state.fsOpen) {
    if (state.fsMode === "eq") {
      state.fsMode = "player";
      $$(".fs-mode-btn").forEach((x) => x.classList.toggle("active", x.dataset.fsmode === "player"));
      $("#btn-fs-menu")?.classList.remove("active");
      $("#fs-stage-player").hidden = false;
      $("#fs-stage-extra").hidden = true;
      return "handled";
    }
    $("#btn-close-fs")?.click();
    return "handled";
  }
  if (state.viewHistory.length > 0) {
    $("#btn-nav-back")?.click();
    return "handled";
  }
  if (state.view !== "home") {
    navigate("home", { skipHistory: true });
    return "handled";
  }
  return "exit";
};

window.__dsoundMediaAction = (action, value) => {
  if (action === "play") {
    if (state.currentTrack && audio.src) {
      audioEngine.ensureGraph();
      audio.play().catch(() => {});
    } else {
      togglePlayPause();
    }
  } else if (action === "pause") {
    audio.pause();
  } else if (action === "duck") {
    const pct = Number(value);
    audioEngine.setDucking(true, Number.isFinite(pct) && pct > 0 ? pct / 100 : 0.25);
  } else if (action === "unduck") {
    audioEngine.setDucking(false);
  } else if (action === "toggle") {
    togglePlayPause();
  } else if (action === "next") {
    playNext();
  } else if (action === "prev") {
    playPrevious();
  } else if (action === "seek") {
    const ms = Number(value);
    if (Number.isFinite(ms) && ms >= 0) {
      audio.currentTime = ms / 1000;
      audioEngine.syncPlaybackNotification(state.currentTrack, state.isPlaying);
    }
  } else if (action === "toggle_like") {
    if (state.currentTrack) {
      toggleLikeTrack(state.currentTrack).then(() => {
        const likedNow = state.likedIds.has(state.currentTrack.id);
        audioEngine.syncPlaybackNotification(state.currentTrack, state.isPlaying);
        if (window.DSoundAndroid && typeof window.DSoundAndroid.showNativeToast === "function") {
          window.DSoundAndroid.showNativeToast(
            likedNow ? "❤️ Añadido a Tus Me Gusta" : "Quitado de Tus Me Gusta"
          );
        }
      });
    }
  } else if (action === "cycle_sleep_timer") {
    const order = ["off", "15", "30", "45", "60", "eot"];
    const curIdx = order.indexOf(String(audioEngine.sleepMode || "off"));
    const nextMode = order[(curIdx + 1) % order.length];
    audioEngine.setSleepTimer(nextMode, () => {
      showToast("Temporizador finalizado — audio en pausa");
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      audioEngine.syncPlaybackNotification(state.currentTrack, false);
    });
    renderRightPanelIfOpen();
    renderFsExtraIfOpen();
    audioEngine.syncPlaybackNotification(state.currentTrack, state.isPlaying);
    showToast(`Temporizador: ${audioEngine.sleepLabel}`);
  } else if (action === "sleep_timer_expired") {
    audioEngine.setSleepTimer("off");
    audio.pause();
    renderRightPanelIfOpen();
    renderFsExtraIfOpen();
    audioEngine.syncPlaybackNotification(state.currentTrack, false);
    showToast("Temporizador finalizado — audio en pausa");
  }
};

function bindAudioEvents() {
  const elTimeCur = $("#time-current");
  const elTimeDur = $("#time-duration");
  const elFsTimeCur = $("#fs-time-current");
  const elFsTimeDur = $("#fs-time-duration");
  const elSeek1 = $("#seek-slider");
  const elSeek2 = $("#fs-seek-slider");
  const elMiniFill = $("#mini-progress-fill");
  let lastCurStr = "";
  let lastDurStr = "";
  audio.addEventListener("playing", () => {
    state.isPlaying = true;
    state.isBuffering = false;
    state._playTracker.consecutiveErrors = 0;
    updatePlayPauseUI();
    highlightPlayingRows();
    audioEngine.syncPlaybackNotification(state.currentTrack, true);
  });

  audio.addEventListener("pause", () => {
    state.isPlaying = false;
    audioEngine.stopFadeDeck();
    updatePlayPauseUI();
    highlightPlayingRows();
    audioEngine.syncPlaybackNotification(state.currentTrack, false);
    savePlaybackSession(true);
  });

  audio.addEventListener("loadedmetadata", () => {
    audioEngine.syncPlaybackNotification(state.currentTrack, !audio.paused);
  });

  audio.addEventListener("durationchange", () => {
    audioEngine.syncPlaybackNotification(state.currentTrack, !audio.paused);
  });

  audio.addEventListener("seeked", () => {
    audioEngine.syncPlaybackNotification(state.currentTrack, !audio.paused);
  });

  audio.addEventListener("waiting", () => {
    state.isBuffering = true;
    updatePlayPauseUI();
  });

  audio.addEventListener("canplay", () => {
    state.isBuffering = false;
    updatePlayPauseUI();
  });

  audio.addEventListener("timeupdate", () => {
    if (isSeeking) return;
    const cur = audio.currentTime || 0;
    const dur = Number.isFinite(audio.duration) ? audio.duration : state.currentTrack?.duration || 0;
    const curStr = fmtTime(cur);
    const durStr = fmtTime(dur);
    if (curStr !== lastCurStr) {
      lastCurStr = curStr;
      elTimeCur.textContent = curStr;
      if (state.fsOpen) elFsTimeCur.textContent = curStr;
    }
    if (durStr !== lastDurStr) {
      lastDurStr = durStr;
      elTimeDur.textContent = durStr;
      if (state.fsOpen) elFsTimeDur.textContent = durStr;
    }

    const pct = dur > 0 ? (cur / dur) * 100 : 0;
    elSeek1.value = pct;
    updateSliderFill(elSeek1);
    if (state.fsOpen) {
      elSeek2.value = pct;
      updateSliderFill(elSeek2);
    }
    elMiniFill.style.width = `${pct}%`;

    syncActiveLyric(cur);
    savePlaybackSession(false);

    // Implicit positive taste learning: listened >= 70% or >= 90s
    if (
      state.currentTrack &&
      state._playTracker.trackId === state.currentTrack.id &&
      !state._playTracker.completedSent &&
      (cur >= 90 || (dur > 30 && cur / dur >= 0.7))
    ) {
      state._playTracker.completedSent = true;
      API.sendTrackFeedback(state.currentTrack, "complete").catch(() => {});
    }

    // Stream prefetch for next track (~20s before end) + Gapless preload (~12s before end)
    const nextTrack = state.queue[state.queueIndex + 1];
    if (
      !state.isOffline &&
      nextTrack &&
      !isTrackOfflineReady(nextTrack) &&
      dur > 15 &&
      dur - cur <= 20 &&
      state._playTracker.prefetchedNextId !== nextTrack.id
    ) {
      state._playTracker.prefetchedNextId = nextTrack.id;
      API.prefetchTrack(nextTrack).catch(() => {});
    }
    if (
      nextTrack &&
      !audioEngine.crossfade &&
      dur > 15 &&
      dur - cur <= 12 &&
      state.repeatMode !== "one"
    ) {
      audioEngine.preloadNextGapless(`/api/stream/${encodeURIComponent(nextTrack.id)}`);
    }

    // True Dual-Deck Overlapping Crossfade (~2.8s before track end)
    const hasUpcoming = state.queueIndex + 1 < state.queue.length || state.repeatMode === "all";
    if (
      audioEngine.crossfade &&
      hasUpcoming &&
      dur > 12 &&
      dur - cur <= 2.8 &&
      dur - cur > 0.4 &&
      state.repeatMode !== "one" &&
      !audioEngine.sleepEndOfTrack &&
      !state._playTracker.crossfadeFadingOut
    ) {
      state._playTracker.crossfadeFadingOut = true;
      const handedOff = audioEngine.handoffToFadeDeck(2.6);
      if (handedOff) {
        playNext();
      } else {
        audioEngine.fadeOut(1.6);
      }
    }
  });

  audio.addEventListener("ended", () => {
    if (
      state.currentTrack &&
      state._playTracker.trackId === state.currentTrack.id &&
      !state._playTracker.completedSent &&
      (audio.currentTime || 0) > 10
    ) {
      state._playTracker.completedSent = true;
      API.sendTrackFeedback(state.currentTrack, "complete").catch(() => {});
    }
    if (audioEngine.sleepEndOfTrack) {
      audioEngine.sleepEndOfTrack = false;
      audioEngine.sleepMode = "off";
      audioEngine.sleepLabel = "Apagado";
      showToast("Temporizador: reproducción pausada");
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      audioEngine.syncPlaybackNotification(state.currentTrack, false);
      return;
    }
    playNext();
  });

  audio.addEventListener("error", () => {
    const curTrack = state.currentTrack;
    if (!curTrack || !audio.src) return;

    if (!state._playTracker.retried && !state.isOffline) {
      state._playTracker.retried = true;
      state.isBuffering = true;
      state.isPlaying = false;
      updatePlayPauseUI();
      audio.src = `/api/stream/${encodeURIComponent(curTrack.id)}?retry=1`;
      audio.play().catch(() => {});
      return;
    }

    state.isBuffering = false;
    state.isPlaying = false;
    updatePlayPauseUI();

    state._playTracker.consecutiveErrors = (state._playTracker.consecutiveErrors || 0) + 1;
    if (state._playTracker.consecutiveErrors < 3 && state.queueIndex + 1 < state.queue.length) {
      showToast(`Saltando a la siguiente pista...`);
      playNext();
    } else {
      showToast(`No se pudo cargar "${curTrack.title}"`);
    }
  });
}

function updatePlayerMetaUI() {
  const t = state.currentTrack;
  if (!t) return;
  const cover = getTrackCover(t);
  const remoteFallback = t.cover_url && t.cover_url !== cover ? t.cover_url : "";
  const liked = state.likedIds.has(t.id);

  const applyCoverEl = (el) => {
    if (!el) return;
    delete el.dataset.coverFallbackTried;
    delete el.dataset.coverDefaultApplied;
    if (remoteFallback) el.dataset.fallbackCover = remoteFallback;
    else delete el.dataset.fallbackCover;
    el.src = cover;
  };

  applyCoverEl($("#player-cover"));
  $("#player-title").textContent = t.title;
  const pArt = $("#player-artist");
  pArt.textContent = t.artist;
  pArt.classList.add("clickable");
  pArt.dataset.openArtistName = t.artist || "";
  pArt.dataset.openArtistId = t.artist_id || "";
  const syncHeartBtn = (btn, isLiked) => {
    if (!btn) return;
    btn.classList.toggle("liked", isLiked);
    const icon = btn.querySelector("i.fa-heart");
    if (icon) {
      icon.classList.toggle("fa-solid", isLiked);
      icon.classList.toggle("fa-regular", !isLiked);
    }
  };

  syncHeartBtn($("#btn-player-like"), liked);

  applyCoverEl($("#mini-cover"));
  $("#mini-title").textContent = t.title;
  $("#mini-artist").textContent = t.artist;
  syncHeartBtn($("#btn-mini-like"), liked);
  $("#mobile-mini-player").hidden = false;

  applyCoverEl($("#fs-cover"));
  $("#fs-title").textContent = t.title;
  const fsArt = $("#fs-artist");
  fsArt.textContent = t.artist;
  fsArt.dataset.openArtistName = t.artist || "";
  fsArt.dataset.openArtistId = t.artist_id || "";
  $("#fs-album").textContent = t.album || "DSoundPro Hi-Fi";
  syncHeartBtn($("#btn-fs-like"), liked);

  // Source / Quality badge pill (Offline MP3 / Audio Local / Streaming HD)
  const isOfflineLocal = Boolean(t.is_downloaded || t.has_local_file || state.downloadedIds.has(t.id));
  const fmtLbl = (t.file_format || "MP3").toUpperCase();
  const pillText = isOfflineLocal
    ? t.is_local_import
      ? `Local ${fmtLbl}`
      : `Offline ${fmtLbl}`
    : "Streaming HD";
  ["#player-quality-pill", "#fs-quality-pill"].forEach((sel) => {
    const el = $(sel);
    if (!el) return;
    el.textContent = pillText;
    el.classList.toggle("is-offline", isOfflineLocal);
    el.hidden = false;
  });
}

function updatePlayPauseUI() {
  const playing = Boolean(state.isPlaying && !state.isBuffering);
  const buffering = Boolean(state.isBuffering);
  const label = buffering ? "Cargando..." : playing ? "Pausar" : "Reproducir";

  ["#btn-play-pause", "#btn-mini-play", "#btn-fs-play"].forEach((sel) => {
    const btn = $(sel);
    if (!btn) return;
    btn.classList.toggle("is-playing", playing);
    btn.classList.toggle("is-buffering", buffering);
    btn.setAttribute("aria-label", label);
    btn.title = sel === "#btn-play-pause" ? `${label} (Espacio)` : label;
  });

  $("#app")?.classList.toggle("is-playing", playing);
  $("#fullscreen-player")?.classList.toggle("is-playing", playing);
}

function updateTransportUI() {
  $("#btn-shuffle").classList.toggle("active", state.shuffle);
  $("#btn-fs-shuffle").classList.toggle("active", state.shuffle);
  $("#btn-repeat").classList.toggle("active", state.repeatMode !== "off");
  $("#btn-fs-repeat").classList.toggle("active", state.repeatMode !== "off");
  $("#repeat-one-badge").hidden = state.repeatMode !== "one";
}

function highlightPlayingRows() {
  $$(".track-row").forEach((row) => {
    const tid = row.dataset.ctxTrack;
    const isCur = Boolean(state.currentTrack && tid === state.currentTrack.id);
    row.classList.toggle("playing", isCur);
    const numEl = row.querySelector(".track-num");
    if (numEl) {
      if (isCur) {
        numEl.innerHTML = `<div class="eq-bars ${state.isPlaying ? "" : "paused"}"><span></span><span></span><span></span></div>`;
      } else if (row.dataset.rowIdx) {
        numEl.innerHTML = `<span>${esc(row.dataset.rowIdx)}</span>`;
      }
    }
  });
}

// --------------------------------------------------------------------------
// Likes & Universal Downloads
// --------------------------------------------------------------------------

async function toggleLikeTrack(track) {
  if (!track) return;
  triggerHaptic("confirm");
  try {
    const res = await API.toggleLike(track);
    if (res.is_liked) {
      state.likedIds.add(track.id);
      showToast(`Añadido a Tus Me Gusta`);
    } else {
      state.likedIds.delete(track.id);
      showToast(`Quitado de Tus Me Gusta`);
    }
    updatePlayerMetaUI();
    if (state.currentTrack && state.currentTrack.id === track.id) {
      audioEngine.syncPlaybackNotification(state.currentTrack, state.isPlaying);
    }
    await refreshSidebarAndMeta();
    if (["liked", "library"].includes(state.view)) renderCurrentView();
    else {
      $$(`[data-like-track="${CSS.escape(track.id)}"]`).forEach((b) => {
        b.classList.toggle("liked", res.is_liked);
        const icon = b.querySelector("i.fa-heart");
        if (icon) {
          icon.classList.toggle("fa-solid", res.is_liked);
          icon.classList.toggle("fa-regular", !res.is_liked);
        }
      });
    }
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
}

async function startTrackDownload(track) {
  if (!track) return;
  try {
    const fmt = state.settings.download_format || "mp3";
    const bitrate = state.settings.download_bitrate || "320";
    const res = await API.startDownload(track, fmt, bitrate);
    showToast(`Descargando "${track.title}" en ${fmt.toUpperCase()} (${bitrate} kbps)...`);
    if (res.job) {
      const idx = state.downloadJobs.findIndex((j) => j.track_id === track.id);
      if (idx >= 0) state.downloadJobs[idx] = res.job;
      else state.downloadJobs.unshift(res.job);
    }
    updateDownloadBadge();
    maybeStartDownloadPolling();
    if (state.view === "downloads") renderCurrentView();
  } catch (err) {
    showToast(`Error al iniciar descarga: ${err.message}`);
  }
}

async function downloadBatch(tracks) {
  const pending = tracks.filter((t) => !t.is_downloaded && !t.has_local_file);
  if (!pending.length) {
    showToast("Todas estas canciones ya están descargadas en MP3");
    return;
  }
  showToast(`Iniciando descarga de ${pending.length} canciones en ${state.settings.download_format.toUpperCase()}...`);
  for (const t of pending) {
    await API.startDownload(t, state.settings.download_format, state.settings.download_bitrate).catch(() => {});
  }
  maybeStartDownloadPolling();
  navigate("downloads");
}

function triggerDeviceFileSave(trackId) {
  const a = document.createElement("a");
  a.href = `/api/downloads/${encodeURIComponent(trackId)}/file`;
  a.download = "";
  document.body.appendChild(a);
  a.click();
  a.remove();
  showToast("Guardando archivo MP3 en tu dispositivo...");
}

function maybeStartDownloadPolling() {
  if (dlPollTimer) return;
  const poll = async () => {
    try {
      const res = await API.getDownloads();
      const prevCompleted = new Set(
        state.downloadJobs.filter((j) => j.status === "completed").map((j) => j.track_id)
      );
      state.downloadedTracks = res.tracks || [];
      state.downloadedIds = new Set(state.downloadedTracks.map((t) => t.id));
      state.downloadJobs = res.jobs || [];
      updateDownloadBadge();

      let anyNewlyFinished = false;
      for (const j of state.downloadJobs) {
        if (j.status === "completed" && !prevCompleted.has(j.track_id)) {
          anyNewlyFinished = true;
          showToast(`✓ Descarga lista: ${j.title} (${(j.format || "MP3").toUpperCase()})`);
          const t = state.trackMap.get(j.track_id);
          if (t) {
            t.is_downloaded = true;
            t.has_local_file = true;
            t.file_format = j.format;
            t.file_size = j.file_size;
          }
        }
      }

      if (state.view === "downloads") {
        const jobsHost = $("#dl-jobs-section");
        if (!anyNewlyFinished && jobsHost) {
          const active = state.downloadJobs.filter((j) => j.status !== "completed");
          jobsHost.innerHTML = renderDownloadJobsMarkup(active);
        } else {
          renderDownloadsView($("#main-content"));
        }
      }

      const stillActive = state.downloadJobs.some((j) =>
        ["queued", "downloading", "converting", "tagging"].includes(j.status)
      );
      if (!stillActive) {
        clearInterval(dlPollTimer);
        dlPollTimer = null;
      }
    } catch (_) {}
  };
  dlPollTimer = setInterval(poll, 1400);
}

// --------------------------------------------------------------------------
// Synced Lyrics Engine
// --------------------------------------------------------------------------

async function loadLyricsForTrack(track) {
  state.lyrics = { trackId: track.id, synced: [], plain: "", found: false, loading: true };
  state.activeLyricIdx = -1;
  renderRightPanelIfOpen();
  renderFsExtraIfOpen();

  try {
    const res = await API.getLyrics(track);
    if (state.currentTrack?.id !== track.id) return;
    state.lyrics = {
      trackId: track.id,
      synced: res.synced || [],
      plain: res.plain || "",
      found: Boolean(res.found),
      loading: false,
    };
  } catch (_) {
    state.lyrics.loading = false;
  }
  renderRightPanelIfOpen();
  renderFsExtraIfOpen();
}

function syncActiveLyric(currentSec) {
  const lines = state.lyrics.synced;
  if (!lines || !lines.length) return;
  let active = -1;
  for (let i = 0; i < lines.length; i++) {
    if (currentSec + 0.25 >= lines[i].time) active = i;
    else break;
  }
  if (active !== state.activeLyricIdx) {
    state.activeLyricIdx = active;
    $$(".lyric-line").forEach((el) => {
      const idx = Number(el.dataset.lrcIdx);
      const isAct = idx === active;
      el.classList.toggle("active", isAct);
      if (isAct) {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    });
  }
}

// --------------------------------------------------------------------------
// Right Panel & Fullscreen Extra Renderers (Queue, Lyrics, Audio EQ Studio)
// --------------------------------------------------------------------------

function openRightPanel(tab) {
  if (state.rightOpen && state.rightTab === tab) {
    state.rightOpen = false;
  } else {
    state.rightOpen = true;
    state.rightTab = tab;
  }
  $("#app").classList.toggle("right-open", state.rightOpen);
  $$(".rp-tab").forEach((b) => b.classList.toggle("active", b.dataset.rp === state.rightTab));
  $("#btn-toggle-queue").classList.toggle("active", state.rightOpen && state.rightTab === "queue");
  $("#btn-toggle-lyrics").classList.toggle("active", state.rightOpen && state.rightTab === "lyrics");
  $("#btn-toggle-studio").classList.toggle("active", state.rightOpen && state.rightTab === "studio");
  renderRightPanelIfOpen();
}

function renderRightPanelIfOpen() {
  if (!state.rightOpen) return;
  const body = $("#right-panel-body");
  if (state.rightTab === "queue") renderQueueInto(body);
  else if (state.rightTab === "lyrics") renderLyricsInto(body);
  else renderStudioInto(body);
}

function renderFsExtraIfOpen() {
  if (!state.fsOpen || state.fsMode === "player") return;
  const box = $("#fs-stage-extra");
  if (state.fsMode === "queue") renderQueueInto(box);
  else if (state.fsMode === "lyrics") renderLyricsInto(box);
  else if (state.fsMode === "eq") renderStudioInto(box);
}

function renderQueueInto(container) {
  const cur = state.currentTrack;
  const upcomingWithIdx = state.queue
    .slice(state.queueIndex + 1)
    .map((t, offset) => ({ track: t, queueIdx: state.queueIndex + 1 + offset }));

  const manualItems = upcomingWithIdx.filter((x) => x.track._queueKind === "manual");
  const autoItems = upcomingWithIdx.filter((x) => x.track._queueKind !== "manual");
  const isRadio = state.queueSource.type === "radio";
  const autoplayOn = state.settings.autoplay_radio !== false;

  const renderQueueItem = ({ track: t, queueIdx }) => `
    <div class="playlist-mini-item queue-item-row" draggable="true" data-q-idx="${queueIdx}" data-jump-queue="${queueIdx}" data-ctx-track="${esc(t.id)}">
      <div class="playlist-mini-art"><img ${trackCoverImgAttrs(t)} alt="" loading="lazy" /></div>
      <div class="playlist-mini-meta" style="flex:1;min-width:0">
        <span class="playlist-mini-title">${esc(t.title)}</span>
        <span class="playlist-mini-sub">${esc(t.artist)}${t.duration ? ` • ${fmtTime(t.duration)}` : ""}</span>
      </div>
      <div class="reorder-btns">
        ${queueIdx > state.queueIndex + 1 ? `<button class="reorder-btn" data-q-up="${queueIdx}" title="Subir">↑</button>` : ""}
        ${queueIdx + 1 < state.queue.length ? `<button class="reorder-btn" data-q-down="${queueIdx}" title="Bajar">↓</button>` : ""}
      </div>
      <button class="icon-btn-sm queue-rm-btn" data-remove-queue="${queueIdx}" title="Quitar de la cola">&times;</button>
    </div>`;

  const modeChips = [
    { id: "mix", label: "Mix" },
    { id: "discover", label: "Descubrir" },
    { id: "artist", label: "Más del artista" },
  ];

  container.innerHTML = `
    ${
      cur
        ? `
      <div class="queue-section-label">SONANDO AHORA</div>
      <div class="playlist-mini-item active" style="margin-bottom:16px">
        <div class="playlist-mini-art"><img ${trackCoverImgAttrs(cur)} alt="" /></div>
        <div class="playlist-mini-meta" style="flex:1;min-width:0">
          <span class="playlist-mini-title" style="color:var(--accent-bright)">${esc(cur.title)}</span>
          <span class="playlist-mini-sub">${esc(cur.artist)}</span>
        </div>
      </div>`
        : ""
    }

    <div class="radio-control-card">
      <div class="radio-control-top">
        <div>
          <div class="radio-control-title">Reproducción automática</div>
          <div class="radio-control-sub">${
            isRadio
              ? esc(state.radio.reason || "Radio inteligente según tu canción")
              : esc(state.queueSource.label || "Al terminar, sigue con canciones similares")
          }</div>
        </div>
        <button class="autoplay-switch ${autoplayOn ? "on" : ""}" data-toggle-autoplay="1" role="switch" aria-checked="${autoplayOn}" title="Activar o desactivar radio automática">
          <span class="autoplay-knob"></span>
        </button>
      </div>
      ${
        cur && (isRadio || autoplayOn)
          ? `
        <div class="radio-chips-row">
          ${modeChips
            .map(
              (m) =>
                `<button class="preset-chip ${state.radio.mode === m.id && isRadio ? "active" : ""}" data-radio-mode="${m.id}">${m.label}</button>`
            )
            .join("")}
          <button class="icon-btn-sm" data-refresh-radio="1" title="Regenerar recomendaciones" style="margin-left:auto">↻</button>
        </div>`
          : ""
      }
    </div>

    ${
      manualItems.length
        ? `
      <div class="queue-header-row">
        <span class="queue-section-label" style="margin:0">EN TU COLA (${manualItems.length})</span>
      </div>
      <div style="margin-bottom:14px">${manualItems.map(renderQueueItem).join("")}</div>`
        : ""
    }

    <div class="queue-header-row">
      <span class="queue-section-label" style="margin:0">
        ${isRadio ? `A CONTINUACIÓN • RADIO (${autoItems.length})` : `A CONTINUACIÓN (${autoItems.length})`}
      </span>
      <div class="queue-header-actions">
        ${upcomingWithIdx.length && cur ? `<button class="section-link" data-save-queue-pl="1" title="Guardar como Playlist">Guardar</button>` : ""}
        ${upcomingWithIdx.length ? `<button class="section-link" data-clear-queue="1">Limpiar</button>` : ""}
      </div>
    </div>

    ${
      state.radio.loading
        ? `<div class="radio-loading-box"><div class="mini-spinner" style="border-top-color:var(--accent);border-color:rgba(255,255,255,0.18)"></div><span>Creando tu lista "A continuación"...</span></div>`
        : autoItems.length
        ? `${autoItems.map(renderQueueItem).join("")}${
            state.radio.refilling
              ? `<div class="radio-loading-box" style="padding:12px 6px"><div class="mini-spinner" style="border-top-color:var(--accent);border-color:rgba(255,255,255,0.18)"></div><span>Cargando más recomendaciones...</span></div>`
              : ""
          }`
        : `<div class="empty-state" style="padding:24px 10px"><p>${
            autoplayOn
              ? "Elige cualquier canción para crear una radio automática \"A continuación\"."
              : "Autoplay desactivado. Actívalo arriba o añade canciones a tu cola."
          }</p></div>`
    }
  `;
}

async function saveCurrentQueueAsPlaylist() {
  const tracks = state.queue.slice(Math.max(0, state.queueIndex));
  if (!tracks.length) return;
  const seed = state.radio.seedTrack || state.currentTrack || tracks[0];
  const defaultName =
    state.queueSource.type === "radio"
      ? `Radio • ${seed.title}`.slice(0, 80)
      : `Cola • ${seed.title}`.slice(0, 80);
  try {
    const created = await API.createPlaylist(
      defaultName,
      state.radio.reason || "Generada automáticamente con DSoundPro"
    );
    const plId = created.playlist.id;
    await API.addTracksBatch(plId, tracks.slice(0, 300));
    await refreshSidebarAndMeta();
    showToast(`✓ Playlist "${defaultName}" guardada (${Math.min(tracks.length, 300)} canciones)`);
  } catch (err) {
    showToast(`No se pudo guardar la playlist: ${err.message}`);
  }
}

function renderLyricsInto(container) {
  if (!state.currentTrack) {
    container.innerHTML = `<div class="empty-state"><p>Reproduce una canción para ver su letra sincronizada.</p></div>`;
    return;
  }
  if (state.lyrics.loading) {
    container.innerHTML = `<div class="loading-splash"><div class="spinner"></div><p>Buscando letra sincronizada...</p></div>`;
    return;
  }
  const isInFullscreen = Boolean(container.closest("#fullscreen-player"));
  const karaokeBtn = isInFullscreen
    ? `<button type="button" class="pill-btn ghost-pill karaoke-toggle-btn ${state.karaokeMode ? "active" : ""}" id="btn-toggle-karaoke">
         <i class="fa-solid ${state.karaokeMode ? "fa-compress" : "fa-expand"}" aria-hidden="true"></i>
         <span>${state.karaokeMode ? "Salir Karaoke" : "Modo Karaoke"}</span>
       </button>`
    : "";

  if (state.lyrics.synced.length) {
    container.innerHTML = `
      <div class="lyrics-container">
        <div class="lyrics-hint-bar">
          <i class="fa-solid fa-microphone-lines" aria-hidden="true"></i>
          <span>Toca cualquier verso para saltar a ese momento</span>
          ${karaokeBtn}
        </div>
        ${state.lyrics.synced
          .map(
            (l, i) => `
          <div class="lyric-line ${i === state.activeLyricIdx ? "active" : ""}" data-lrc-idx="${i}" data-lrc-time="${l.time}" role="button" tabindex="0">
            ${esc(l.text)}
          </div>`
          )
          .join("")}
      </div>`;
    return;
  }
  if (state.lyrics.plain) {
    container.innerHTML = `${karaokeBtn ? `<div class="lyrics-hint-bar">${karaokeBtn}</div>` : ""}<div class="lyric-plain">${esc(state.lyrics.plain)}</div>`;
    return;
  }
  container.innerHTML = `<div class="empty-state"><p>No encontramos la letra de "${esc(state.currentTrack.title)}".</p></div>`;
}

function formatFxValue(key, val) {
  const n = Number(val) || 0;
  switch (key) {
    case "eq.preamp":
      return `${n > 0 ? "+" : ""}${n.toFixed(1)} dB`;
    case "compressor.rmsPeak":
      return n.toFixed(2);
    case "compressor.attack":
    case "compressor.release":
    case "widener.delay":
      return `${n.toFixed(1)} ms`;
    case "compressor.threshold":
    case "compressor.knee":
    case "compressor.makeupGain":
      return `${n.toFixed(1)} dB`;
    case "compressor.ratio":
      return `${n.toFixed(1)} :1`;
    case "spatializer.size":
    case "spatializer.width":
    case "spatializer.wet":
    case "spatializer.dry":
    case "spatializer.damp":
      return n.toFixed(1);
    case "widener.feedback":
    case "widener.crossfeed":
    case "widener.dryMix":
      return `${Math.round(n * 100)}%`;
    case "pitch.semitones":
      return `${n > 0 ? "+" : ""}${n.toFixed(1)} st`;
    default:
      return String(n);
  }
}

function renderStudioInto(container) {
  const presets = Object.keys(EQ_PRESETS);
  const customPresets = Object.keys(state.settings.custom_eq_presets || {});
  const speeds = [0.75, 1.0, 1.15, 1.25, 1.5, 2.0];
  const timers = [
    { v: "off", l: "Apagado" },
    { v: "15", l: "15 min" },
    { v: "30", l: "30 min" },
    { v: "45", l: "45 min" },
    { v: "60", l: "60 min" },
    { v: "eot", l: "Fin canción" },
  ];

  const fx = audioEngine.getEffectsConfig();
  const activeTab = state.studioFxTab || "eq";
  const activeCount = audioEngine.getActiveEffectsCount();

  const eqHasCurve =
    fx.eq.enabled &&
    (audioEngine.eqGains.some((g) => Math.abs(Number(g) || 0) > 0.05) ||
      Math.abs(Number(fx.eq.preamp) || 0) > 0.05);

  const fxTabs = [
    { id: "eq", label: "Ecualizador", active: eqHasCurve },
    { id: "compressor", label: "Compresor", active: Boolean(fx.compressor.enabled) },
    { id: "spatializer", label: "Espacializador", active: Boolean(fx.spatializer.enabled) },
    { id: "widener", label: "Ampliador estéreo", active: Boolean(fx.widener.enabled) },
    {
      id: "pitch",
      label: "Ajustar tono",
      active: Boolean(fx.pitch.enabled && Math.abs(Number(fx.pitch.semitones) || 0) > 0.01),
    },
  ];

  const renderFader = (key, label, min, max, step, val, opts = {}) => {
    const safeId = `fx-val-${key.replace(".", "-")}`;
    const cls = opts.extraClass ? ` ${opts.extraClass}` : "";
    const titleAttr = opts.tooltip ? ` title="${esc(opts.tooltip)}"` : "";
    return `
      <div class="fx-fader${cls}"${titleAttr}>
        <span class="fx-fader-val" id="${safeId}">${formatFxValue(key, val)}</span>
        <input type="range" min="${min}" max="${max}" step="${step}" value="${val}" data-fx-slider="${key}" data-fx-default="${opts.def ?? val}" aria-label="${esc(opts.tooltip || label)}" />
        <span class="fx-fader-lbl">${esc(label)}</span>
      </div>`;
  };

  let tabBodyHtml = "";

  if (activeTab === "eq") {
    const quickPresets = ["Flat", "Bass Boost", "Pop", "Rock", "Electrónica", "Vocal"];
    const isCustomSelected = customPresets.includes(audioEngine.eqPreset);
    tabBodyHtml = `
      <div class="fx-toolbar">
        <label class="fx-check">
          <input type="checkbox" data-fx-toggle="eq.enabled" ${fx.eq.enabled ? "checked" : ""} />
          <span>Habilitar</span>
        </label>
        <label class="fx-check ${!fx.eq.enabled ? "is-muted" : ""}" title="Aplica el ecualizador en doble cascada para mayor pendiente">
          <input type="checkbox" data-fx-toggle="eq.twoPass" ${fx.eq.twoPass ? "checked" : ""} ${!fx.eq.enabled ? "disabled" : ""} />
          <span>Pase 2</span>
        </label>
        <div class="fx-toolbar-actions">
          <button class="fx-mini-btn" data-fx-reset="eq" title="Restablecer a Flat"><i class="fa-solid fa-rotate-left" aria-hidden="true"></i></button>
          <button class="fx-mini-btn accent" data-save-eq-preset="1" title="Guardar curva actual"><i class="fa-solid fa-floppy-disk" aria-hidden="true"></i> Guardar</button>
        </div>
      </div>

      <div class="fx-preset-row">
        <label class="fx-preset-label" for="fx-eq-preset-select">Predefiniciones</label>
        <div class="fx-preset-select-wrap">
          <select id="fx-eq-preset-select" class="fx-preset-select" data-eq-preset-select="1">
            <optgroup label="Predefinidos">
              ${presets
                .map(
                  (p) => `<option value="${esc(p)}" ${audioEngine.eqPreset === p ? "selected" : ""}>${esc(p)}</option>`
                )
                .join("")}
            </optgroup>
            ${
              customPresets.length
                ? `<optgroup label="Mis presets">
                    ${customPresets
                      .map(
                        (p) => `<option value="${esc(p)}" ${audioEngine.eqPreset === p ? "selected" : ""}>${esc(p)}</option>`
                      )
                      .join("")}
                  </optgroup>`
                : ""
            }
            ${
              audioEngine.eqPreset === "Personalizado"
                ? `<option value="Personalizado" selected>Personalizado</option>`
                : ""
            }
          </select>
          ${
            isCustomSelected
              ? `<button class="fx-mini-btn danger" data-del-eq-preset="${esc(audioEngine.eqPreset)}" title="Eliminar preset guardado"><i class="fa-solid fa-trash" aria-hidden="true"></i></button>`
              : ""
          }
        </div>
      </div>

      <div class="preset-chips fx-quick-chips">
        ${quickPresets
          .map(
            (p) => `<button class="preset-chip ${audioEngine.eqPreset === p ? "active" : ""}" data-eq-preset="${esc(p)}">${esc(p)}</button>`
          )
          .join("")}
        ${customPresets
          .map(
            (p) => `<span class="preset-chip custom-eq-chip ${audioEngine.eqPreset === p ? "active" : ""}" data-eq-preset="${esc(p)}"><span>${esc(p)}</span><button class="preset-del-x" data-del-eq-preset="${esc(p)}" title="Eliminar preset">&times;</button></span>`
          )
          .join("")}
      </div>

      <div class="fx-mixer-scroll">
        <div class="fx-mixer fx-mixer-eq ${!fx.eq.enabled ? "is-disabled" : ""}">
          ${renderFader("eq.preamp", "Preamp", -20, 20, 0.5, fx.eq.preamp, {
            def: 0,
            extraClass: "fx-fader-preamp",
            tooltip: "Preamplificador (-20 a +20 dB)",
          })}
          ${EQ_LABELS.map(
            (lbl, i) => `
            <div class="fx-fader" title="Banda ${lbl} (doble clic para 0 dB)">
              <span class="fx-fader-val" id="eq-val-${i}">${audioEngine.eqGains[i] > 0 ? "+" : ""}${Number(audioEngine.eqGains[i] || 0).toFixed(1)} dB</span>
              <input type="range" min="-20" max="20" step="0.5" value="${audioEngine.eqGains[i] || 0}" data-eq-band="${i}" data-fx-default="0" aria-label="Banda ${lbl}" />
              <span class="fx-fader-lbl">${lbl}</span>
            </div>`
          ).join("")}
        </div>
      </div>
      <div class="fx-footnote">${fx.eq.enabled ? "10 bandas • Doble clic en un fader para volver a 0 dB" : "Ecualizador desactivado (bypass limpio)"}</div>
    `;
  } else if (activeTab === "compressor") {
    tabBodyHtml = `
      <div class="fx-toolbar">
        <label class="fx-check">
          <input type="checkbox" data-fx-toggle="compressor.enabled" ${fx.compressor.enabled ? "checked" : ""} />
          <span>Habilitar compresor</span>
        </label>
        <div class="fx-toolbar-actions">
          <button class="fx-mini-btn" data-fx-reset="compressor" title="Restablecer valores predeterminados"><i class="fa-solid fa-rotate-left" aria-hidden="true"></i> Reset</button>
        </div>
      </div>
      <div class="fx-mixer-scroll">
        <div class="fx-mixer fx-mixer-7 ${!fx.compressor.enabled ? "is-disabled" : ""}">
          ${renderFader("compressor.rmsPeak", "RMS/pico", 0, 1, 0.05, fx.compressor.rmsPeak, { def: 0.2, tooltip: "Balance RMS / detección de pico" })}
          ${renderFader("compressor.attack", "Ataque", 1.5, 400, 0.5, fx.compressor.attack, { def: 25, tooltip: "Tiempo de ataque (ms)" })}
          ${renderFader("compressor.release", "Publicación", 2, 800, 1, fx.compressor.release, { def: 100, tooltip: "Tiempo de liberación / release (ms)" })}
          ${renderFader("compressor.threshold", "Umbral", -30, 0, 0.5, fx.compressor.threshold, { def: -11, tooltip: "Umbral de compresión (dB)" })}
          ${renderFader("compressor.ratio", "Proporción", 1, 20, 0.5, fx.compressor.ratio, { def: 4, tooltip: "Relación de compresión" })}
          ${renderFader("compressor.knee", "Radio Knee", 1, 10, 0.5, fx.compressor.knee, { def: 5, tooltip: "Suavidad de codo (Knee dB)" })}
          ${renderFader("compressor.makeupGain", "Maquillaje", 0, 24, 0.5, fx.compressor.makeupGain, { def: 7, tooltip: "Ganancia de maquillaje (Makeup Gain dB)" })}
        </div>
      </div>
      <div class="fx-footnote">Controla el rango dinámico con limitador de seguridad anticlipping.</div>
    `;
  } else if (activeTab === "spatializer") {
    tabBodyHtml = `
      <div class="fx-toolbar">
        <label class="fx-check">
          <input type="checkbox" data-fx-toggle="spatializer.enabled" ${fx.spatializer.enabled ? "checked" : ""} />
          <span>Habilitar espacializador</span>
        </label>
        <div class="fx-toolbar-actions">
          <button class="fx-mini-btn" data-fx-reset="spatializer" title="Restablecer valores predeterminados"><i class="fa-solid fa-rotate-left" aria-hidden="true"></i> Reset</button>
        </div>
      </div>
      <div class="fx-mixer-scroll">
        <div class="fx-mixer fx-mixer-5 ${!fx.spatializer.enabled ? "is-disabled" : ""}">
          ${renderFader("spatializer.size", "Tamaño", 0, 10, 0.1, fx.spatializer.size, { def: 8.0, tooltip: "Tamaño de la sala (reverberación)" })}
          ${renderFader("spatializer.width", "Anchura", 0, 10, 0.1, fx.spatializer.width, { def: 10.0, tooltip: "Amplitud estéreo de la sala" })}
          ${renderFader("spatializer.wet", "Mojado", 0, 10, 0.1, fx.spatializer.wet, { def: 4.0, tooltip: "Nivel de señal reverberada (Wet)" })}
          ${renderFader("spatializer.dry", "Seco", 0, 10, 0.1, fx.spatializer.dry, { def: 5.0, tooltip: "Nivel de señal original directa (Dry)" })}
          ${renderFader("spatializer.damp", "Húmedo", 0, 10, 0.1, fx.spatializer.damp, { def: 5.0, tooltip: "Amortiguación de frecuencias agudas (Damp)" })}
        </div>
      </div>
      <div class="fx-footnote">Reverberación acústica estéreo en tiempo real (sala virtual).</div>
    `;
  } else if (activeTab === "widener") {
    tabBodyHtml = `
      <div class="fx-toolbar">
        <label class="fx-check">
          <input type="checkbox" data-fx-toggle="widener.enabled" ${fx.widener.enabled ? "checked" : ""} />
          <span>Habilitar ampliador estéreo</span>
        </label>
        <div class="fx-toolbar-actions">
          <button class="fx-mini-btn" data-fx-reset="widener" title="Restablecer valores predeterminados"><i class="fa-solid fa-rotate-left" aria-hidden="true"></i> Reset</button>
        </div>
      </div>
      <div class="fx-mixer-scroll">
        <div class="fx-mixer fx-mixer-4 ${!fx.widener.enabled ? "is-disabled" : ""}">
          ${renderFader("widener.delay", "Retraso", 1, 100, 0.5, fx.widener.delay, { def: 20.0, tooltip: "Tiempo de retraso Haas (ms)" })}
          ${renderFader("widener.feedback", "Retroalim.", 0, 0.82, 0.02, fx.widener.feedback, { def: 0.3, tooltip: "Ganancia de retroalimentación" })}
          ${renderFader("widener.crossfeed", "Diafonía", 0, 0.8, 0.02, fx.widener.crossfeed, { def: 0.3, tooltip: "Diafonía cruzada L↔R" })}
          ${renderFader("widener.dryMix", "Mezcla seca", 0, 1.0, 0.02, fx.widener.dryMix, { def: 0.8, tooltip: "Proporción de señal directa" })}
        </div>
      </div>
      <div class="fx-footnote">Efecto Haas + diafonía cruzada para abrir la escena en audífonos y bocinas.</div>
    `;
  } else {
    const pitchSteps = [-4, -2, -1, 0, 1, 2, 4];
    tabBodyHtml = `
      <div class="fx-toolbar">
        <label class="fx-check">
          <input type="checkbox" data-fx-toggle="pitch.enabled" ${fx.pitch.enabled ? "checked" : ""} />
          <span>Habilitar ajuste de tono</span>
        </label>
        <div class="fx-toolbar-actions">
          <button class="fx-mini-btn" data-fx-reset="pitch" title="Volver a 0 semitonos"><i class="fa-solid fa-rotate-left" aria-hidden="true"></i> Reset</button>
        </div>
      </div>
      <div class="fx-pitch-layout ${!fx.pitch.enabled ? "is-disabled" : ""}">
        ${renderFader("pitch.semitones", "Ajustar tono", -12, 12, 0.5, fx.pitch.semitones, {
          def: 0.0,
          extraClass: "fx-fader-pitch",
          tooltip: "Desplazamiento tonal en semitonos (-12 a +12)",
        })}
        <div class="fx-pitch-side">
          <p class="fx-pitch-desc">Cambia la tonalidad en tiempo real <strong>sin alterar la velocidad</strong> de la canción (motor AudioWorklet).</p>
          <div class="preset-chips">
            ${pitchSteps
              .map(
                (st) =>
                  `<button class="preset-chip ${Math.abs((Number(fx.pitch.semitones) || 0) - st) < 0.01 ? "active" : ""}" data-pitch-step="${st}">${st > 0 ? `+${st}` : st} st</button>`
              )
              .join("")}
          </div>
        </div>
      </div>
      <div class="fx-footnote">Rango: -12 a +12 semitonos (±1 octava completa).</div>
    `;
  }

  container.innerHTML = `
    <div class="studio-card">
      <h4>Visualizador en vivo</h4>
      <canvas class="visualizer-canvas" id="panel-visualizer"></canvas>
    </div>

    <div class="studio-card fx-studio-card">
      <div class="studio-card-head-row">
        <div class="fx-head-title">
          <h4>Efectos de audio</h4>
          ${activeCount > 0 ? `<span class="fx-active-badge">${activeCount} ${activeCount === 1 ? "activo" : "activos"}</span>` : ""}
        </div>
        ${
          activeCount > 0
            ? `<button class="section-link" data-fx-disable-all="1"><i class="fa-solid fa-power-off" aria-hidden="true"></i> Apagar</button>`
            : ""
        }
      </div>

      <div class="fx-module-nav">
        <button class="fx-nav-arrow" data-fx-step="-1" title="Efecto anterior" aria-label="Efecto anterior">
          <i class="fa-solid fa-chevron-left" aria-hidden="true"></i>
        </button>
        <div class="fx-module-select-wrap">
          <select id="fx-module-select" class="fx-module-select" data-fx-select="1" aria-label="Seleccionar efecto de audio">
            ${fxTabs
              .map(
                (t, idx) =>
                  `<option value="${t.id}" ${activeTab === t.id ? "selected" : ""}>${idx + 1}/5 • ${t.label}${t.active ? " ●" : ""}</option>`
              )
              .join("")}
          </select>
        </div>
        <button class="fx-nav-arrow" data-fx-step="1" title="Siguiente efecto" aria-label="Siguiente efecto">
          <i class="fa-solid fa-chevron-right" aria-hidden="true"></i>
        </button>
      </div>

      <div class="fx-panel" role="tabpanel">
        ${tabBodyHtml}
      </div>
    </div>

    <div class="studio-card">
      <div class="studio-card-head-row" style="margin-bottom:10px">
        <div class="fx-head-title">
          <h4>Velocidad de reproducción</h4>
          <span class="fx-active-badge" id="speed-val-badge">${Number(audioEngine.playbackRate || 1).toFixed(2)}x</span>
        </div>
        ${
          Math.abs((Number(audioEngine.playbackRate) || 1) - 1.0) > 0.01
            ? `<button class="fx-mini-btn" data-speed="1.0" title="Volver a 1.00x"><i class="fa-solid fa-rotate-left" aria-hidden="true"></i> 1x</button>`
            : ""
        }
      </div>
      <div class="speed-slider-row">
        <span class="speed-bound">0.5x</span>
        <input type="range" class="speed-range" min="0.5" max="2.0" step="0.05" value="${audioEngine.playbackRate}" data-speed-slider="1" data-fx-default="1.0" aria-label="Velocidad de reproducción" />
        <span class="speed-bound">2.0x</span>
      </div>
      <div class="preset-chips" style="margin-bottom:10px">
        ${speeds
          .map(
            (s) => `<button class="preset-chip ${Math.abs(audioEngine.playbackRate - s) < 0.01 ? "active" : ""}" data-speed="${s}">${s}x</button>`
          )
          .join("")}
      </div>
      <label class="fx-check" title="Si se activa, la altura tonal sube o baja junto con la velocidad (estilo vinilo/Nightcore o Slowed)">
        <input type="checkbox" data-speed-pitch-shift="1" ${!audioEngine.preservesPitch ? "checked" : ""} />
        <span>Ajustar tono al cambiar velocidad</span>
      </label>
    </div>

    <div class="studio-card">
      <h4>Temporizador (${esc(audioEngine.sleepLabel)})</h4>
      <div class="preset-chips">
        ${timers
          .map(
            (t) => `<button class="preset-chip ${audioEngine.sleepLabel === t.l ? "active" : ""}" data-sleep="${t.v}">${t.l}</button>`
          )
          .join("")}
      </div>
    </div>
  `;

  audioEngine.registerVisualizer($("#panel-visualizer", container));
}

function openSaveEqPresetModal() {
  openModal(`
    <div class="modal-header">
      <h3>Guardar Preset de Ecualizador (10 Bandas)</h3>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <p style="font-size:0.78rem;color:var(--text-secondary);margin-bottom:12px;line-height:1.5">
      Curva actual: <strong>${audioEngine.eqGains.map((g, i) => `${EQ_LABELS[i]} ${g > 0 ? "+" : ""}${Number(g || 0).toFixed(1)}dB`).join(" • ")}</strong>
    </p>
    <form id="form-save-eq">
      <div class="form-field">
        <label>Nombre del preset</label>
        <input type="text" id="eq-preset-name" required placeholder="Ej. Audífonos Sony, Auto, Metal..." maxlength="28" />
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px">
        <button type="button" class="pill-btn ghost-pill" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="pill-btn accent-pill">Guardar Preset</button>
      </div>
    </form>
  `);
  $("#eq-preset-name").focus();
  $("#form-save-eq").onsubmit = async (e) => {
    e.preventDefault();
    const name = $("#eq-preset-name").value.trim();
    if (!name) return;
    if (EQ_PRESETS[name] || name.toLowerCase() === "personalizado") {
      showToast("Usa un nombre diferente a los presets integrados");
      return;
    }
    const existing = { ...(state.settings.custom_eq_presets || {}) };
    if (!existing[name] && Object.keys(existing).length >= 20) {
      showToast("Máximo 20 presets personalizados");
      return;
    }
    const gains = audioEngine.eqGains.map((g) => Math.max(-20, Math.min(20, Number(g) || 0)));
    existing[name] = gains;
    state.settings.custom_eq_presets = existing;
    state.settings.eq_preset = name;
    state.settings.eq_gains = gains;
    audioEngine.setCustomPresets(existing);
    audioEngine.applyPreset(name);
    closeModal();
    renderRightPanelIfOpen();
    renderFsExtraIfOpen();
    showToast(`✓ Preset "${name}" guardado`);
    API.saveSettings({ custom_eq_presets: existing, eq_preset: name, eq_gains: gains }).catch(() => {});
  };
}

// --------------------------------------------------------------------------
// Modals (Playlists, Add to Playlist, QR Connect Mobile)
// --------------------------------------------------------------------------

let _modalCleanup = null;

function openModal(html, onClose = null) {
  if (typeof _modalCleanup === "function") {
    try {
      _modalCleanup();
    } catch (_) {}
  }
  _modalCleanup = typeof onClose === "function" ? onClose : null;
  const overlay = $("#modal-overlay");
  $("#modal-card").innerHTML = html;
  overlay.hidden = false;
}

function closeModal() {
  if (typeof _modalCleanup === "function") {
    try {
      _modalCleanup();
    } catch (_) {}
    _modalCleanup = null;
  }
  $("#modal-overlay").hidden = true;
}

function maybeShowTelemetryConsentModal() {
  if (!state.settings || state.settings.telemetry_notice_seen) return;
  const isProd = (state.settings.telemetry_channel || "beta") === "prod";
  const title = isProd
    ? "Ayúdanos a mejorar DSoundPro"
    : "Telemetría de pruebas (Beta) activada";
  const bodyText = isProd
    ? "La telemetría está <strong>desactivada por defecto</strong>. Si deseas activarla, DSoundPro enviará únicamente reportes técnicos anónimos de errores para detectar y corregir bugs más rápido."
    : "Esta versión de pruebas tiene activado por defecto el envío anónimo de errores y diagnóstico hacia el servidor de telemetría para detectar bugs y mejorar la estabilidad. Puedes desactivarlo ahora o en cualquier momento desde <strong>Configuración → Sistema</strong>.";
  const primaryLabel = isProd ? "Activar telemetría" : "Entendido (mantener activa)";
  const secondaryLabel = isProd ? "No, gracias" : "Desactivar ahora";

  openModal(`
    <div class="modal-header">
      <h3><i class="fa-solid fa-shield-halved" aria-hidden="true"></i> ${title}</h3>
    </div>
    <p style="color:var(--text-muted);line-height:1.5;margin:8px 0 12px">${bodyText}</p>
    <div style="background:rgba(255,255,255,0.04);border:1px solid var(--border);border-radius:10px;padding:10px 12px;font-size:0.86rem;color:var(--text-muted);margin-bottom:16px">
      <strong>Privacidad garantizada:</strong> Nunca se envían tus canciones, historial musical, nombres de archivos locales, rutas personales, IPs ni tokens de sesión.
    </div>
    <div style="display:flex;justify-content:flex-end;gap:10px;flex-wrap:wrap">
      <button type="button" class="pill-btn ghost-pill" id="btn-tel-consent-disable">${secondaryLabel}</button>
      <button type="button" class="pill-btn accent-pill" id="btn-tel-consent-enable">${primaryLabel}</button>
    </div>
  `);

  const saveChoice = async (enableFlag) => {
    state.settings.telemetry_enabled = enableFlag;
    state.settings.telemetry_notice_seen = true;
    if (window.DSoundTelemetry) window.DSoundTelemetry.setEnabled(enableFlag);
    closeModal();
    try {
      await API.saveSettings({
        telemetry_enabled: enableFlag,
        telemetry_notice_seen: true,
      });
      showToast(enableFlag ? "Telemetría anónima activada" : "Telemetría desactivada");
    } catch (_) {}
  };

  const btnEnable = $("#btn-tel-consent-enable");
  const btnDisable = $("#btn-tel-consent-disable");
  if (btnEnable) btnEnable.onclick = () => saveChoice(true);
  if (btnDisable) btnDisable.onclick = () => saveChoice(false);
}

function openBugReportModal() {
  openModal(`
    <div class="modal-header">
      <h3><i class="fa-solid fa-bug" aria-hidden="true"></i> Reportar un problema</h3>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <form id="form-bug-report">
      <div class="form-field">
        <label>Categoría</label>
        <select id="bug-category" class="styled-select" style="width:100%">
          <option value="audio">Reproducción / Audio / Ecualizador</option>
          <option value="download">Descargas MP3 / M4A</option>
          <option value="ui">Interfaz / Navegación</option>
          <option value="network">Búsqueda / Catálogo / Red</option>
          <option value="other">Otro problema</option>
        </select>
      </div>
      <div class="form-field">
        <label>¿Qué ocurrió? (pasos para reproducirlo)</label>
        <textarea id="bug-description" rows="4" required minlength="3" maxlength="2000" placeholder="Ej. Al reproducir una playlist en modo aleatorio se detuvo al cambiar de canción..."></textarea>
      </div>
      <p style="font-size:0.82rem;color:var(--text-muted);margin:6px 0 14px">
        Se adjuntará automáticamente la versión de DSoundPro, plataforma, versión de yt-dlp y las últimas acciones de interfaz (sin datos personales).
      </p>
      <div style="display:flex;justify-content:flex-end;gap:8px">
        <button type="button" class="pill-btn ghost-pill" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="pill-btn accent-pill" id="btn-bug-submit">Enviar reporte</button>
      </div>
    </form>
  `);
  $("#bug-description")?.focus();
  $("#form-bug-report").onsubmit = async (e) => {
    e.preventDefault();
    const category = $("#bug-category").value;
    const description = $("#bug-description").value.trim();
    if (description.length < 3) return;
    const submitBtn = $("#btn-bug-submit");
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Enviando...";
    }
    try {
      const breadcrumbs = window.DSoundTelemetry ? window.DSoundTelemetry.getBreadcrumbs() : [];
      const client_meta = window.DSoundTelemetry ? window.DSoundTelemetry.buildClientMeta() : {};
      const res = await API.submitBugReport({ category, description, breadcrumbs, client_meta });
      closeModal();
      if (res.forwarded) {
        showToast("✓ Reporte enviado. ¡Gracias por ayudar a mejorar DSoundPro!");
      } else {
        showToast("Reporte registrado localmente (activa la telemetría y configura un DSN para enviarlo)");
      }
    } catch (err) {
      showToast(`Error enviando reporte: ${err.message}`);
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = "Enviar reporte";
      }
    }
  };
}

function openConfirmModal({ title = "Confirmar", message = "", confirmLabel = "Confirmar", cancelLabel = "Cancelar", danger = false } = {}) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (val) => {
      if (settled) return;
      settled = true;
      resolve(val);
    };
    openModal(
      `
      <div class="modal-header">
        <h3>${esc(title)}</h3>
        <button class="icon-btn-sm" id="btn-confirm-x" aria-label="Cerrar">&times;</button>
      </div>
      <p style="font-size:0.88rem;color:var(--text-secondary);line-height:1.5;margin-bottom:18px">${esc(message)}</p>
      <div style="display:flex;justify-content:flex-end;gap:8px">
        <button type="button" class="pill-btn ghost-pill" id="btn-confirm-cancel">${esc(cancelLabel)}</button>
        <button type="button" class="pill-btn ${danger ? "danger-pill" : "accent-pill"}" id="btn-confirm-ok">${esc(confirmLabel)}</button>
      </div>
    `,
      () => finish(false)
    );
    const cancelBtn = $("#btn-confirm-cancel");
    const okBtn = $("#btn-confirm-ok");
    const xBtn = $("#btn-confirm-x");
    if (cancelBtn) {
      cancelBtn.onclick = () => {
        finish(false);
        closeModal();
      };
      if (danger) cancelBtn.focus();
    }
    if (xBtn) {
      xBtn.onclick = () => {
        finish(false);
        closeModal();
      };
    }
    if (okBtn) {
      okBtn.onclick = () => {
        finish(true);
        closeModal();
      };
      if (!danger) okBtn.focus();
    }
  });
}

function openCreatePlaylistModal() {
  openModal(`
    <div class="modal-header">
      <h3>Nueva Playlist</h3>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <form id="form-new-pl">
      <div class="form-field">
        <label>Nombre</label>
        <input type="text" id="pl-name-in" required placeholder="Ej. Roadtrip 2026" maxlength="80" />
      </div>
      <div class="form-field">
        <label>Descripción (opcional)</label>
        <textarea id="pl-desc-in" rows="2" placeholder="Describe el mood de tu playlist..."></textarea>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:16px;flex-wrap:wrap">
        <button type="button" class="section-link" id="btn-switch-import-yt">📺 Importar desde YouTube</button>
        <div style="display:flex;gap:8px">
          <button type="button" class="pill-btn ghost-pill" onclick="closeModal()">Cancelar</button>
          <button type="submit" class="pill-btn accent-pill">Crear Playlist</button>
        </div>
      </div>
    </form>
  `);
  $("#pl-name-in").focus();
  $("#btn-switch-import-yt").onclick = openImportYoutubePlaylistModal;
  $("#form-new-pl").onsubmit = async (e) => {
    e.preventDefault();
    const name = $("#pl-name-in").value.trim();
    const desc = $("#pl-desc-in").value.trim();
    if (!name) return;
    const res = await API.createPlaylist(name, desc);
    closeModal();
    await refreshSidebarAndMeta();
    showToast(`Playlist "${name}" creada`);
    navigate("playlist", { playlistId: res.playlist.id });
  };
}

function openImportYoutubePlaylistModal() {
  openModal(`
    <div class="modal-header">
      <h3>Importar Playlist</h3>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <div class="modal-tabs" role="tablist">
      <button type="button" class="modal-tab-btn active" data-imp-tab="url"><i class="fa-solid fa-link" aria-hidden="true"></i> Por Enlace</button>
      <button type="button" class="modal-tab-btn" data-imp-tab="csv"><i class="fa-solid fa-file-csv" aria-hidden="true"></i> Archivo CSV / Texto</button>
    </div>

    <div id="imp-panel-url">
      <p style="font-size:0.82rem;color:var(--text-secondary);margin-bottom:12px">
        Pega el enlace público de cualquier playlist o álbum de <strong>Spotify</strong>, <strong>Deezer</strong> o <strong>YouTube / YouTube Music</strong> (hasta 300 canciones).
      </p>
      <form id="form-import-yt-pl">
        <div class="form-field">
          <label>URL de Spotify, Deezer o YouTube</label>
          <input type="url" id="yt-pl-url" required placeholder="https://open.spotify.com/playlist/... o deezer.com o youtube.com" />
        </div>
        <div class="form-field">
          <label>Nombre personalizado (opcional)</label>
          <input type="text" id="yt-pl-name" placeholder="Dejar vacío para usar el título original" maxlength="80" />
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px">
          <button type="button" class="pill-btn ghost-pill" onclick="closeModal()">Cancelar</button>
          <button type="submit" class="pill-btn accent-pill" id="btn-submit-yt-pl">Importar</button>
        </div>
      </form>
    </div>

    <div id="imp-panel-csv" hidden>
      <p style="font-size:0.82rem;color:var(--text-secondary);margin-bottom:12px">
        Importa playlists completas de <strong>300 canciones sin límite</strong> (incluso privadas o con cuenta Spotify Free vía Exportify) subiendo un <code>.csv</code> / <code>.txt</code> o pegando líneas <em>Artista - Canción</em>.
      </p>
      <form id="form-import-csv-pl">
        <div class="form-field">
          <label>Archivo CSV o TXT (opcional si pegas la lista abajo)</label>
          <label class="csv-file-picker" for="csv-pl-file">
            <i class="fa-solid fa-file-csv" aria-hidden="true"></i>
            <span id="csv-file-label">Seleccionar archivo .csv o .txt...</span>
          </label>
          <input type="file" id="csv-pl-file" accept=".csv,.txt,text/csv,text/plain" hidden />
        </div>
        <div class="form-field">
          <label>O pega aquí tu lista de canciones</label>
          <textarea id="csv-pl-text" class="csv-textarea" rows="4" placeholder="Evanescence - Bring Me To Life&#10;Tame Impala - Let It Happen&#10;..."></textarea>
        </div>
        <div class="form-field">
          <label>Nombre de la playlist</label>
          <input type="text" id="csv-pl-name" placeholder="Ej. Mi Playlist Spotify" maxlength="80" />
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px">
          <button type="button" class="pill-btn ghost-pill" onclick="closeModal()">Cancelar</button>
          <button type="submit" class="pill-btn accent-pill" id="btn-submit-csv-pl">Importar CSV</button>
        </div>
      </form>
    </div>
  `);

  $$("[data-imp-tab]").forEach((tabBtn) => {
    tabBtn.onclick = () => {
      const target = tabBtn.dataset.impTab;
      $$("[data-imp-tab]").forEach((b) => b.classList.toggle("active", b.dataset.impTab === target));
      $("#imp-panel-url").hidden = target !== "url";
      $("#imp-panel-csv").hidden = target !== "csv";
    };
  });

  $("#yt-pl-url").focus();
  $("#form-import-yt-pl").onsubmit = async (e) => {
    e.preventDefault();
    const url = $("#yt-pl-url").value.trim();
    const name = $("#yt-pl-name").value.trim();
    const btn = $("#btn-submit-yt-pl");
    if (!url) return;
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i> Emparejando...`;
    showToast("Importando playlist y buscando portadas HD (puede tardar unos segundos)...");
    try {
      const res = await API.importYoutubePlaylist(url, name);
      closeModal();
      await refreshSidebarAndMeta();
      const tracksImp = res.playlist?.tracks || [];
      const withArt = tracksImp.filter((t) => Boolean(t.cover_url)).length;
      const artNote = tracksImp.length ? ` • ${withArt}/${tracksImp.length} con portada` : "";
      showToast(`✓ Playlist importada (${res.imported_count || tracksImp.length} canciones${artNote})`);
      if (res.playlist?.id) navigate("playlist", { playlistId: res.playlist.id });
    } catch (err) {
      btn.disabled = false;
      btn.textContent = "Importar";
      showToast(`Error importando playlist: ${err.message}`);
    }
  };

  let loadedCsvText = "";
  let loadedCsvFilename = "";
  const fileInput = $("#csv-pl-file");
  if (fileInput) {
    fileInput.onchange = async () => {
      const f = fileInput.files?.[0];
      if (!f) return;
      loadedCsvFilename = f.name || "playlist.csv";
      $("#csv-file-label").textContent = `${loadedCsvFilename} (${Math.max(1, Math.round(f.size / 1024))} KB)`;
      try {
        loadedCsvText = await f.text();
        if (!$("#csv-pl-name").value.trim() && loadedCsvFilename) {
          $("#csv-pl-name").value = loadedCsvFilename.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim().slice(0, 80);
        }
      } catch (_) {
        showToast("No se pudo leer el archivo seleccionado");
      }
    };
  }

  $("#form-import-csv-pl").onsubmit = async (e) => {
    e.preventDefault();
    const pasted = ($("#csv-pl-text")?.value || "").trim();
    const content = loadedCsvText.trim() || pasted;
    if (!content) {
      showToast("Selecciona un archivo CSV/TXT o pega una lista de canciones");
      return;
    }
    const name = ($("#csv-pl-name")?.value || "").trim();
    const btn = $("#btn-submit-csv-pl");
    btn.disabled = true;
    btn.textContent = "Importando...";
    showToast("Emparejando canciones del CSV, esto puede tardar unos segundos...");
    try {
      const res = await API.importCsvPlaylist(content, loadedCsvFilename, name);
      closeModal();
      await refreshSidebarAndMeta();
      showToast(`✓ Playlist CSV importada (${res.imported_count || 0} canciones)`);
      if (res.playlist?.id) navigate("playlist", { playlistId: res.playlist.id });
    } catch (err) {
      btn.disabled = false;
      btn.textContent = "Importar CSV";
      showToast(`Error importando CSV: ${err.message}`);
    }
  };
}

async function openTrackVersionsModal(track) {
  if (!track) return;
  openModal(`
    <div class="modal-header">
      <div>
        <h3>Versiones alternativas</h3>
        <div style="font-size:0.78rem;color:var(--text-secondary);margin-top:2px">${esc(track.title)} — ${esc(track.artist)}</div>
      </div>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <p style="font-size:0.78rem;color:var(--text-secondary);margin-bottom:10px">
      Si sonó una versión acústica, remix, en vivo o distinta a la que buscabas, elige aquí la fuente exacta (quedará guardada para esta canción).
    </p>
    <div id="versions-host" class="version-list">
      <div class="version-loading"><div class="mini-spinner"></div> Buscando versiones disponibles...</div>
    </div>
  `);

  const host = $("#versions-host");
  try {
    const res = await API.getTrackVersions(track);
    if (!host || !host.isConnected) return;
    const versions = res.versions || [];
    if (!versions.length) {
      host.innerHTML = `<div class="empty-state" style="padding:20px 10px"><p>No encontramos versiones alternativas en este momento.</p></div>`;
      return;
    }
    host.innerHTML = versions
      .map(
        (v, idx) => `
      <button type="button" class="version-row ${v.is_active ? "active" : ""}" data-ver-idx="${idx}">
        <img class="version-thumb" src="${esc(v.thumbnail || track.cover_url || FALLBACK_COVER)}" alt="" loading="lazy" />
        <div class="version-meta">
          <div class="version-title">${esc(v.title)}</div>
          <div class="version-sub">
            <span class="version-badge">${esc(v.badge || "Audio")}</span>
            <span>${esc(v.channel)}</span>
            ${v.duration ? `<span>• ${fmtTime(v.duration)}</span>` : ""}
          </div>
        </div>
        ${v.is_active ? `<span class="version-active-tag"><i class="fa-solid fa-check" aria-hidden="true"></i> Activa</span>` : `<i class="fa-solid fa-play" style="color:var(--text-muted);font-size:0.82rem" aria-hidden="true"></i>`}
      </button>`
      )
      .join("");

    $$("[data-ver-idx]", host).forEach((btn) => {
      btn.onclick = async () => {
        const chosen = versions[Number(btn.dataset.verIdx)];
        if (!chosen) return;
        btn.disabled = true;
        try {
          await API.selectTrackSource(track, chosen.youtube_id, chosen.title);
          track.youtube_id = chosen.youtube_id;
          const reg = state.trackMap.get(track.id);
          if (reg) reg.youtube_id = chosen.youtube_id;
          state.queue.forEach((qt) => {
            if (qt.id === track.id) qt.youtube_id = chosen.youtube_id;
          });
          if (state.currentTrack && state.currentTrack.id === track.id) {
            state.currentTrack.youtube_id = chosen.youtube_id;
          }
          closeModal();
          showToast(`✓ Versión aplicada: ${chosen.badge || "Seleccionada"}`);
          const isCurrent = state.currentTrack && state.currentTrack.id === track.id;
          const resumeAt = isCurrent && audio.currentTime > 3 ? Math.floor(audio.currentTime) : 0;
          playTrack(track, isCurrent ? null : undefined, {
            fromQueueJump: isCurrent,
            skipCheckBypass: true,
            startAt: resumeAt,
            cacheBust: `${chosen.youtube_id}_${Date.now()}`,
          });
        } catch (err) {
          btn.disabled = false;
          showToast(`No se pudo cambiar versión: ${err.message}`);
        }
      };
    });
  } catch (err) {
    if (host && host.isConnected) {
      host.innerHTML = `<div class="empty-state" style="padding:18px 10px"><p>Error buscando versiones: ${esc(err.message)}</p></div>`;
    }
  }
}

function openEditTrackMetadataModal(track) {
  if (!track) return;
  openModal(`
    <div class="modal-header">
      <h3>Editar Metadatos</h3>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <form id="form-edit-track-meta">
      <div class="form-field">
        <label>Título</label>
        <input type="text" id="meta-track-title" required maxlength="160" value="${esc(track.title || "")}" />
      </div>
      <div class="form-field">
        <label>Artista</label>
        <input type="text" id="meta-track-artist" required maxlength="160" value="${esc(track.artist || "")}" />
      </div>
      <div class="form-field">
        <label>Álbum (opcional)</label>
        <input type="text" id="meta-track-album" maxlength="160" value="${esc(track.album || "")}" />
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px">
        <button type="button" class="pill-btn ghost-pill" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="pill-btn accent-pill" id="btn-save-track-meta">Guardar</button>
      </div>
    </form>
  `);
  $("#meta-track-title").focus();
  $("#form-edit-track-meta").onsubmit = async (e) => {
    e.preventDefault();
    const title = $("#meta-track-title").value.trim();
    const artist = $("#meta-track-artist").value.trim();
    const album = $("#meta-track-album").value.trim();
    if (!title || !artist) return;
    const btn = $("#btn-save-track-meta");
    btn.disabled = true;
    try {
      const res = await API.updateTrackMetadata(track.id, title, artist, album);
      const updated = res?.track || { ...track, title, artist, album };
      Object.assign(track, updated);
      registerTrack(updated);
      if (state.currentTrack && state.currentTrack.id === track.id) {
        Object.assign(state.currentTrack, updated);
        updatePlayerMetaUI();
      }
      state.queue.forEach((qt) => {
        if (qt.id === track.id) Object.assign(qt, updated);
      });
      closeModal();
      showToast("✓ Metadatos actualizados");
      await refreshSidebarAndMeta();
      renderCurrentView();
    } catch (err) {
      btn.disabled = false;
      showToast(`No se pudo guardar: ${err.message}`);
    }
  };
}

async function openLocalFoldersModal(downloadsContainer = null) {
  openModal(`
    <div class="modal-header">
      <h3>Carpetas de Música Local</h3>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <p style="font-size:0.82rem;color:var(--text-secondary);margin-bottom:12px">
      Elige exactamente qué carpetas del teléfono leerá DSoundPro. Las carpetas de WhatsApp, grabaciones o tonos están desmarcadas por defecto.
    </p>
    <div id="local-folders-list" style="max-height:52vh;overflow-y:auto;display:flex;flex-direction:column;gap:8px;margin-bottom:14px">
      <div style="text-align:center;padding:18px;color:var(--text-muted)">Buscando carpetas con audio...</div>
    </div>
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
      <button type="button" class="pill-btn ghost-pill" id="btn-folders-music-only">Solo Música</button>
      <div style="display:flex;gap:8px">
        <button type="button" class="pill-btn ghost-pill" onclick="closeModal()">Cancelar</button>
        <button type="button" class="pill-btn accent-pill" id="btn-folders-save">Guardar y escanear</button>
      </div>
    </div>
  `);

  const listEl = $("#local-folders-list");
  try {
    const res = await API.getLocalFolders();
    const folders = res.folders || [];
    const selectedSet = new Set((res.selected_folders || []).map((p) => String(p).toLowerCase()));
    if (!folders.length) {
      listEl.innerHTML = `<div style="text-align:center;padding:16px;color:var(--text-muted)">No se encontraron carpetas con audio en el teléfono. Verifica los permisos de almacenamiento.</div>`;
      return;
    }
    listEl.innerHTML = folders
      .map((f) => {
        const checked = selectedSet.has(String(f.path).toLowerCase());
        const badge = f.is_noise
          ? `<span style="font-size:0.7rem;padding:2px 6px;border-radius:999px;background:rgba(255,107,107,0.16);color:#ff8a8a;margin-left:6px">Audios / Mensajería</span>`
          : "";
        return `
          <label class="sync-checkbox-row" style="padding:10px 12px;border-radius:10px;background:rgba(255,255,255,0.04);border:1px solid rgba(255,255,255,0.07);align-items:center;cursor:pointer">
            <input type="checkbox" class="local-folder-cb" value="${esc(f.path)}" data-is-noise="${f.is_noise ? "1" : "0"}" ${checked ? "checked" : ""} />
            <span style="flex:1;min-width:0;display:flex;flex-direction:column;gap:2px">
              <span style="font-weight:600;font-size:0.86rem;word-break:break-word">${esc(f.label || f.path)}${badge}</span>
              <span style="font-size:0.74rem;color:var(--text-muted)">${Number(f.count || 0)} archivo(s) de audio</span>
            </span>
          </label>`;
      })
      .join("");

    $("#btn-folders-music-only").onclick = () => {
      $$(".local-folder-cb", listEl).forEach((cb) => {
        const isNoise = cb.dataset.isNoise === "1";
        const val = cb.value.toLowerCase();
        cb.checked = !isNoise && (val.includes("/music") || val.includes("dsoundpro"));
      });
    };

    $("#btn-folders-save").onclick = async () => {
      const btn = $("#btn-folders-save");
      const chosen = $$(".local-folder-cb", listEl)
        .filter((cb) => cb.checked)
        .map((cb) => cb.value);
      btn.disabled = true;
      btn.textContent = "Aplicando...";
      try {
        const saved = await API.saveLocalFolders(chosen);
        closeModal();
        showToast(
          `✓ Carpetas guardadas (${chosen.length}): ${saved.scanned_count || 0} agregada(s), ${saved.pruned_count || 0} ocultada(s)`
        );
        await refreshSidebarAndMeta();
        if (downloadsContainer) await renderDownloadsView(downloadsContainer);
        else if (state.view === "downloads") renderCurrentView();
      } catch (err) {
        btn.disabled = false;
        btn.textContent = "Guardar y escanear";
        showToast(`Error guardando carpetas: ${err.message}`);
      }
    };
  } catch (err) {
    listEl.innerHTML = `<div style="text-align:center;padding:16px;color:#ff8a8a">No se pudieron leer las carpetas: ${esc(err.message)}</div>`;
  }
}

function openWifiSyncModal() {
  let qrStream = null;
  let qrRaf = 0;
  let qrActive = false;

  const stopQrCamera = () => {
    qrActive = false;
    if (qrRaf) {
      cancelAnimationFrame(qrRaf);
      qrRaf = 0;
    }
    if (qrStream) {
      try {
        qrStream.getTracks().forEach((t) => t.stop());
      } catch (_) {}
      qrStream = null;
    }
    const vid = $("#sync-qr-video");
    if (vid) {
      vid.srcObject = null;
      vid.hidden = true;
    }
    const ret = $("#sync-qr-reticle");
    if (ret) ret.hidden = true;
    const ph = $("#sync-qr-placeholder");
    if (ph) ph.hidden = false;
    const camBtn = $("#btn-sync-start-cam");
    if (camBtn) {
      camBtn.innerHTML = `<i class="fa-solid fa-camera" aria-hidden="true"></i> Abrir cámara`;
    }
  };

  openModal(
    `
    <div class="modal-header">
      <h3>Sincronizar Perfil por Wi-Fi</h3>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <p style="font-size:0.82rem;color:var(--text-secondary);margin-bottom:12px">
      Importa tus Me Gusta, playlists, algoritmo de gustos y tema desde otro dispositivo en la misma red Wi-Fi.
      En el dispositivo origen pulsa <strong>Celular (QR)</strong> para mostrar el código QR o URL.
    </p>
    <div class="modal-tabs" role="tablist">
      <button type="button" class="modal-tab-btn active" data-sync-tab="qr" role="tab" aria-selected="true">
        <i class="fa-solid fa-qrcode" aria-hidden="true"></i> Escanear QR
      </button>
      <button type="button" class="modal-tab-btn" data-sync-tab="url" role="tab" aria-selected="false">
        <i class="fa-solid fa-link" aria-hidden="true"></i> URL manual
      </button>
    </div>

    <div id="sync-panel-qr">
      <div class="qr-scanner-stage">
        <video id="sync-qr-video" playsinline muted hidden></video>
        <div class="qr-scanner-reticle" id="sync-qr-reticle" hidden></div>
        <div class="qr-scanner-placeholder" id="sync-qr-placeholder">
          <i class="fa-solid fa-qrcode" style="font-size:2rem;color:var(--accent-bright)" aria-hidden="true"></i>
          <span id="sync-qr-status">Apunta la cámara al código QR de DSoundPro en tu PC o sube una captura.</span>
        </div>
        <canvas id="sync-qr-canvas" hidden></canvas>
      </div>
      <div class="qr-scanner-actions">
        <button type="button" class="pill-btn accent-pill" id="btn-sync-start-cam">
          <i class="fa-solid fa-camera" aria-hidden="true"></i> Abrir cámara
        </button>
        <button type="button" class="pill-btn ghost-pill" id="btn-sync-pick-qr-img">
          <i class="fa-solid fa-image" aria-hidden="true"></i> Desde foto / captura
        </button>
        <input type="file" id="sync-qr-file-input" accept="image/*" hidden />
      </div>
      <label class="sync-checkbox-row" style="margin-top:6px">
        <input type="checkbox" id="sync-include-downloads-qr" />
        <span>Transferir también archivos MP3/M4A descargados por Wi-Fi</span>
      </label>
    </div>

    <form id="form-wifi-sync" hidden>
      <div class="form-field">
        <label>URL de DSoundPro origen (incluye ?token=... o puerto)</label>
        <input type="url" id="sync-server-url" required placeholder="http://192.168.0.105:8765" />
      </div>
      <div class="form-field">
        <label>Token de sesión (opcional si ya viene en la URL)</label>
        <input type="text" id="sync-server-token" placeholder="Ej. abcd1234..." autocomplete="off" />
      </div>
      <label class="sync-checkbox-row">
        <input type="checkbox" id="sync-include-downloads" />
        <span>Transferir también archivos MP3/M4A descargados por Wi-Fi</span>
      </label>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px">
        <button type="button" class="pill-btn ghost-pill" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="pill-btn accent-pill" id="btn-submit-wifi-sync">Sincronizar ahora</button>
      </div>
    </form>
  `,
    stopQrCamera
  );

  const panelQr = $("#sync-panel-qr");
  const formUrl = $("#form-wifi-sync");
  const urlInput = $("#sync-server-url");
  const tokInput = $("#sync-server-token");
  const dlCbUrl = $("#sync-include-downloads");
  const dlCbQr = $("#sync-include-downloads-qr");
  const statusEl = $("#sync-qr-status");

  if (dlCbQr && dlCbUrl) {
    dlCbQr.onchange = () => {
      dlCbUrl.checked = dlCbQr.checked;
    };
    dlCbUrl.onchange = () => {
      dlCbQr.checked = dlCbUrl.checked;
    };
  }

  const switchSyncTab = (tab) => {
    $$("[data-sync-tab]").forEach((b) => {
      const act = b.dataset.syncTab === tab;
      b.classList.toggle("active", act);
      b.setAttribute("aria-selected", String(act));
    });
    if (tab === "qr") {
      panelQr.hidden = false;
      formUrl.hidden = true;
    } else {
      stopQrCamera();
      panelQr.hidden = true;
      formUrl.hidden = false;
      urlInput?.focus();
    }
  };

  $$("[data-sync-tab]").forEach((b) => {
    b.onclick = () => switchSyncTab(b.dataset.syncTab);
  });

  const handleDecodedQr = (rawText) => {
    const decoded = String(rawText || "").trim();
    if (!decoded) return false;
    try {
      const parsed = new URL(decoded);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
        throw new Error("URL inválida");
      }
      const token = parsed.searchParams.get("token") || "";
      const cleanBase = `${parsed.protocol}//${parsed.host}`;
      stopQrCamera();
      triggerHaptic("success");
      urlInput.value = cleanBase;
      tokInput.value = token;
      switchSyncTab("url");
      showToast("✓ Código QR leído. Iniciando sincronización...");
      setTimeout(() => {
        if ($("#form-wifi-sync")) {
          formUrl.requestSubmit();
        }
      }, 220);
      return true;
    } catch (_) {
      if (statusEl) statusEl.textContent = "El QR escaneado no es un enlace de DSoundPro.";
      showToast("El QR no contiene una URL válida de DSoundPro");
      return false;
    }
  };

  const decodeCanvasQr = async (canvas, ctx) => {
    const w = canvas.width;
    const h = canvas.height;
    if (!w || !h) return "";
    if (typeof window.jsQR === "function") {
      const imgData = ctx.getImageData(0, 0, w, h);
      const code = window.jsQR(imgData.data, w, h, { inversionAttempts: "attemptBoth" });
      if (code && code.data) return code.data;
    }
    if ("BarcodeDetector" in window) {
      try {
        const det = new window.BarcodeDetector({ formats: ["qr_code"] });
        const found = await det.detect(canvas);
        if (found && found[0] && found[0].rawValue) return found[0].rawValue;
      } catch (_) {}
    }
    return "";
  };

  const startQrCamera = async () => {
    if (qrActive) {
      stopQrCamera();
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      if (statusEl) statusEl.textContent = "Cámara no disponible aquí. Usa 'Desde foto / captura' o 'URL manual'.";
      showToast("Cámara no disponible en este navegador");
      return;
    }
    const camBtn = $("#btn-sync-start-cam");
    const vid = $("#sync-qr-video");
    const ret = $("#sync-qr-reticle");
    const ph = $("#sync-qr-placeholder");
    const canvas = $("#sync-qr-canvas");
    const ctx = canvas.getContext("2d", { willReadFrequently: true });

    camBtn.disabled = true;
    camBtn.innerHTML = `<i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i> Abriendo...`;
    try {
      qrStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" }, width: { ideal: 960 }, height: { ideal: 720 } },
        audio: false,
      });
      vid.srcObject = qrStream;
      await vid.play();
      qrActive = true;
      ph.hidden = true;
      vid.hidden = false;
      ret.hidden = false;
      camBtn.disabled = false;
      camBtn.innerHTML = `<i class="fa-solid fa-stop" aria-hidden="true"></i> Detener cámara`;

      let lastCheck = 0;
      const scanLoop = async (ts) => {
        if (!qrActive) return;
        if (ts - lastCheck >= 220 && vid.readyState >= 2 && vid.videoWidth > 0) {
          lastCheck = ts;
          const maxW = 640;
          const scale = Math.min(1, maxW / vid.videoWidth);
          canvas.width = Math.round(vid.videoWidth * scale);
          canvas.height = Math.round(vid.videoHeight * scale);
          ctx.drawImage(vid, 0, 0, canvas.width, canvas.height);
          const decoded = await decodeCanvasQr(canvas, ctx);
          if (decoded && handleDecodedQr(decoded)) {
            return;
          }
        }
        qrRaf = requestAnimationFrame(scanLoop);
      };
      qrRaf = requestAnimationFrame(scanLoop);
    } catch (err) {
      stopQrCamera();
      camBtn.disabled = false;
      if (statusEl) {
        statusEl.textContent = "No se pudo abrir la cámara (verifica el permiso). Puedes usar 'Desde foto' o 'URL manual'.";
      }
      showToast(`No se pudo abrir la cámara: ${err.message || "permiso denegado"}`);
    }
  };

  $("#btn-sync-start-cam").onclick = startQrCamera;
  $("#btn-sync-pick-qr-img").onclick = () => $("#sync-qr-file-input").click();
  $("#sync-qr-file-input").onchange = async (ev) => {
    const file = ev.target.files?.[0];
    if (!file) return;
    try {
      const imgUrl = URL.createObjectURL(file);
      const img = new Image();
      await new Promise((resolve, reject) => {
        img.onload = resolve;
        img.onerror = reject;
        img.src = imgUrl;
      });
      URL.revokeObjectURL(imgUrl);
      const canvas = $("#sync-qr-canvas");
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      const maxDim = 1024;
      const scale = Math.min(1, maxDim / Math.max(img.width, img.height));
      canvas.width = Math.max(1, Math.round(img.width * scale));
      canvas.height = Math.max(1, Math.round(img.height * scale));
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      const decoded = await decodeCanvasQr(canvas, ctx);
      if (!decoded) {
        showToast("No se detectó ningún código QR en esa imagen");
      } else {
        handleDecodedQr(decoded);
      }
    } catch (_) {
      showToast("No se pudo leer la imagen seleccionada");
    } finally {
      ev.target.value = "";
    }
  };

  // On PC (without touch/Android), default to URL manual tab while keeping QR tab one click away
  if (!window.DSoundAndroid && window.innerWidth > 768) {
    switchSyncTab("url");
  }

  formUrl.onsubmit = async (e) => {
    e.preventDefault();
    const rawUrl = $("#sync-server-url").value.trim();
    const rawToken = $("#sync-server-token").value.trim();
    const includeDl = Boolean($("#sync-include-downloads")?.checked);
    const btn = $("#btn-submit-wifi-sync");
    if (!rawUrl) return;
    try {
      const u = new URL(rawUrl);
      const h = (u.hostname || "").toLowerCase();
      if (
        h === "localhost" ||
        h === "127.0.0.1" ||
        h === "::1" ||
        h === "0.0.0.0" ||
        u.host.toLowerCase() === window.location.host.toLowerCase()
      ) {
        showToast("No puedes sincronizar este dispositivo consigo mismo.");
        return;
      }
    } catch (_) {}
    btn.disabled = true;
    btn.textContent = includeDl ? "Sincronizando perfil y MP3..." : "Sincronizando...";
    try {
      const res = await API.syncPullFromServer(rawUrl, rawToken);
      let dlMsg = "";
      if (includeDl) {
        const dlRes = await API.syncPullDownloads(rawUrl, rawToken);
        dlMsg = `, ${dlRes.synced_count || 0} MP3 copiados`;
      }
      closeModal();
      state.forYouData = null;
      await syncAllAppData();
      updatePlayerMetaUI();
      showToast(`✓ Sincronizado (${res.likes_imported || 0} Me Gusta, ${res.playlists_imported || 0} playlists${dlMsg})`);
    } catch (err) {
      btn.disabled = false;
      btn.textContent = "Sincronizar ahora";
      showToast(`No se pudo sincronizar: ${err.message}`);
    }
  };
}

function openEditPlaylistModal(pl) {
  openModal(`
    <div class="modal-header">
      <h3>Editar Playlist</h3>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <form id="form-edit-pl">
      <div class="form-field">
        <label>Nombre</label>
        <input type="text" id="pl-edit-name" required value="${esc(pl.name)}" maxlength="80" />
      </div>
      <div class="form-field">
        <label>Descripción</label>
        <textarea id="pl-edit-desc" rows="2">${esc(pl.description || "")}</textarea>
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px">
        <button type="button" class="pill-btn ghost-pill" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="pill-btn accent-pill">Guardar</button>
      </div>
    </form>
  `);
  $("#form-edit-pl").onsubmit = async (e) => {
    e.preventDefault();
    await API.updatePlaylist(pl.id, $("#pl-edit-name").value.trim(), $("#pl-edit-desc").value.trim());
    closeModal();
    await refreshSidebarAndMeta();
    renderCurrentView();
    showToast("Playlist actualizada");
  };
}

function openAddToPlaylistModal(track) {
  openModal(`
    <div class="modal-header">
      <h3>Añadir a Playlist</h3>
      <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
    </div>
    <p style="font-size:0.84rem;color:var(--text-secondary);margin-bottom:14px">${esc(track.title)} — ${esc(track.artist)}</p>
    <div style="display:flex;flex-direction:column;gap:6px;margin-bottom:14px">
      ${state.playlists
        .map((pl) => {
          const already = Array.isArray(pl.track_ids) && pl.track_ids.includes(track.id);
          return `
        <button class="playlist-mini-item" data-pick-pl="${esc(pl.id)}" data-pl-has="${already ? "1" : "0"}">
          <div class="playlist-mini-art" style="background:${safeGradient(pl.cover_gradient)}">♫</div>
          <div class="playlist-mini-meta" style="flex:1;min-width:0">
            <span class="playlist-mini-title">${esc(pl.name)}</span>
            <span class="playlist-mini-sub">${pl.track_count || 0} canciones${already ? " • ✓ Ya añadida" : ""}</span>
          </div>
        </button>`;
        })
        .join("")}
    </div>
    <button class="pill-btn accent-pill" style="width:100%;justify-content:center" id="btn-modal-new-pl">+ Crear nueva playlist</button>
  `);

  $$("[data-pick-pl]", $("#modal-card")).forEach((btn) => {
    btn.onclick = async () => {
      if (btn.dataset.plHas === "1") {
        showToast("Esta canción ya está en esa playlist");
        return;
      }
      await API.addTrackToPlaylist(btn.dataset.pickPl, track);
      closeModal();
      await refreshSidebarAndMeta();
      showToast("Canción añadida a la playlist");
    };
  });
  $("#btn-modal-new-pl").onclick = () => {
    closeModal();
    openCreatePlaylistModal();
  };
}

async function openQrMobileModal() {
  openModal(`<div class="loading-splash"><div class="spinner"></div><p>Generando enlace móvil...</p></div>`);
  try {
    const info = await API.getNetworkInfo();
    openModal(`
      <div class="modal-header">
        <h3>Usar DSoundPro en tu Celular</h3>
        <button class="icon-btn-sm" onclick="closeModal()">&times;</button>
      </div>
      <div class="qr-box">
        <img src="/api/network/qr?t=${Date.now()}" alt="QR DSoundPro" />
        <p style="font-size:0.86rem;color:var(--text-secondary);line-height:1.45">
          Escanea este código con la cámara de tu <strong>Android o iPhone</strong> (conectado al mismo Wi-Fi) para abrir DSoundPro al instante.
        </p>
        <div class="url-copy-box">
          <span>${esc(info.mobile_url)}</span>
          <button class="pill-btn accent-pill" id="btn-copy-url" style="padding:5px 11px">Copiar</button>
        </div>
        ${
          info.sync_token
            ? `<div style="font-size:0.74rem;color:var(--text-muted);width:100%;text-align:center">
                 Token de emparejamiento Wi-Fi: <code>${esc(info.sync_token)}</code>
               </div>`
            : ""
        }
        <div style="font-size:0.78rem;color:var(--text-muted);text-align:left;background:rgba(255,255,255,0.04);padding:12px;border-radius:10px;width:100%;line-height:1.5">
          <strong>Tip App Nativa (PWA):</strong><br/>
          • <strong>Android (Chrome):</strong> Menú ⋮ → <em>"Instalar aplicación"</em><br/>
          • <strong>iPhone (Safari):</strong> Compartir ↑ → <em>"Añadir a pantalla de inicio"</em><br/>
          • Las canciones descargadas se guardan en MP3 directamente en tu teléfono para usarlas en cualquier reproductor.
        </div>
      </div>
    `);
    $("#btn-copy-url").onclick = () => {
      navigator.clipboard?.writeText(info.mobile_url);
      showToast("Enlace copiado al portapapeles");
    };
  } catch (err) {
    closeModal();
    showToast("No se pudo obtener la IP local");
  }
}

// --------------------------------------------------------------------------
// Context Menu
// --------------------------------------------------------------------------

function showContextMenu(track, x, y) {
  if (!track) return;
  const menu = $("#context-menu");
  const isLiked = state.likedIds.has(track.id);
  const isLocal = track.is_downloaded || track.has_local_file;

  menu.innerHTML = `
    <button class="ctx-item" data-ctx-act="play"><i class="fa-solid fa-play fa-fw" aria-hidden="true"></i><span>Reproducir ahora</span></button>
    <button class="ctx-item" data-ctx-act="radio"><i class="fa-solid fa-radio fa-fw" aria-hidden="true"></i><span>Iniciar radio desde aquí</span></button>
    <button class="ctx-item" data-ctx-act="next"><i class="fa-solid fa-forward-step fa-fw" aria-hidden="true"></i><span>Reproducir a continuación</span></button>
    <button class="ctx-item" data-ctx-act="queue"><i class="fa-solid fa-plus fa-fw" aria-hidden="true"></i><span>Añadir a la cola</span></button>
    <div class="ctx-divider"></div>
    <button class="ctx-item" data-ctx-act="like"><i class="${isLiked ? "fa-solid fa-heart-crack" : "fa-solid fa-heart"} fa-fw" aria-hidden="true"></i><span>${isLiked ? "Quitar de Me Gusta" : "Añadir a Me Gusta"}</span></button>
    <button class="ctx-item" data-ctx-act="playlist"><i class="fa-solid fa-music fa-fw" aria-hidden="true"></i><span>Añadir a Playlist...</span></button>
    <div class="ctx-divider"></div>
    <button class="ctx-item" data-ctx-act="versions"><i class="fa-solid fa-code-branch fa-fw" aria-hidden="true"></i><span>Versiones alternativas / Audio</span></button>
    ${isLocal ? `<button class="ctx-item" data-ctx-act="edit-meta"><i class="fa-solid fa-pen fa-fw" aria-hidden="true"></i><span>Editar metadatos</span></button>` : ""}
    <button class="ctx-item" data-ctx-act="download"><i class="fa-solid fa-download fa-fw" aria-hidden="true"></i><span>${isLocal ? "Guardar archivo MP3 en dispositivo" : "Descargar MP3 (Universal)"}</span></button>
    <button class="ctx-item" data-ctx-act="artist"><i class="fa-solid fa-microphone-lines fa-fw" aria-hidden="true"></i><span>Ver más de ${esc(track.artist)}</span></button>
  `;

  menu.hidden = false;
  const rect = menu.getBoundingClientRect();
  const left = Math.min(x, window.innerWidth - rect.width - 12);
  const top = Math.min(y, window.innerHeight - rect.height - 12);
  menu.style.left = `${Math.max(10, left)}px`;
  menu.style.top = `${Math.max(10, top)}px`;

  menu.onclick = (e) => {
    const btn = e.target.closest("[data-ctx-act]");
    if (!btn) return;
    menu.hidden = true;
    const act = btn.dataset.ctxAct;
    if (act === "play") playTrack(track, null, { startRadio: true });
    else if (act === "radio") {
      playTrack(track, null, { startRadio: true, forceRadio: true });
      showToast(`📻 Iniciando radio de "${track.title}"`);
    }
    else if (act === "next") addToQueue(track, true);
    else if (act === "queue") addToQueue(track, false);
    else if (act === "like") toggleLikeTrack(track);
    else if (act === "playlist") openAddToPlaylistModal(track);
    else if (act === "versions") openTrackVersionsModal(track);
    else if (act === "edit-meta") openEditTrackMetadataModal(track);
    else if (act === "download") {
      if (isLocal) triggerDeviceFileSave(track.id);
      else startTrackDownload(track);
    } else if (act === "artist") {
      if (state.fsOpen) $("#btn-close-fs")?.click();
      navigate("artist", { artist: { id: track.artist_id || "", name: track.artist } });
    }
  };
}

// --------------------------------------------------------------------------
// Global Event Delegation & Keyboard Shortcuts
// --------------------------------------------------------------------------

function getContextListByKey(listKey) {
  if (!listKey) return null;
  if (listKey === "trending") return state.homeData?.trending || null;
  if (listKey === "recent") return state.homeData?.recently_played || null;
  if (listKey === "search") return state.searchResults?.tracks || null;
  if (state._tempLists && state._tempLists[listKey]) return state._tempLists[listKey];
  return null;
}

function bindGlobalEvents() {
  // Navigation clicks
  $$(".nav-item, .mnav-item").forEach((btn) => {
    btn.addEventListener("click", () => navigate(btn.dataset.view));
  });
  $("#brand-home").addEventListener("click", () => navigate("home"));
  $("#btn-nav-back").addEventListener("click", () => {
    const prev = state.viewHistory.pop();
    if (prev) {
      navigate(prev.view, {
        playlistId: prev.playlistId,
        artist: prev.artist,
        albumId: prev.albumId,
        skipHistory: true,
      });
    } else {
      navigate("home", { skipHistory: true });
    }
  });

  // Search bar
  const searchInput = $("#global-search-input");
  searchInput.addEventListener("input", () => {
    $("#btn-clear-search").hidden = !searchInput.value;
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(() => {
      performSearch(searchInput.value, state.searchMode);
    }, 380);
  });
  searchInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      clearTimeout(searchDebounce);
      performSearch(searchInput.value, state.searchMode);
    }
  });
  $("#btn-clear-search").addEventListener("click", () => {
    performSearch("", state.searchMode);
    searchInput.focus();
  });

  // Topbar & Sidebar actions
  $("#btn-new-playlist-side").onclick = openCreatePlaylistModal;
  $("#btn-open-qr").onclick = openQrMobileModal;
  $("#btn-open-qr-top").onclick = openQrMobileModal;
  $("#btn-import-top").onclick = () => $("#local-file-input").click();
  const openSettingsBtn = $("#btn-open-settings");
  if (openSettingsBtn) openSettingsBtn.onclick = () => navigate("settings");
  const profPill = $("#btn-profile-pill");
  if (profPill) profPill.onclick = openProfileSwitcherModal;

  // Profile JSON Backup Import
  const profImportIn = $("#profile-import-input");
  if (profImportIn) {
    profImportIn.addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      try {
        const text = await file.text();
        const json = JSON.parse(text);
        const res = await API.importProfileJson(json);
        showToast(
          `✓ Perfil importado (${res.likes_imported || 0} Me Gusta, ${res.playlists_imported || 0} playlists, ${res.artists_imported || 0} artistas)`
        );
        state.forYouData = null;
        await syncAllAppData();
        updatePlayerMetaUI();
      } catch (err) {
        showToast(`Error importando perfil: ${err.message}`);
      } finally {
        e.target.value = "";
      }
    });
  }

  // Local file upload
  $("#local-file-input").addEventListener("change", async (e) => {
    const files = e.target.files;
    if (!files || !files.length) return;
    showToast(`Importando ${files.length} archivo(s) de audio...`);
    try {
      const res = await API.uploadLocalFiles(files);
      showToast(`✓ ${res.count} canción(es) importada(s)`);
      await refreshSidebarAndMeta();
      navigate("downloads");
    } catch (err) {
      showToast(`Error importando: ${err.message}`);
    } finally {
      e.target.value = "";
    }
  });

  // Player controls (Desktop + Mobile + Fullscreen)
  $("#btn-play-pause").onclick = togglePlayPause;
  $("#btn-mini-play").onclick = togglePlayPause;
  $("#btn-fs-play").onclick = togglePlayPause;

  $("#btn-next").onclick = playNext;
  $("#btn-fs-next").onclick = playNext;
  $("#btn-prev").onclick = playPrevious;
  $("#btn-fs-prev").onclick = playPrevious;

  const toggleShuffle = () => {
    state.shuffle = !state.shuffle;
    updateTransportUI();
    showToast(state.shuffle ? "Modo aleatorio activado" : "Modo aleatorio desactivado");
  };
  $("#btn-shuffle").onclick = toggleShuffle;
  $("#btn-fs-shuffle").onclick = toggleShuffle;

  const cycleRepeat = () => {
    const order = ["off", "all", "one"];
    state.repeatMode = order[(order.indexOf(state.repeatMode) + 1) % order.length];
    updateTransportUI();
    const labels = { off: "Repetición desactivada", all: "Repetir lista", one: "Repetir esta canción" };
    showToast(labels[state.repeatMode]);
  };
  $("#btn-repeat").onclick = cycleRepeat;
  $("#btn-fs-repeat").onclick = cycleRepeat;

  const likeCurrent = () => state.currentTrack && toggleLikeTrack(state.currentTrack);
  $("#btn-player-like").onclick = likeCurrent;
  $("#btn-mini-like").onclick = likeCurrent;
  $("#btn-fs-like").onclick = likeCurrent;

  const dlCurrent = () => {
    if (!state.currentTrack) return;
    if (state.currentTrack.is_downloaded || state.currentTrack.has_local_file) {
      triggerDeviceFileSave(state.currentTrack.id);
    } else {
      startTrackDownload(state.currentTrack);
    }
  };
  $("#btn-player-download").onclick = dlCurrent;
  $("#btn-fs-download").onclick = dlCurrent;

  // Seek sliders
  ["#seek-slider", "#fs-seek-slider"].forEach((sel) => {
    const sl = $(sel);
    sl.addEventListener("input", () => {
      isSeeking = true;
      updateSliderFill(sl);
    });
    sl.addEventListener("change", () => {
      const dur = Number.isFinite(audio.duration) ? audio.duration : 0;
      if (dur > 0) audio.currentTime = (Number(sl.value) / 100) * dur;
      isSeeking = false;
    });
  });

  // Volume
  const volSlider = $("#volume-slider");
  const updateVolumeIcon = (vol) => {
    const vIcon = $("#vol-icon");
    if (!vIcon) return;
    vIcon.classList.remove("fa-volume-high", "fa-volume-low", "fa-volume-xmark");
    if (vol <= 0.001) vIcon.classList.add("fa-volume-xmark");
    else if (vol < 0.5) vIcon.classList.add("fa-volume-low");
    else vIcon.classList.add("fa-volume-high");
  };
  updateSliderFill(volSlider);
  updateVolumeIcon(Number(volSlider.value));
  volSlider.addEventListener("input", () => {
    const v = Number(volSlider.value);
    audio.volume = v;
    state.isMuted = v === 0;
    if (v > 0) state.lastVolume = v;
    updateSliderFill(volSlider);
    updateVolumeIcon(v);
  });
  $("#btn-mute").onclick = () => {
    if (audio.volume > 0) {
      state.lastVolume = audio.volume;
      audio.volume = 0;
      volSlider.value = 0;
    } else {
      audio.volume = state.lastVolume || 0.8;
      volSlider.value = audio.volume;
    }
    updateSliderFill(volSlider);
    updateVolumeIcon(audio.volume);
  };

  // Right panel controls
  $("#btn-toggle-queue").onclick = () => openRightPanel("queue");
  $("#btn-toggle-lyrics").onclick = () => openRightPanel("lyrics");
  $("#btn-toggle-studio").onclick = () => openRightPanel("studio");
  $("#btn-close-rp").onclick = () => {
    state.rightOpen = false;
    $("#app").classList.remove("right-open");
  };
  $$(".rp-tab").forEach((b) => {
    b.onclick = () => {
      state.rightTab = b.dataset.rp;
      $$(".rp-tab").forEach((x) => x.classList.toggle("active", x === b));
      renderRightPanelIfOpen();
      triggerTabAnimation($("#right-panel-body"), "subtab-enter");
    };
  });

  // Fullscreen Now Playing sheet
  const openFs = () => {
    const fsEl = $("#fullscreen-player");
    state.fsOpen = true;
    fsEl.style.transition = "";
    fsEl.style.transform = "";
    fsEl.style.borderRadius = "";
    fsEl.classList.add("open");
    fsEl.setAttribute("aria-hidden", "false");
    updatePlayerMetaUI();
    updatePlayPauseUI();
    const cur = audio.currentTime || 0;
    const dur = Number.isFinite(audio.duration) ? audio.duration : state.currentTrack?.duration || 0;
    const pct = dur > 0 ? (cur / dur) * 100 : 0;
    $("#fs-time-current").textContent = fmtTime(cur);
    $("#fs-time-duration").textContent = fmtTime(dur);
    const fsSl = $("#fs-seek-slider");
    if (fsSl) {
      fsSl.value = pct;
      updateSliderFill(fsSl);
    }
    // Always refresh active extra tab (A continuación / Letra / Ecualizador) when opening
    renderFsExtraIfOpen();
  };
  const closeFs = () => {
    state.fsOpen = false;
    $("#fullscreen-player").classList.remove("open");
    $("#fullscreen-player").setAttribute("aria-hidden", "true");
  };
  const ALL_FS_MODES = ["player", "lyrics", "queue", "eq"];
  const FS_SWIPE_MODES = ["player", "lyrics", "queue"];
  const setFullscreenMode = (mode, animClass = "subtab-enter") => {
    if (!ALL_FS_MODES.includes(mode)) return;
    state.fsMode = mode;
    $$(".fs-mode-btn").forEach((x) => x.classList.toggle("active", x.dataset.fsmode === mode));
    $("#btn-fs-menu")?.classList.toggle("active", mode === "eq");
    const isPlayer = mode === "player";
    $("#fs-stage-player").hidden = !isPlayer;
    $("#fs-stage-extra").hidden = isPlayer;
    renderFsExtraIfOpen();
    triggerTabAnimation(isPlayer ? $("#fs-stage-player") : $("#fs-stage-extra"), animClass);
  };

  const showFullscreenOptionsMenu = (anchorRect) => {
    const menu = $("#context-menu");
    const inEq = state.fsMode === "eq";
    const track = state.currentTrack;

    menu.innerHTML = `
      <button class="ctx-item" data-fs-menu-act="${inEq ? "player" : "eq"}">
        <i class="fa-solid ${inEq ? "fa-compact-disc" : "fa-sliders"} fa-fw" aria-hidden="true"></i>
        <span>${inEq ? "Volver a Portada" : `Ecualizador (${esc(audioEngine.eqPreset)})`}</span>
      </button>
      <button class="ctx-item" data-fs-menu-act="speed"><i class="fa-solid fa-gauge-high fa-fw" aria-hidden="true"></i><span>Velocidad (${audioEngine.playbackRate}x)</span></button>
      <button class="ctx-item" data-fs-menu-act="timer"><i class="fa-solid fa-stopwatch fa-fw" aria-hidden="true"></i><span>Temporizador (${esc(audioEngine.sleepLabel)})</span></button>
      ${
        track
          ? `<div class="ctx-divider"></div>
             <button class="ctx-item" data-fs-menu-act="versions"><i class="fa-solid fa-code-branch fa-fw" aria-hidden="true"></i><span>Versiones alternativas</span></button>
             <button class="ctx-item" data-fs-menu-act="playlist"><i class="fa-solid fa-music fa-fw" aria-hidden="true"></i><span>Añadir a Playlist...</span></button>`
          : ""
      }
    `;

    menu.hidden = false;
    const rect = menu.getBoundingClientRect();
    const left = Math.min(anchorRect.right - rect.width, window.innerWidth - rect.width - 12);
    const top = Math.min(anchorRect.bottom + 8, window.innerHeight - rect.height - 12);
    menu.style.left = `${Math.max(10, left)}px`;
    menu.style.top = `${Math.max(10, top)}px`;

    menu.onclick = (ev) => {
      const item = ev.target.closest("[data-fs-menu-act]");
      if (!item) return;
      menu.hidden = true;
      const act = item.dataset.fsMenuAct;
      if (act === "player") {
        setFullscreenMode("player", "swipe-in-left");
      } else if (act === "eq" || act === "speed" || act === "timer") {
        setFullscreenMode("eq", "subtab-enter");
      } else if (act === "versions" && track) {
        openTrackVersionsModal(track);
      } else if (act === "playlist" && track) {
        openAddToPlaylistModal(track);
      }
    };
  };

  let suppressMiniClickUntil = 0;
  $("#btn-open-fullscreen").onclick = openFs;
  $("#mobile-mini-open").onclick = () => {
    if (Date.now() < suppressMiniClickUntil) return;
    openFs();
  };
  $("#btn-close-fs").onclick = closeFs;
  $("#btn-fs-menu").onclick = (e) => {
    e.stopPropagation();
    const menu = $("#context-menu");
    if (!menu.hidden) {
      menu.hidden = true;
      return;
    }
    showFullscreenOptionsMenu(e.currentTarget.getBoundingClientRect());
  };

  // Horizontal swipe gesture (Next / Previous track with smooth slide animation)
  const attachHorizontalTrackSwipe = (containerEl, targetEl, opts = {}) => {
    if (!containerEl || !targetEl) return;
    let startX = 0;
    let startY = 0;
    let startTime = 0;
    let dx = 0;
    let swiping = false;
    let lockedVertical = false;

    const resetTransform = (animateBack = true) => {
      targetEl.style.transition = animateBack
        ? "transform 0.24s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.24s ease"
        : "";
      targetEl.style.transform = "";
      targetEl.style.opacity = "";
    };

    const triggerSlideIn = (dir) => {
      targetEl.style.transition = "";
      targetEl.style.transform = "";
      targetEl.style.opacity = "";
      targetEl.classList.remove("swipe-in-right", "swipe-in-left");
      void targetEl.offsetWidth;
      targetEl.classList.add(dir === "next" ? "swipe-in-right" : "swipe-in-left");
    };

    containerEl.addEventListener(
      "touchstart",
      (e) => {
        if (!state.currentTrack || e.touches.length !== 1) return;
        if (opts.ignoreSelector && e.target.closest(opts.ignoreSelector)) return;
        const t = e.touches[0];
        startX = t.clientX;
        startY = t.clientY;
        startTime = Date.now();
        dx = 0;
        swiping = false;
        lockedVertical = false;
        targetEl.classList.remove("swipe-in-right", "swipe-in-left");
        targetEl.style.transition = "none";
      },
      { passive: true }
    );

    containerEl.addEventListener(
      "touchmove",
      (e) => {
        if (!state.currentTrack || lockedVertical || e.touches.length !== 1) return;
        const t = e.touches[0];
        const curDx = t.clientX - startX;
        const curDy = t.clientY - startY;
        if (!swiping) {
          if (Math.abs(curDy) > 12 && Math.abs(curDy) > Math.abs(curDx)) {
            lockedVertical = true;
            return;
          }
          if (Math.abs(curDx) > 10 && Math.abs(curDx) > Math.abs(curDy)) {
            swiping = true;
          } else {
            return;
          }
        }
        dx = Math.max(-160, Math.min(160, curDx));
        const fade = Math.max(0.35, 1 - Math.abs(dx) / 210);
        targetEl.style.transform = `translateX(${dx}px)`;
        targetEl.style.opacity = String(fade);
      },
      { passive: true }
    );

    const finishSwipe = () => {
      if (!swiping) {
        resetTransform(false);
        return;
      }
      swiping = false;
      if (opts.suppressMiniClick) suppressMiniClickUntil = Date.now() + 360;
      const elapsed = Math.max(1, Date.now() - startTime);
      const velocity = Math.abs(dx) / elapsed;
      const passed = Math.abs(dx) >= 52 || (velocity > 0.35 && Math.abs(dx) >= 26);

      if (passed && dx < 0) {
        triggerHaptic("tap");
        targetEl.style.transition = "transform 0.16s ease-out, opacity 0.16s ease-out";
        targetEl.style.transform = "translateX(-110%)";
        targetEl.style.opacity = "0";
        setTimeout(() => {
          playNext();
          triggerSlideIn("next");
        }, 150);
      } else if (passed && dx > 0) {
        triggerHaptic("tap");
        targetEl.style.transition = "transform 0.16s ease-out, opacity 0.16s ease-out";
        targetEl.style.transform = "translateX(110%)";
        targetEl.style.opacity = "0";
        setTimeout(() => {
          playPrevious();
          triggerSlideIn("prev");
        }, 150);
      } else {
        resetTransform(true);
      }
      dx = 0;
    };

    containerEl.addEventListener("touchend", finishSwipe, { passive: true });
    containerEl.addEventListener("touchcancel", () => {
      swiping = false;
      dx = 0;
      resetTransform(true);
    }, { passive: true });
  };

  attachHorizontalTrackSwipe($("#mobile-mini-player"), $("#mobile-mini-open"), {
    ignoreSelector: ".mini-actions",
    suppressMiniClick: true,
  });

  $$(".fs-mode-btn").forEach((btn) => {
    btn.onclick = () => {
      const curIdx = FS_SWIPE_MODES.indexOf(state.fsMode);
      const nextIdx = FS_SWIPE_MODES.indexOf(btn.dataset.fsmode);
      const anim =
        curIdx === -1
          ? "swipe-in-left"
          : nextIdx > curIdx
          ? "swipe-in-right"
          : nextIdx < curIdx
          ? "swipe-in-left"
          : "subtab-enter";
      setFullscreenMode(btn.dataset.fsmode, anim);
    };
  });

  // Directional horizontal swipe helper for switching tabs/sections smoothly
  const attachDirectionalSwipe = (el, { ignoreSelector, onSwipeLeft, onSwipeRight }) => {
    if (!el) return;
    let sx = 0;
    let sy = 0;
    let st = 0;
    let tracking = false;

    el.addEventListener(
      "touchstart",
      (e) => {
        if (e.touches.length !== 1) return;
        if (ignoreSelector && e.target.closest(ignoreSelector)) return;
        const t = e.touches[0];
        sx = t.clientX;
        sy = t.clientY;
        st = Date.now();
        tracking = true;
      },
      { passive: true }
    );

    el.addEventListener(
      "touchend",
      (e) => {
        if (!tracking || !e.changedTouches.length) return;
        tracking = false;
        const t = e.changedTouches[0];
        const dx = t.clientX - sx;
        const dy = t.clientY - sy;
        const dt = Math.max(1, Date.now() - st);
        const absX = Math.abs(dx);
        const absY = Math.abs(dy);
        const velocity = absX / dt;

        // Require clear horizontal intent so vertical scroll never misfires
        const isHorizontalSwipe =
          (absX >= 56 && absX > absY * 1.45) ||
          (velocity > 0.42 && absX >= 36 && absX > absY * 1.5);
        if (!isHorizontalSwipe) return;

        if (dx < 0 && onSwipeLeft) onSwipeLeft();
        else if (dx > 0 && onSwipeRight) onSwipeRight();
      },
      { passive: true }
    );

    el.addEventListener(
      "touchcancel",
      () => {
        tracking = false;
      },
      { passive: true }
    );
  };

  // Swipe between Fullscreen tabs: Portada <-> Letra <-> A continuación
  attachDirectionalSwipe($("#fullscreen-player"), {
    ignoreSelector: "input, .eq-sliders, .fs-seek-row, .fs-controls, .fs-mode-switch",
    onSwipeLeft: () => {
      if (!state.fsOpen || state.fsMode === "eq") return;
      const idx = FS_SWIPE_MODES.indexOf(state.fsMode);
      if (idx >= 0 && idx + 1 < FS_SWIPE_MODES.length) {
        setFullscreenMode(FS_SWIPE_MODES[idx + 1], "swipe-in-right");
      }
    },
    onSwipeRight: () => {
      if (!state.fsOpen) return;
      if (state.fsMode === "eq") {
        setFullscreenMode("player", "swipe-in-left");
        return;
      }
      const idx = FS_SWIPE_MODES.indexOf(state.fsMode);
      if (idx > 0) {
        setFullscreenMode(FS_SWIPE_MODES[idx - 1], "swipe-in-left");
      }
    },
  });

  // Pull / swipe down on Fullscreen player to dismiss back to previous view
  (() => {
    const fsEl = $("#fullscreen-player");
    if (!fsEl) return;
    let startX = 0;
    let startY = 0;
    let startTime = 0;
    let startTarget = null;
    let dy = 0;
    let tracking = false;
    let draggingDown = false;
    let lockedOut = false;

    const hasScrolledAncestor = (target, root) => {
      let node = target;
      while (node && node !== root) {
        if (node.scrollHeight > node.clientHeight + 2 && node.scrollTop > 2) {
          return true;
        }
        node = node.parentElement;
      }
      return false;
    };

    const snapOrDismiss = (dismiss) => {
      fsEl.style.transition = "transform 0.24s cubic-bezier(0.22, 1, 0.36, 1), border-radius 0.24s ease";
      if (dismiss) {
        triggerHaptic("tick");
        closeFs();
      }
      fsEl.style.transform = "";
      fsEl.style.borderRadius = "";
      setTimeout(() => {
        if (!draggingDown) fsEl.style.transition = "";
      }, 260);
    };

    fsEl.addEventListener(
      "touchstart",
      (e) => {
        if (!state.fsOpen || e.touches.length !== 1) return;
        if (e.target.closest("input, .eq-sliders, .fs-seek-row, .fs-controls, [draggable='true']")) return;
        if (hasScrolledAncestor(e.target, fsEl)) return;
        const t = e.touches[0];
        startX = t.clientX;
        startY = t.clientY;
        startTime = Date.now();
        startTarget = e.target;
        dy = 0;
        tracking = true;
        draggingDown = false;
        lockedOut = false;
      },
      { passive: true }
    );

    fsEl.addEventListener(
      "touchmove",
      (e) => {
        if (!tracking || lockedOut || !state.fsOpen || e.touches.length !== 1) return;
        const t = e.touches[0];
        const curDx = t.clientX - startX;
        const curDy = t.clientY - startY;

        if (!draggingDown) {
          if (Math.abs(curDx) > 10 && Math.abs(curDx) >= Math.abs(curDy)) {
            lockedOut = true;
            return;
          }
          if (curDy < -8) {
            lockedOut = true;
            return;
          }
          if (curDy > 12 && curDy > Math.abs(curDx) * 1.25) {
            if (hasScrolledAncestor(startTarget, fsEl)) {
              lockedOut = true;
              return;
            }
            draggingDown = true;
            fsEl.style.transition = "none";
            hideContextMenu();
          } else {
            return;
          }
        }

        if (e.cancelable) e.preventDefault();
        dy = Math.max(0, curDy);
        fsEl.style.transform = `translateY(${dy}px)`;
        fsEl.style.borderRadius = dy > 4 ? "22px 22px 0 0" : "";
      },
      { passive: false }
    );

    fsEl.addEventListener(
      "touchend",
      () => {
        if (!tracking) return;
        tracking = false;
        if (!draggingDown) return;
        draggingDown = false;
        const elapsed = Math.max(1, Date.now() - startTime);
        const velocity = dy / elapsed;
        const shouldDismiss = dy >= 96 || (dy >= 48 && velocity >= 0.42);
        snapOrDismiss(shouldDismiss);
        dy = 0;
      },
      { passive: true }
    );

    fsEl.addEventListener(
      "touchcancel",
      () => {
        tracking = false;
        if (draggingDown) {
          draggingDown = false;
          snapOrDismiss(false);
        }
        dy = 0;
      },
      { passive: true }
    );
  })();

  // Swipe between Main mobile sections: Inicio <-> Buscar <-> Biblioteca <-> Descargas
  const MAIN_SWIPE_VIEWS = ["home", "search", "library", "downloads"];
  attachDirectionalSwipe($("#main-content"), {
    ignoreSelector: "input, textarea, select, [draggable='true']",
    onSwipeLeft: () => {
      if (state.fsOpen || !$("#modal-overlay").hidden) return;
      const idx = MAIN_SWIPE_VIEWS.indexOf(state.view);
      if (idx >= 0 && idx + 1 < MAIN_SWIPE_VIEWS.length) {
        navigate(MAIN_SWIPE_VIEWS[idx + 1], { animClass: "swipe-in-right" });
      }
    },
    onSwipeRight: () => {
      if (state.fsOpen || !$("#modal-overlay").hidden) return;
      const idx = MAIN_SWIPE_VIEWS.indexOf(state.view);
      if (idx > 0) {
        navigate(MAIN_SWIPE_VIEWS[idx - 1], { animClass: "swipe-in-left" });
      }
    },
  });

  // Close modal / context menu on outside click
  $("#modal-overlay").addEventListener("click", (e) => {
    if (e.target.id === "modal-overlay") closeModal();
  });
  document.addEventListener("click", (e) => {
    if (
      !e.target.closest("#context-menu") &&
      !e.target.closest("[data-open-ctx]") &&
      !e.target.closest("#btn-fs-menu")
    ) {
      $("#context-menu").hidden = true;
    }
  });

  // Right-click context menu on tracks
  document.addEventListener("contextmenu", (e) => {
    const row = e.target.closest("[data-ctx-track]");
    if (!row) return;
    e.preventDefault();
    const track = state.trackMap.get(row.dataset.ctxTrack);
    if (track) showContextMenu(track, e.clientX, e.clientY);
  });

  // Unified click delegation across main viewport, sidebar, right panel & fullscreen
  document.addEventListener("click", async (e) => {
    const openCtx = e.target.closest("[data-open-ctx]");
    if (openCtx) {
      e.stopPropagation();
      const t = state.trackMap.get(openCtx.dataset.openCtx);
      const r = openCtx.getBoundingClientRect();
      showContextMenu(t, r.left - 160, r.bottom + 4);
      return;
    }

    const likeBtn = e.target.closest("[data-like-track]");
    if (likeBtn) {
      e.stopPropagation();
      toggleLikeTrack(state.trackMap.get(likeBtn.dataset.likeTrack));
      return;
    }

    const dlBtn = e.target.closest("[data-dl-track]");
    if (dlBtn) {
      e.stopPropagation();
      startTrackDownload(state.trackMap.get(dlBtn.dataset.dlTrack));
      return;
    }

    const saveBtn = e.target.closest("[data-save-file]");
    if (saveBtn) {
      e.stopPropagation();
      triggerDeviceFileSave(saveBtn.dataset.saveFile);
      return;
    }

    const delDl = e.target.closest("[data-del-dl]");
    if (delDl) {
      e.stopPropagation();
      const ok = await openConfirmModal({
        title: "Eliminar archivo descargado",
        message: "¿Eliminar este archivo de audio del disco? Podrás volver a descargarlo cuando quieras.",
        confirmLabel: "Eliminar",
        danger: true,
      });
      if (!ok) return;
      const delId = delDl.dataset.delDl;
      await API.deleteDownload(delId);
      state.downloadedIds.delete(delId);
      await refreshSidebarAndMeta();
      showToast("Archivo eliminado");
      renderCurrentView();
      return;
    }

    const batchCb = e.target.closest("[data-batch-check]");
    if (batchCb) {
      e.stopPropagation();
      const tid = batchCb.dataset.batchCheck;
      if (batchCb.checked) state.batchSelect.ids.add(tid);
      else state.batchSelect.ids.delete(tid);
      const row = batchCb.closest(".track-row");
      if (row) row.classList.toggle("batch-selected", batchCb.checked);
      const countEl = $(".batch-action-bar strong");
      if (countEl) countEl.textContent = `${state.batchSelect.ids.size} seleccionada(s)`;
      $$("#btn-batch-add-pl, #btn-batch-dl, #btn-batch-remove").forEach((b) => {
        b.disabled = state.batchSelect.ids.size === 0;
      });
      return;
    }

    const rmPlTrack = e.target.closest("[data-rm-pl-track]");
    if (rmPlTrack) {
      e.stopPropagation();
      const plId = rmPlTrack.dataset.plId;
      const trackId = rmPlTrack.dataset.rmPlTrack;
      const removedTrack = state.trackMap.get(trackId);
      await API.removeTrackFromPlaylist(plId, trackId);
      await refreshSidebarAndMeta();
      renderCurrentView();
      showToast(
        "Canción quitada de la playlist",
        removedTrack
          ? {
              actionLabel: "Deshacer",
              onAction: async () => {
                await API.addTrackToPlaylist(plId, removedTrack).catch(() => {});
                await refreshSidebarAndMeta();
                if (state.view === "playlist" && state.activePlaylistId === plId) renderCurrentView();
                showToast("✓ Canción restaurada en la playlist");
              },
            }
          : {}
      );
      return;
    }

    const plMoveUp = e.target.closest("[data-pl-move-up]");
    const plMoveDown = e.target.closest("[data-pl-move-down]");
    if (plMoveUp || plMoveDown) {
      e.stopPropagation();
      const btn = plMoveUp || plMoveDown;
      const plId = btn.dataset.plId;
      const idx = Number(plMoveUp ? plMoveUp.dataset.plMoveUp : plMoveDown.dataset.plMoveDown);
      const targetIdx = plMoveUp ? idx - 1 : idx + 1;
      const cfg = state.collectionFilter.playlist || { q: "", sort: "default" };
      if (cfg.q.trim() || cfg.sort !== "default") {
        showToast("Quita el filtro/orden para reordenar la playlist");
        return;
      }
      const list = state._tempLists?.playlist;
      if (Array.isArray(list) && idx >= 0 && targetIdx >= 0 && targetIdx < list.length) {
        const [moved] = list.splice(idx, 1);
        list.splice(targetIdx, 0, moved);
        await API.reorderPlaylist(plId, list.map((t) => t.id));
        renderCurrentView();
      }
      return;
    }

    const artLink = e.target.closest("[data-open-artist-name]");
    if (artLink) {
      e.stopPropagation();
      const name = artLink.dataset.openArtistName || "";
      const id = artLink.dataset.openArtistId || "";
      if (name || id) {
        if (state.fsOpen) $("#btn-close-fs")?.click();
        navigate("artist", { artist: { id, name } });
      }
      return;
    }

    const albCard = e.target.closest("[data-open-album]");
    if (albCard) {
      navigate("album", { albumId: albCard.dataset.openAlbum });
      return;
    }

    const playEl = e.target.closest("[data-play-track]");
    if (playEl) {
      const t = state.trackMap.get(playEl.dataset.playTrack);
      const listKey = playEl.dataset.listKey || "";
      if (COLLECTION_LIST_KEYS.has(listKey)) {
        const list = getContextListByKey(listKey);
        const labels = {
          playlist: state._activePlaylistName || "Playlist",
          likes: "Tus Me Gusta",
          downloads: "Descargas Offline",
        };
        playTrack(t, list, { sourceLabel: labels[listKey] || "Lista" });
      } else {
        // Search, Home (Trending/Recent/Quick picks), History -> YouTube Music style "Up Next" Radio
        playTrack(t, null, { startRadio: true });
      }
      return;
    }

    const openPl = e.target.closest("[data-open-playlist]");
    if (openPl) {
      navigate("playlist", { playlistId: openPl.dataset.openPlaylist });
      return;
    }

    const quickV = e.target.closest("[data-quick-view]");
    if (quickV) {
      navigate(quickV.dataset.quickView);
      return;
    }

    const runQ = e.target.closest("[data-run-query]");
    if (runQ) {
      performSearch(runQ.dataset.runQuery, "all");
      return;
    }

    const searchModeBtn = e.target.closest("[data-search-mode]");
    if (searchModeBtn) {
      const newMode = searchModeBtn.dataset.searchMode;
      state.searchMode = newMode;
      if (state.searchQuery) performSearch(state.searchQuery, newMode);
      else renderCurrentView({ animate: true, animClass: "subtab-enter" });
      return;
    }

    const libTab = e.target.closest("[data-lib-tab]");
    if (libTab) {
      state.libraryTab = libTab.dataset.libTab;
      renderCurrentView({ animate: true, animClass: "subtab-enter" });
      return;
    }

    const qUpBtn = e.target.closest("[data-q-up]");
    const qDownBtn = e.target.closest("[data-q-down]");
    if (qUpBtn || qDownBtn) {
      e.stopPropagation();
      const idx = Number(qUpBtn ? qUpBtn.dataset.qUp : qDownBtn.dataset.qDown);
      const toIdx = qUpBtn ? idx - 1 : idx + 1;
      moveQueueItem(idx, toIdx);
      return;
    }

    const rmQueueBtn = e.target.closest("[data-remove-queue]");
    if (rmQueueBtn) {
      e.stopPropagation();
      const idx = Number(rmQueueBtn.dataset.removeQueue);
      if (idx > state.queueIndex && idx < state.queue.length) {
        const [removed] = state.queue.splice(idx, 1);
        if (removed && removed._queueKind === "radio") {
          API.sendTrackFeedback(removed, "dismiss").catch(() => {});
        }
        renderRightPanelIfOpen();
        renderFsExtraIfOpen();
        maybeRefillRadioQueue();
        if (removed) {
          showToast(`Quitada de la cola: ${removed.title}`, {
            actionLabel: "Deshacer",
            onAction: () => {
              const restoreAt = Math.max(state.queueIndex + 1, Math.min(idx, state.queue.length));
              state.queue.splice(restoreAt, 0, removed);
              renderRightPanelIfOpen();
              renderFsExtraIfOpen();
            },
          });
        }
      }
      return;
    }

    const jumpQ = e.target.closest("[data-jump-queue]");
    if (jumpQ) {
      const idx = Number(jumpQ.dataset.jumpQueue);
      if (state.queue[idx]) {
        promoteAndPlayQueueIndex(idx);
      }
      return;
    }

    if (e.target.closest("[data-toggle-autoplay]")) {
      const nextVal = !(state.settings.autoplay_radio !== false);
      state.settings.autoplay_radio = nextVal;
      API.saveSettings({ autoplay_radio: nextVal }).catch(() => {});
      showToast(nextVal ? "Radio automática activada" : "Radio automática desactivada");
      if (nextVal && state.currentTrack && state.queue.length - 1 - state.queueIndex === 0) {
        loadRadioUpNext(state.currentTrack, { replaceRadio: true, mode: state.radio.mode });
      } else {
        renderRightPanelIfOpen();
        renderFsExtraIfOpen();
      }
      return;
    }

    const radioModeBtn = e.target.closest("[data-radio-mode]");
    if (radioModeBtn) {
      const mode = radioModeBtn.dataset.radioMode;
      const seed = state.radio.seedTrack || state.currentTrack;
      if (seed) {
        state.radio.mode = mode;
        loadRadioUpNext(seed, { replaceRadio: true, mode });
      }
      return;
    }

    if (e.target.closest("[data-refresh-radio]")) {
      const seed = state.radio.seedTrack || state.currentTrack;
      if (seed) {
        loadRadioUpNext(seed, {
          replaceRadio: true,
          mode: state.radio.mode,
          excludeCurrentUpcomingRadio: true,
        });
      }
      return;
    }

    if (e.target.closest("[data-save-queue-pl]")) {
      saveCurrentQueueAsPlaylist();
      return;
    }

    if (e.target.closest("[data-clear-queue]")) {
      state.queue = state.currentTrack ? [state.currentTrack] : [];
      state.queueIndex = state.currentTrack ? 0 : -1;
      state.radio.requestSeq += 1;
      state.radio.loading = false;
      state.radio.refilling = false;
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      return;
    }

    const lrcLine = e.target.closest("[data-lrc-time]");
    if (lrcLine) {
      const targetSec = Number(lrcLine.dataset.lrcTime) || 0;
      triggerHaptic("tick");
      audio.currentTime = targetSec;
      if (audio.paused && state.currentTrack && audio.src) {
        audio.play().catch(() => {});
      }
      syncActiveLyric(targetSec);
      audioEngine.syncPlaybackNotification(state.currentTrack, !audio.paused);
      return;
    }

    const fxTabBtn = e.target.closest("[data-fx-tab]");
    if (fxTabBtn) {
      state.studioFxTab = fxTabBtn.dataset.fxTab || "eq";
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      return;
    }

    const fxStepBtn = e.target.closest("[data-fx-step]");
    if (fxStepBtn) {
      const order = ["eq", "compressor", "spatializer", "widener", "pitch"];
      const curIdx = Math.max(0, order.indexOf(state.studioFxTab || "eq"));
      const delta = Number(fxStepBtn.dataset.fxStep) || 1;
      state.studioFxTab = order[(curIdx + delta + order.length) % order.length];
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      return;
    }

    const fxResetBtn = e.target.closest("[data-fx-reset]");
    if (fxResetBtn) {
      const sec = fxResetBtn.dataset.fxReset;
      audioEngine.resetEffectSection(sec);
      const nextFx = audioEngine.getEffectsConfig();
      state.settings.audio_effects = nextFx;
      if (sec === "eq") {
        state.settings.eq_preset = audioEngine.eqPreset;
        state.settings.eq_gains = [...audioEngine.eqGains];
        API.saveSettings({
          eq_preset: audioEngine.eqPreset,
          eq_gains: [...audioEngine.eqGains],
          audio_effects: nextFx,
        }).catch(() => {});
      } else {
        API.saveSettings({ audio_effects: nextFx }).catch(() => {});
      }
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      showToast("Valores restablecidos");
      return;
    }

    if (e.target.closest("[data-fx-disable-all]")) {
      audioEngine.disableAllEffects();
      const nextFx = audioEngine.getEffectsConfig();
      state.settings.audio_effects = nextFx;
      API.saveSettings({ audio_effects: nextFx }).catch(() => {});
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      showToast("Todos los efectos apagados");
      return;
    }

    const pitchStepBtn = e.target.closest("[data-pitch-step]");
    if (pitchStepBtn) {
      const st = Number(pitchStepBtn.dataset.pitchStep) || 0;
      audioEngine.ensureGraph();
      audioEngine.updateEffectSection("pitch", { enabled: st !== 0 ? true : audioEngine.effects.pitch.enabled, semitones: st });
      const nextFx = audioEngine.getEffectsConfig();
      state.settings.audio_effects = nextFx;
      API.saveSettings({ audio_effects: nextFx }).catch(() => {});
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      return;
    }

    if (e.target.closest("[data-save-eq-preset]")) {
      openSaveEqPresetModal();
      return;
    }

    const delEqBtn = e.target.closest("[data-del-eq-preset]");
    if (delEqBtn) {
      e.stopPropagation();
      const name = delEqBtn.dataset.delEqPreset;
      const nextMap = { ...(state.settings.custom_eq_presets || {}) };
      delete nextMap[name];
      state.settings.custom_eq_presets = nextMap;
      audioEngine.setCustomPresets(nextMap);
      if (audioEngine.eqPreset === name) {
        audioEngine.eqPreset = "Personalizado";
      }
      API.saveSettings({
        custom_eq_presets: nextMap,
        eq_preset: audioEngine.eqPreset,
        eq_gains: [...audioEngine.eqGains],
      }).catch(() => {});
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      showToast(`Preset "${name}" eliminado`);
      return;
    }

    const eqPreset = e.target.closest("[data-eq-preset]");
    if (eqPreset) {
      audioEngine.ensureGraph();
      const pname = eqPreset.dataset.eqPreset;
      audioEngine.applyPreset(pname);
      state.settings.eq_preset = audioEngine.eqPreset;
      state.settings.eq_gains = [...audioEngine.eqGains];
      API.saveSettings({ eq_preset: audioEngine.eqPreset, eq_gains: [...audioEngine.eqGains] }).catch(() => {});
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      return;
    }

    const spdBtn = e.target.closest("[data-speed]");
    if (spdBtn) {
      audioEngine.setPlaybackRate(Number(spdBtn.dataset.speed));
      audioEngine.syncPlaybackNotification(state.currentTrack, state.isPlaying);
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      showToast(`Velocidad: ${spdBtn.dataset.speed}x`);
      return;
    }

    const slpBtn = e.target.closest("[data-sleep]");
    if (slpBtn) {
      audioEngine.setSleepTimer(slpBtn.dataset.sleep, () => {
        showToast("Temporizador finalizado — audio en pausa");
        renderRightPanelIfOpen();
        renderFsExtraIfOpen();
        audioEngine.syncPlaybackNotification(state.currentTrack, false);
      });
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      audioEngine.syncPlaybackNotification(state.currentTrack, state.isPlaying);
      showToast(`Temporizador: ${audioEngine.sleepLabel}`);
      return;
    }
  });

  // Queue + Playlist drag-and-drop reordering & Block 3 helpers
  document.addEventListener("dragstart", (e) => {
    const qRow = e.target.closest(".queue-item-row[data-q-idx]");
    if (qRow) {
      state.dragQueueIdx = Number(qRow.dataset.qIdx);
      if (e.dataTransfer) e.dataTransfer.effectAllowed = "move";
      return;
    }
    const pRow = e.target.closest(".pl-draggable-row[data-pl-drag-idx]");
    if (pRow) {
      state.dragPlaylistIdx = Number(pRow.dataset.plDragIdx);
      state.dragPlaylistId = pRow.dataset.plDragId || "";
      if (e.dataTransfer) e.dataTransfer.effectAllowed = "move";
    }
  });
  document.addEventListener("dragover", (e) => {
    const qRow = e.target.closest(".queue-item-row[data-q-idx]");
    if (qRow && state.dragQueueIdx !== null) {
      e.preventDefault();
      qRow.classList.add("drag-over");
      return;
    }
    const pRow = e.target.closest(".pl-draggable-row[data-pl-drag-idx]");
    if (pRow && state.dragPlaylistIdx !== null && pRow.dataset.plDragId === state.dragPlaylistId) {
      e.preventDefault();
      pRow.classList.add("drag-over");
    }
  });
  document.addEventListener("dragleave", (e) => {
    const qRow = e.target.closest(".queue-item-row[data-q-idx]");
    if (qRow) qRow.classList.remove("drag-over");
    const pRow = e.target.closest(".pl-draggable-row[data-pl-drag-idx]");
    if (pRow) pRow.classList.remove("drag-over");
  });
  document.addEventListener("drop", async (e) => {
    const qRow = e.target.closest(".queue-item-row[data-q-idx]");
    if (qRow && state.dragQueueIdx !== null) {
      e.preventDefault();
      qRow.classList.remove("drag-over");
      const targetIdx = Number(qRow.dataset.qIdx);
      const fromIdx = state.dragQueueIdx;
      state.dragQueueIdx = null;
      moveQueueItem(fromIdx, targetIdx);
      return;
    }
    const pRow = e.target.closest(".pl-draggable-row[data-pl-drag-idx]");
    if (pRow && state.dragPlaylistIdx !== null && pRow.dataset.plDragId === state.dragPlaylistId) {
      e.preventDefault();
      pRow.classList.remove("drag-over");
      const fromIdx = state.dragPlaylistIdx;
      const toIdx = Number(pRow.dataset.plDragIdx);
      const plId = state.dragPlaylistId;
      state.dragPlaylistIdx = null;
      state.dragPlaylistId = "";
      if (fromIdx === toIdx || !plId) return;
      const cfg = state.collectionFilter.playlist || { q: "", sort: "default" };
      if (cfg.q.trim() || cfg.sort !== "default") return;
      const list = state._tempLists?.playlist;
      if (!Array.isArray(list) || !list.length) return;
      const ids = list.map((t) => t.id);
      const [moved] = ids.splice(fromIdx, 1);
      ids.splice(toIdx, 0, moved);
      await API.reorderPlaylist(plId, ids).catch(() => {});
      if (state.view === "playlist") await renderCurrentView();
    }
  });
  document.addEventListener("dragend", () => {
    state.dragQueueIdx = null;
    state.dragPlaylistIdx = null;
    state.dragPlaylistId = "";
    $$(".queue-item-row.drag-over, .pl-draggable-row.drag-over").forEach((r) => r.classList.remove("drag-over"));
  });

  document.addEventListener("click", async (e) => {
    const karaokeBtn = e.target.closest("#btn-toggle-karaoke");
    if (karaokeBtn) {
      state.karaokeMode = !state.karaokeMode;
      const fs = $("#fullscreen-player");
      if (fs) fs.classList.toggle("fs-karaoke-mode", state.karaokeMode);
      triggerHaptic("tap");
      renderFsExtraIfOpen();
      return;
    }
    const retryBtn = e.target.closest("[data-retry-job]");
    if (retryBtn) {
      const tid = retryBtn.dataset.retryJob;
      try {
        await API.retryDownloadJob(tid);
        showToast("Reintentando descarga...");
        maybeStartDownloadPolling();
        if (state.view === "downloads") renderCurrentView();
      } catch (err) {
        showToast(`Error: ${err.message}`);
      }
      return;
    }
    const dismissBtn = e.target.closest("[data-dismiss-job]");
    if (dismissBtn) {
      const tid = dismissBtn.dataset.dismissJob;
      try {
        const res = await API.deleteDownloadJob(tid);
        state.downloadJobs = res.jobs || [];
        updateDownloadBadge();
        if (state.view === "downloads") renderCurrentView();
      } catch (_) {}
    }
  });

  // EQ band sliders + Audio Effects sliders, toggles, preset dropdown & double-click reset
  let eqSaveTimer = null;
  let fxSaveTimer = null;

  document.addEventListener("change", (e) => {
    const fxModuleSel = e.target.closest("[data-fx-select]");
    if (fxModuleSel) {
      state.studioFxTab = fxModuleSel.value || "eq";
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      return;
    }

    const speedPitchChk = e.target.closest("[data-speed-pitch-shift]");
    if (speedPitchChk) {
      const shiftWithSpeed = Boolean(speedPitchChk.checked);
      audioEngine.setPreservesPitch(!shiftWithSpeed);
      showToast(shiftWithSpeed ? "Tono vinculado a la velocidad" : "Tono original conservado");
      return;
    }

    const presetSel = e.target.closest("[data-eq-preset-select]");
    if (presetSel) {
      const pname = presetSel.value;
      if (pname && pname !== "Personalizado") {
        audioEngine.ensureGraph();
        audioEngine.applyPreset(pname);
        state.settings.eq_preset = audioEngine.eqPreset;
        state.settings.eq_gains = [...audioEngine.eqGains];
        API.saveSettings({ eq_preset: audioEngine.eqPreset, eq_gains: [...audioEngine.eqGains] }).catch(() => {});
        renderRightPanelIfOpen();
        renderFsExtraIfOpen();
      }
      return;
    }

    const toggle = e.target.closest("[data-fx-toggle]");
    if (toggle) {
      const [section, prop] = (toggle.dataset.fxToggle || "").split(".");
      if (!section || !prop) return;
      const checked = Boolean(toggle.checked);
      if (checked) audioEngine.ensureGraph();
      audioEngine.updateEffectSection(section, { [prop]: checked });
      const nextFx = audioEngine.getEffectsConfig();
      state.settings.audio_effects = nextFx;
      API.saveSettings({ audio_effects: nextFx }).catch(() => {});
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
      return;
    }
  });

  document.addEventListener("dblclick", (e) => {
    const band = e.target.closest("[data-eq-band]");
    if (band) {
      band.value = "0";
      band.dispatchEvent(new Event("input", { bubbles: true }));
      return;
    }
    const fxSliderDbl = e.target.closest("[data-fx-slider]");
    if (fxSliderDbl && fxSliderDbl.dataset.fxDefault != null) {
      fxSliderDbl.value = fxSliderDbl.dataset.fxDefault;
      fxSliderDbl.dispatchEvent(new Event("input", { bubbles: true }));
      return;
    }
    const speedSliderDbl = e.target.closest("[data-speed-slider]");
    if (speedSliderDbl) {
      speedSliderDbl.value = "1.0";
      speedSliderDbl.dispatchEvent(new Event("input", { bubbles: true }));
    }
  });

  document.addEventListener("input", (e) => {
    const speedSlider = e.target.closest("[data-speed-slider]");
    if (speedSlider) {
      const rate = Number(speedSlider.value) || 1.0;
      audioEngine.setPlaybackRate(rate);
      audioEngine.syncPlaybackNotification(state.currentTrack, state.isPlaying);
      const badge = document.getElementById("speed-val-badge");
      if (badge) badge.textContent = `${audioEngine.playbackRate.toFixed(2)}x`;
      $$("[data-speed]").forEach((btn) => {
        btn.classList.toggle("active", Math.abs(Number(btn.dataset.speed) - audioEngine.playbackRate) < 0.01);
      });
      return;
    }
    const band = e.target.closest("[data-eq-band]");
    if (band) {
      audioEngine.ensureGraph();
      const idx = Number(band.dataset.eqBand);
      const val = Number(band.value);
      audioEngine.setBandGain(idx, val);
      const lbl = document.getElementById(`eq-val-${idx}`);
      if (lbl) lbl.textContent = `${val > 0 ? "+" : ""}${val.toFixed(1)} dB`;

      $$("[data-eq-preset].active").forEach((el) => el.classList.remove("active"));
      const sel = document.getElementById("fx-eq-preset-select");
      if (sel && !sel.querySelector('option[value="Personalizado"]')) {
        const opt = document.createElement("option");
        opt.value = "Personalizado";
        opt.textContent = "Personalizado";
        sel.appendChild(opt);
      }
      if (sel) sel.value = "Personalizado";
      state.settings.eq_preset = "Personalizado";
      state.settings.eq_gains = [...audioEngine.eqGains];

      clearTimeout(eqSaveTimer);
      eqSaveTimer = setTimeout(() => {
        API.saveSettings({ eq_preset: "Personalizado", eq_gains: [...audioEngine.eqGains] }).catch(() => {});
      }, 350);
      return;
    }

    const fxSlider = e.target.closest("[data-fx-slider]");
    if (fxSlider) {
      const key = fxSlider.dataset.fxSlider || "";
      const [section, prop] = key.split(".");
      if (!section || !prop) return;
      const val = Number(fxSlider.value);
      audioEngine.updateEffectSection(section, { [prop]: val });
      const lbl = document.getElementById(`fx-val-${key.replace(".", "-")}`);
      if (lbl) lbl.textContent = formatFxValue(key, val);
      const nextFx = audioEngine.getEffectsConfig();
      state.settings.audio_effects = nextFx;

      clearTimeout(fxSaveTimer);
      fxSaveTimer = setTimeout(() => {
        API.saveSettings({ audio_effects: nextFx }).catch(() => {});
      }, 350);
    }
  });

  // Save playback session when app goes to background or closes; refresh queue/UI on resume
  window.addEventListener("pagehide", () => savePlaybackSession(true));
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      savePlaybackSession(true);
    } else {
      updatePlayerMetaUI();
      updatePlayPauseUI();
      renderRightPanelIfOpen();
      renderFsExtraIfOpen();
    }
  });
  window.addEventListener("focus", () => {
    renderRightPanelIfOpen();
    renderFsExtraIfOpen();
  });

  // Keyboard shortcuts
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      const ctxMenu = $("#context-menu");
      if (ctxMenu && !ctxMenu.hidden) {
        ctxMenu.hidden = true;
        return;
      }
      const modal = $("#modal-overlay");
      if (modal && !modal.hidden) {
        closeModal();
        return;
      }
      if (state.fsOpen) {
        state.fsOpen = false;
        $("#fullscreen-player")?.classList.remove("open");
        $("#fullscreen-player")?.setAttribute("aria-hidden", "true");
        return;
      }
    }
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select") return;
    if (e.code === "Space") {
      e.preventDefault();
      togglePlayPause();
    } else if (e.code === "ArrowRight") {
      audio.currentTime = Math.min(audio.duration || 0, audio.currentTime + 5);
    } else if (e.code === "ArrowLeft") {
      audio.currentTime = Math.max(0, audio.currentTime - 5);
    } else if (e.key.toLowerCase() === "m") {
      $("#btn-mute").click();
    } else if (e.key.toLowerCase() === "s") {
      $("#btn-shuffle").click();
    } else if (e.key.toLowerCase() === "r") {
      $("#btn-repeat").click();
    } else if (e.key.toLowerCase() === "l") {
      openRightPanel("lyrics");
    }
  });
  // Windows Taskbar Preview Thumbnail Toolbar actions (Prev / Play-Pause / Next)
  window.__dsoundTaskbarAction = (action) => {
    if (action === "prev") {
      $("#btn-prev")?.click();
    } else if (action === "play_pause") {
      togglePlayPause();
    } else if (action === "next") {
      $("#btn-next")?.click();
    }
  };
}

window.addEventListener("DOMContentLoaded", initApp);
