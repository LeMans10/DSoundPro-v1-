/* DSoundPro API Client */

const API = {
  async request(url, options = {}) {
    const { timeoutMs = 20000, signal: externalSignal, headers, ...rest } = options;
    const controller = new AbortController();
    const onExternalAbort = () => controller.abort();
    if (externalSignal) {
      if (externalSignal.aborted) controller.abort();
      else externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
    const timer = timeoutMs > 0 ? setTimeout(() => controller.abort(), timeoutMs) : null;
    try {
      const resp = await fetch(url, {
        headers: { "Content-Type": "application/json", ...(headers || {}) },
        signal: controller.signal,
        ...rest,
      });
      if (!resp.ok) {
        let msg = `Error ${resp.status}`;
        try {
          const data = await resp.json();
          if (data.detail) msg = data.detail;
        } catch (_) {}
        if (resp.status >= 500 && !String(url).startsWith("/api/telemetry") && window.DSoundTelemetry) {
          window.DSoundTelemetry.captureError(msg, {
            category: "api_http_error",
            errorType: `HTTP_${resp.status}`,
            context: { endpoint: String(url).split("?")[0], status: resp.status, method: rest.method || "GET" },
          });
        }
        throw new Error(msg);
      }
      return await resp.json();
    } catch (err) {
      if (err?.name === "AbortError") {
        if (externalSignal?.aborted) throw err;
        const timeoutMsg = "Tiempo de espera agotado al conectar con el servidor";
        if (!String(url).startsWith("/api/telemetry") && window.DSoundTelemetry) {
          window.DSoundTelemetry.captureError(timeoutMsg, {
            category: "api_timeout",
            errorType: "RequestTimeout",
            level: "warning",
            context: { endpoint: String(url).split("?")[0], timeout_ms: timeoutMs, method: rest.method || "GET" },
          });
        }
        throw new Error(timeoutMsg);
      }
      throw err;
    } finally {
      if (timer) clearTimeout(timer);
      if (externalSignal) externalSignal.removeEventListener("abort", onExternalAbort);
    }
  },

  cleanTrack(track) {
    if (!track) return {};
    return {
      id: String(track.id || ""),
      title: String(track.title || "Sin título"),
      artist: String(track.artist || "Artista desconocido"),
      album: String(track.album || ""),
      duration: Number(track.duration) || 0,
      cover_url: String(track.cover_url || ""),
      source: String(track.source || "online"),
      youtube_id: String(track.youtube_id || ""),
      preview_url: String(track.preview_url || ""),
    };
  },

  getHome() {
    return this.request("/api/home");
  },

  getForYou(limit = 12, opts = {}) {
    const params = new URLSearchParams({ limit: String(limit) });
    if (opts.refresh) params.set("refresh", "1");
    if (Array.isArray(opts.excludeIds) && opts.excludeIds.length) {
      params.set("exclude", opts.excludeIds.slice(0, 40).join(","));
    }
    return this.request(`/api/for-you?${params.toString()}`, { timeoutMs: 20000 });
  },

  search(q, mode = "all", opts = {}) {
    return this.request(`/api/search?q=${encodeURIComponent(q)}&mode=${encodeURIComponent(mode)}`, opts);
  },

  getRadioUpNext(seed, { exclude_ids = [], exclude_keys = [], mode = "mix", limit = 18 } = {}) {
    return this.request("/api/radio", {
      method: "POST",
      body: JSON.stringify({
        seed: this.cleanTrack(seed),
        exclude_ids,
        exclude_keys,
        mode,
        limit,
      }),
    });
  },

  sendTrackFeedback(track, event) {
    return this.request("/api/tracks/feedback", {
      method: "POST",
      body: JSON.stringify({ track: this.cleanTrack(track), event }),
    });
  },

  getTasteSummary() {
    return this.request("/api/taste");
  },

  resetTaste() {
    return this.request("/api/taste/reset", { method: "POST" });
  },

  // Multi-Profile & Backup
  getProfiles() {
    return this.request("/api/profiles");
  },

  createProfile(name, avatar_color = "#1e4fa3", switchNow = true) {
    return this.request("/api/profiles", {
      method: "POST",
      body: JSON.stringify({ name, avatar_color, switch: switchNow }),
    });
  },

  switchProfile(id) {
    return this.request(`/api/profiles/${encodeURIComponent(id)}/switch`, { method: "POST" });
  },

  updateProfile(id, name, avatar_color = "") {
    return this.request(`/api/profiles/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify({ name, avatar_color }),
    });
  },

  deleteProfile(id) {
    return this.request(`/api/profiles/${encodeURIComponent(id)}`, { method: "DELETE" });
  },

  importProfileJson(payload) {
    return this.request("/api/profiles/import", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getArtist(params = {}) {
    const qs = new URLSearchParams();
    if (params.id) qs.set("id", params.id);
    if (params.name) qs.set("name", params.name);
    return this.request(`/api/artist?${qs.toString()}`);
  },

  getAlbum(albumId) {
    return this.request(`/api/album/${encodeURIComponent(albumId)}`);
  },

  prefetchTrack(track) {
    return this.request("/api/tracks/prefetch", {
      method: "POST",
      body: JSON.stringify(this.cleanTrack(track)),
    });
  },

  prepareTrack(track) {
    return this.request("/api/tracks/prepare", {
      method: "POST",
      body: JSON.stringify(this.cleanTrack(track)),
    });
  },

  recordPlay(track) {
    return this.request("/api/tracks/play", {
      method: "POST",
      body: JSON.stringify(this.cleanTrack(track)),
    });
  },

  getLikes() {
    return this.request("/api/likes");
  },

  toggleLike(track) {
    return this.request("/api/likes/toggle", {
      method: "POST",
      body: JSON.stringify(this.cleanTrack(track)),
    });
  },

  getHistory() {
    return this.request("/api/history");
  },

  getLyrics(track) {
    return this.request(
      `/api/lyrics/${encodeURIComponent(track.id)}?title=${encodeURIComponent(track.title || "")}&artist=${encodeURIComponent(track.artist || "")}`
    );
  },

  // Playlists
  getPlaylists() {
    return this.request("/api/playlists");
  },

  getPlaylist(id) {
    return this.request(`/api/playlists/${encodeURIComponent(id)}`);
  },

  createPlaylist(name, description = "") {
    return this.request("/api/playlists", {
      method: "POST",
      body: JSON.stringify({ name, description }),
    });
  },

  updatePlaylist(id, name, description = "") {
    return this.request(`/api/playlists/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify({ name, description }),
    });
  },

  deletePlaylist(id) {
    return this.request(`/api/playlists/${encodeURIComponent(id)}`, {
      method: "DELETE",
    });
  },

  addTrackToPlaylist(playlistId, track) {
    return this.request(`/api/playlists/${encodeURIComponent(playlistId)}/tracks`, {
      method: "POST",
      body: JSON.stringify(this.cleanTrack(track)),
    });
  },

  removeTrackFromPlaylist(playlistId, trackId) {
    return this.request(
      `/api/playlists/${encodeURIComponent(playlistId)}/tracks/${encodeURIComponent(trackId)}`,
      { method: "DELETE" }
    );
  },

  reorderPlaylist(playlistId, trackIds) {
    return this.request(`/api/playlists/${encodeURIComponent(playlistId)}/reorder`, {
      method: "PUT",
      body: JSON.stringify({ track_ids: trackIds }),
    });
  },

  addTracksBatch(playlistId, tracks) {
    return this.request(`/api/playlists/${encodeURIComponent(playlistId)}/tracks/batch`, {
      method: "POST",
      timeoutMs: 60000,
      body: JSON.stringify({ tracks: (tracks || []).map((t) => this.cleanTrack(t)) }),
    });
  },

  getSmartPlaylists() {
    return this.request("/api/smart-playlists");
  },

  updateTrackMetadata(trackId, title, artist, album = "") {
    return this.request(`/api/tracks/${encodeURIComponent(trackId)}/metadata`, {
      method: "PUT",
      body: JSON.stringify({ title, artist, album }),
    });
  },

  deleteDownloadJob(trackId) {
    return this.request(`/api/downloads/job/${encodeURIComponent(trackId)}`, {
      method: "DELETE",
    });
  },

  retryDownloadJob(trackId) {
    return this.request(`/api/downloads/retry/${encodeURIComponent(trackId)}`, {
      method: "POST",
    });
  },

  checkYtdlpUpdate() {
    return this.request("/api/system/check-ytdlp", { timeoutMs: 10000 });
  },

  updateYtdlp() {
    return this.request("/api/system/update-ytdlp", {
      method: "POST",
      timeoutMs: 45000,
    });
  },

  rollbackYtdlp() {
    return this.request("/api/system/rollback-ytdlp", {
      method: "POST",
      timeoutMs: 15000,
    });
  },

  importYoutubePlaylist(url, name = "") {
    return this.request("/api/playlists/import-url", {
      method: "POST",
      timeoutMs: 180000,
      body: JSON.stringify({ url, name }),
    });
  },

  importCsvPlaylist(content, filename = "", name = "") {
    return this.request("/api/playlists/import-csv", {
      method: "POST",
      timeoutMs: 180000,
      body: JSON.stringify({ content, filename, name }),
    });
  },

  getTrackVersions(track) {
    return this.request("/api/tracks/versions", {
      method: "POST",
      timeoutMs: 30000,
      body: JSON.stringify({ track: this.cleanTrack(track) }),
    });
  },

  selectTrackSource(track, youtubeId, resolvedTitle = "") {
    return this.request("/api/tracks/source", {
      method: "POST",
      timeoutMs: 15000,
      body: JSON.stringify({
        track: this.cleanTrack(track),
        youtube_id: youtubeId,
        resolved_title: resolvedTitle,
      }),
    });
  },

  // Downloads
  getDownloads() {
    return this.request("/api/downloads");
  },

  startDownload(track, format = "mp3", bitrate = "320") {
    return this.request("/api/downloads/start", {
      method: "POST",
      body: JSON.stringify({ track: this.cleanTrack(track), format, bitrate }),
    });
  },

  deleteDownload(trackId) {
    return this.request(`/api/downloads/${encodeURIComponent(trackId)}`, {
      method: "DELETE",
    });
  },

  openDownloadsFolder() {
    return this.request("/api/downloads/open-folder", { method: "POST" });
  },

  async uploadLocalFiles(fileList) {
    const fd = new FormData();
    for (const f of fileList) fd.append("files", f);
    const resp = await fetch("/api/local/upload", { method: "POST", body: fd });
    if (!resp.ok) throw new Error("Error subiendo archivos locales");
    return resp.json();
  },

  // Settings & Network
  getSettings() {
    return this.request("/api/settings");
  },

  saveSettings(data) {
    return this.request("/api/settings", {
      method: "POST",
      body: JSON.stringify(data),
    });
  },

  getNetworkInfo() {
    return this.request("/api/network/info");
  },

  syncPullFromServer(serverUrl, token = "") {
    return this.request("/api/sync/pull", {
      method: "POST",
      body: JSON.stringify({ server_url: serverUrl, token }),
    });
  },

  syncPullDownloads(serverUrl, token = "") {
    return this.request("/api/sync/pull-downloads", {
      method: "POST",
      body: JSON.stringify({ server_url: serverUrl, token }),
    });
  },

  scanDeviceMusic() {
    return this.request("/api/local/scan-device", { method: "POST", timeoutMs: 25000 });
  },

  getLocalFolders() {
    return this.request("/api/local/folders", { timeoutMs: 12000 });
  },

  saveLocalFolders(folders) {
    return this.request("/api/local/folders", {
      method: "PUT",
      timeoutMs: 25000,
      body: JSON.stringify({ folders }),
    });
  },

  getDiagnostics(runProbe = false) {
    return this.request(`/api/diagnostics${runProbe ? "?test=1" : ""}`);
  },

  getListeningStats() {
    return this.request("/api/stats");
  },

  clearAudioCache() {
    return this.request("/api/cache/audio/clear", { method: "POST" });
  },

  setPlaylistAutoOffline(playlistId, enabled) {
    return this.request(`/api/playlists/${encodeURIComponent(playlistId)}/offline`, {
      method: "POST",
      body: JSON.stringify({ enabled: Boolean(enabled) }),
    });
  },

  // Telemetry & Bug Reporting
  sendTelemetryEvent(payload) {
    return this.request("/api/telemetry/event", {
      method: "POST",
      body: JSON.stringify(payload || {}),
      timeoutMs: 8000,
    });
  },

  submitBugReport({ category = "other", description = "", breadcrumbs = [], client_meta = {} } = {}) {
    return this.request("/api/telemetry/report", {
      method: "POST",
      body: JSON.stringify({ category, description, breadcrumbs, client_meta }),
      timeoutMs: 12000,
    });
  },

  testTelemetry() {
    return this.request("/api/telemetry/test", {
      method: "POST",
      timeoutMs: 12000,
    });
  },
};
