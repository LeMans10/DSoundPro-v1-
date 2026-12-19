/* ==========================================================================
   DSoundPro — Pure Stateless Helpers (ES Module)
   ========================================================================== */

export const FALLBACK_COVER = "/static/icons/icon-192.png";

export function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function resolveTrackCover(track, downloadedIds = null) {
  if (!track) return FALLBACK_COVER;
  const raw = track.cover_url || "";
  const isDl = Boolean(
    track.is_downloaded ||
      track.has_local_file ||
      (track.id && downloadedIds && downloadedIds.has(track.id))
  );
  if (isDl && track.id) {
    return `/api/tracks/${encodeURIComponent(track.id)}/cover`;
  }
  return raw || FALLBACK_COVER;
}

export function buildTrackCoverImgAttrs(track, downloadedIds = null) {
  const src = resolveTrackCover(track, downloadedIds);
  const remote = track && track.cover_url && track.cover_url !== src ? track.cover_url : "";
  return `src="${esc(src)}"${remote ? ` data-fallback-cover="${esc(remote)}"` : ""}`;
}

export function safeHexColor(val, fallback = "#1e4fa3") {
  const s = String(val || "").trim();
  return /^#[0-9a-fA-F]{3,8}$/.test(s) ? s : fallback;
}

export function safeGradient(val, fallback = "linear-gradient(135deg,#1e4fa3,#0b2254)") {
  const s = String(val || "").trim();
  if (/^linear-gradient\(\s*\d{1,3}deg\s*,\s*(?:#[0-9a-fA-F]{3,8}\s*,\s*){1,3}#[0-9a-fA-F]{3,8}\s*\)$/i.test(s)) {
    return s;
  }
  return safeHexColor(s, fallback);
}

export function fmtFans(n) {
  const v = Number(n) || 0;
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M seguidores`;
  if (v >= 1_000) return `${Math.round(v / 1_000)}K seguidores`;
  return v > 0 ? `${v} seguidores` : "Artista";
}

export function isTrackOfflineReady(track) {
  if (!track) return false;
  return Boolean(track.is_downloaded || track.has_local_file || String(track.id || "").startsWith("local:"));
}

export function fmtTime(sec) {
  if (!Number.isFinite(sec) || sec < 0) return "0:00";
  const s = Math.floor(sec);
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${r < 10 ? "0" : ""}${r}`;
}

export function fmtBytes(bytes) {
  if (!bytes) return "";
  const mb = bytes / (1024 * 1024);
  return mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.round(bytes / 1024)} KB`;
}

export function renderSkeletonMarkup(kind = "collection") {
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
