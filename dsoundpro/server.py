"""FastAPI backend server for DSoundPro (REST API, Range Audio Streaming, MP3 Downloads, QR Pairing, PWA)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import mimetypes
mimetypes.add_type("font/woff2", ".woff2")
import os
import re
import secrets
import subprocess
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

import httpx
import qrcode
from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from mutagen import File as MutagenFile
from pydantic import BaseModel, Field

from . import __version__
from .config import (
    COVERS_DIR,
    DATA_DIR,
    DEFAULT_PORT,
    DOWNLOADS_DIR,
    STATIC_DIR,
    UPLOADS_DIR,
    ensure_directories,
    get_local_ip,
    sanitize_filename,
)
from .database import Database
from .downloader import DownloadManager
from .music_engine import MusicEngine
from .radio_engine import RadioEngine
from .telemetry import (
    capture_bug_report,
    capture_exception_safe,
    capture_frontend_event,
    configure_telemetry,
    detect_platform_name,
    get_telemetry_status,
    send_test_event,
)
from .security import (
    MAX_AUDIO_UPLOAD_BYTES,
    MAX_PROFILE_IMPORT_BYTES,
    is_loopback_host,
    is_path_within,
    is_private_lan_url,
    is_safe_playlist_import_url,
    is_safe_youtube_url,
)

ensure_directories()
AUDIO_CACHE_DIR = DATA_DIR / "audio_cache"
AUDIO_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _audio_cache_path(track_id: str, censorship_filter: bool) -> Path:
    safe_key = hashlib.sha256(f"{track_id}:{int(censorship_filter)}".encode("utf-8")).hexdigest()[:32]
    return AUDIO_CACHE_DIR / f"{safe_key}.m4a"


def _audio_cache_stats() -> dict[str, Any]:
    AUDIO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    total = 0
    count = 0
    for f in AUDIO_CACHE_DIR.iterdir():
        if f.is_file() and f.suffix == ".m4a":
            try:
                total += f.stat().st_size
                count += 1
            except OSError:
                pass
    return {"count": count, "bytes": total, "mb": round(total / (1024 * 1024), 1)}


def _enforce_audio_cache_lru(max_mb: int) -> None:
    if max_mb <= 0:
        return
    limit_bytes = int(max_mb) * 1024 * 1024
    files: list[tuple[float, int, Path]] = []
    total = 0
    for f in AUDIO_CACHE_DIR.iterdir():
        if f.is_file() and f.suffix == ".m4a":
            try:
                st = f.stat()
                total += st.st_size
                files.append((st.st_mtime, st.st_size, f))
            except OSError:
                pass
    if total <= limit_bytes:
        return
    files.sort(key=lambda x: x[0])
    for _mtime, size, path in files:
        if total <= limit_bytes:
            break
        try:
            path.unlink(missing_ok=True)
            total -= size
        except OSError:
            pass


def _clear_audio_cache() -> dict[str, Any]:
    removed = 0
    for f in AUDIO_CACHE_DIR.iterdir():
        if f.is_file() and (f.suffix == ".m4a" or f.suffix == ".part"):
            try:
                f.unlink(missing_ok=True)
                removed += 1
            except OSError:
                pass
    return {"removed": removed, **_audio_cache_stats()}


def _evict_audio_cache_for_track(track_id: str) -> None:
    """Delete cached audio files (censored & uncensored) for a track when its source changes."""
    for cf in (False, True):
        p = _audio_cache_path(track_id, cf)
        try:
            p.unlink(missing_ok=True)
            p.with_suffix(".part").unlink(missing_ok=True)
        except OSError:
            pass


_AUDIO_CACHE_WARMING: set[str] = set()


def _schedule_audio_cache_warm(
    track_id: str,
    resolved: dict[str, Any],
    censorship_filter: bool,
    cache_limit_mb: int,
) -> None:
    """Warm LRU audio cache in background when Range requests prevent streaming-tee caching."""
    url = (resolved or {}).get("url") or ""
    if cache_limit_mb <= 0 or not url or not is_safe_external_url(url):
        return
    cache_file = _audio_cache_path(track_id, censorship_filter)
    warm_key = f"{track_id}:{int(censorship_filter)}"
    if cache_file.is_file() or warm_key in _AUDIO_CACHE_WARMING:
        return
    _AUDIO_CACHE_WARMING.add(warm_key)

    async def _warm() -> None:
        part_path = cache_file.with_suffix(f".warm_{secrets.token_hex(4)}.part")
        try:
            AUDIO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            client = _get_stream_http_client()
            hdrs = dict(resolved.get("headers") or {})
            async with client.stream("GET", url, headers=hdrs) as resp:
                if resp.status_code >= 400:
                    return
                expected = int(resp.headers.get("content-length") or 0)
                written = 0
                with open(part_path, "wb") as fh:
                    async for chunk in resp.aiter_bytes(chunk_size=65536):
                        if chunk:
                            fh.write(chunk)
                            written += len(chunk)
                if written > 16384 and (expected == 0 or written >= expected):
                    if not cache_file.is_file():
                        part_path.replace(cache_file)
                        _enforce_audio_cache_lru(cache_limit_mb)
        except Exception:
            pass
        finally:
            part_path.unlink(missing_ok=True)
            _AUDIO_CACHE_WARMING.discard(warm_key)

    try:
        asyncio.create_task(_warm())
    except RuntimeError:
        _AUDIO_CACHE_WARMING.discard(warm_key)

db = Database()
engine = MusicEngine(db)
radio = RadioEngine(engine, db)
downloader = DownloadManager(db)

SESSION_TOKEN = secrets.token_urlsafe(24)
AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac", ".webm"}
_stream_http_client: httpx.AsyncClient | None = None


def _get_stream_http_client() -> httpx.AsyncClient:
    global _stream_http_client
    if _stream_http_client is None or _stream_http_client.is_closed:
        _stream_http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            follow_redirects=True,
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )
    return _stream_http_client


from .ytdlp_updater import (
    activate_ytdlp_override,
    check_ytdlp_update,
    rollback_ytdlp_override,
    schedule_background_auto_update,
    update_ytdlp_now,
)

activate_ytdlp_override()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _stream_http_client
    ensure_directories()
    _scan_downloads_folder_sync()
    st = db.get_settings()
    configure_telemetry(
        enabled=bool(st.get("telemetry_enabled", False)),
        dsn=str(st.get("telemetry_dsn") or ""),
        install_id=str(st.get("telemetry_install_id") or ""),
    )
    _get_stream_http_client()
    schedule_background_auto_update(db, on_updated=lambda _res: engine._stream_cache.clear())
    yield
    if _stream_http_client is not None and not _stream_http_client.is_closed:
        await _stream_http_client.aclose()
        _stream_http_client = None
    await engine.close()
    db.close()


app = FastAPI(title="DSoundPro API", version=__version__, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?$",
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Range", "X-DSound-Token"],
)


@app.middleware("http")
async def security_and_lan_auth_middleware(request: Request, call_next):
    path = request.url.path
    client_host = request.client.host if request.client else None
    is_local = is_loopback_host(client_host)

    # Hand off QR token on root navigation into HttpOnly session cookie
    q_token = request.query_params.get("token")
    if path == "/" and q_token and secrets.compare_digest(q_token, SESSION_TOKEN):
        resp = RedirectResponse(url="/", status_code=302)
        resp.set_cookie(
            key="dsoundpro_session",
            value=SESSION_TOKEN,
            httponly=True,
            samesite="lax",
            path="/",
        )
        return resp

    # Require session cookie or X-DSound-Token for non-loopback LAN clients
    if not is_local and request.method != "OPTIONS":
        is_public_asset = (
            path == "/api/health"
            or path in ("/manifest.json", "/sw.js")
            or path.startswith("/static/")
        )
        if not is_public_asset:
            cookie_tok = request.cookies.get("dsoundpro_session") or ""
            header_tok = request.headers.get("x-dsound-token") or ""
            tok = header_tok or q_token or cookie_tok
            if not (tok and secrets.compare_digest(tok, SESSION_TOKEN)):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Acceso denegado. Escanea el código QR actualizado desde DSoundPro."},
                )

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


# ------------------------------------------------------------------
# Request Models
# ------------------------------------------------------------------


class TrackPayload(BaseModel):
    id: str
    title: str
    artist: str = "Artista desconocido"
    album: str = ""
    duration: int = 0
    cover_url: str = ""
    source: str = "online"
    youtube_id: str = ""
    preview_url: str = ""


class DownloadRequest(BaseModel):
    track: TrackPayload
    format: str = "mp3"
    bitrate: str = "320"


class PlaylistCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: str = ""
    cover_gradient: str = ""


class PlaylistUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: str = ""


class SettingsUpdate(BaseModel):
    download_format: str | None = None
    download_bitrate: str | None = None
    eq_preset: str | None = None
    eq_gains: list[float] | None = None
    custom_eq_presets: dict[str, list[float]] | None = None
    audio_effects: dict[str, Any] | None = None
    crossfade: bool | None = None
    normalize_volume: bool | None = None
    censorship_filter: bool | None = None
    audio_cache_mb: int | None = None
    audio_output_id: str | None = None
    audio_output_label: str | None = None
    autoplay_radio: bool | None = None
    auto_update_ytdlp: bool | None = None
    local_music_folders: list[str] | None = None
    local_music_folders_configured: bool | None = None
    theme_color: str | None = None
    dynamic_ambient: bool | None = None
    telemetry_enabled: bool | None = None
    telemetry_notice_seen: bool | None = None
    telemetry_dsn: str | None = None


class PlaylistImportCsvRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=2_000_000)
    filename: str = ""
    name: str = ""


class TrackVersionsRequest(BaseModel):
    track: TrackPayload


class TrackSelectSourceRequest(BaseModel):
    track: TrackPayload
    youtube_id: str = Field(..., min_length=6, max_length=24)
    resolved_title: str = ""


class PlaylistBatchTracksRequest(BaseModel):
    tracks: list[TrackPayload] = Field(..., min_length=1, max_length=300)


class TrackMetadataUpdateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    artist: str = Field(..., min_length=1, max_length=160)
    album: str = Field("", max_length=160)


class RadioRequest(BaseModel):
    seed: TrackPayload
    exclude_ids: list[str] = Field(default_factory=list)
    exclude_keys: list[str] = Field(default_factory=list)
    mode: str = "mix"
    limit: int = Field(18, ge=5, le=30)


class FeedbackRequest(BaseModel):
    track: TrackPayload
    event: str = Field(..., min_length=2, max_length=24)


class ProfileCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=40)
    avatar_color: str = "#1e4fa3"
    switch: bool = True


class ProfileUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=40)
    avatar_color: str = ""


class PlaylistReorderRequest(BaseModel):
    track_ids: list[str] = Field(default_factory=list)


class PlaylistImportUrlRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)
    name: str = ""


class PlaylistOfflineRequest(BaseModel):
    enabled: bool = True


class SyncPullRequest(BaseModel):
    server_url: str = Field(..., min_length=7, max_length=512)
    token: str = Field("", max_length=256)


class TelemetryEventRequest(BaseModel):
    category: str = Field("js_runtime", max_length=64)
    level: str = Field("error", max_length=20)
    error_type: str = Field("FrontendError", max_length=120)
    message: str = Field("", max_length=1000)
    stack: str = Field("", max_length=6000)
    context: dict[str, Any] = Field(default_factory=dict)
    breadcrumbs: list[dict[str, Any]] = Field(default_factory=list)


class TelemetryBugReportRequest(BaseModel):
    category: str = Field("other", max_length=48)
    description: str = Field(..., min_length=3, max_length=3000)
    breadcrumbs: list[dict[str, Any]] = Field(default_factory=list)
    client_meta: dict[str, Any] = Field(default_factory=dict)


# ------------------------------------------------------------------
# Helper: Extract tags & cover art from local audio files
# ------------------------------------------------------------------


def _extract_local_metadata(file_path: Path, track_id: str) -> dict[str, Any]:
    title = file_path.stem
    artist = "Música Local"
    album = "Archivo Local"
    duration = 0
    cover_url = ""

    if " - " in title:
        parts = title.split(" - ", 1)
        artist, title = parts[0].strip(), parts[1].strip()

    try:
        audio = MutagenFile(str(file_path))
        if audio is not None:
            if getattr(audio, "info", None) and getattr(audio.info, "length", None):
                duration = int(audio.info.length)
            tags = audio.tags
            if tags:
                # ID3 (MP3)
                if "TIT2" in tags:
                    title = str(tags["TIT2"])
                elif "\xa9nam" in tags:
                    title = str(tags["\xa9nam"][0])
                elif "title" in tags:
                    title = str(tags["title"][0])

                if "TPE1" in tags:
                    artist = str(tags["TPE1"])
                elif "\xa9ART" in tags:
                    artist = str(tags["\xa9ART"][0])
                elif "artist" in tags:
                    artist = str(tags["artist"][0])

                if "TALB" in tags:
                    album = str(tags["TALB"])
                elif "\xa9alb" in tags:
                    album = str(tags["\xa9alb"][0])
                elif "album" in tags:
                    album = str(tags["album"][0])

                # Embedded cover art
                art_bytes: bytes | None = None
                for key in list(tags.keys()):
                    if key.startswith("APIC"):
                        art_bytes = tags[key].data
                        break
                if art_bytes is None and "covr" in tags and tags["covr"]:
                    art_bytes = bytes(tags["covr"][0])
                if art_bytes is None and hasattr(audio, "pictures") and audio.pictures:
                    art_bytes = audio.pictures[0].data

                if art_bytes:
                    cover_file = COVERS_DIR / f"{track_id}.jpg"
                    cover_file.write_bytes(art_bytes)
                    cover_url = f"/api/covers/{cover_file.name}"
    except Exception:
        pass

    return {
        "id": track_id,
        "title": title,
        "artist": artist,
        "album": album,
        "duration": duration,
        "cover_url": cover_url,
        "source": "local",
        "local_path": str(file_path),
        "file_format": file_path.suffix.lstrip(".").lower(),
        "file_size": file_path.stat().st_size,
        "is_downloaded": True,
        "is_local_import": True,
    }


def _scan_downloads_folder_sync() -> int:
    """Register any manually placed audio files in downloads/ so they appear in DSoundPro."""
    existing_paths = {
        Path(t["local_path"]).resolve()
        for t in db.get_downloaded_tracks()
        if t.get("local_path") and Path(t["local_path"]).exists()
    }
    added = 0
    for f in DOWNLOADS_DIR.iterdir():
        if f.is_file() and f.suffix.lower() in AUDIO_EXTS:
            if f.resolve() in existing_paths:
                continue
            tid = "loc_" + hashlib.sha1(str(f.resolve()).encode("utf-8")).hexdigest()[:12]
            meta = _extract_local_metadata(f, tid)
            meta["is_local_import"] = False
            meta["is_downloaded"] = True
            db.upsert_track(meta)
            added += 1
    return added


# ------------------------------------------------------------------
# Core Discovery & Search Endpoints
# ------------------------------------------------------------------


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "app": "DSoundPro", "version": __version__}


@app.get("/api/home")
async def api_home() -> dict[str, Any]:
    return await engine.get_home_feed()


@app.get("/api/search")
async def api_search(
    q: str = Query(..., min_length=1),
    mode: str = Query("all"),
    limit: int = Query(24, ge=1, le=40),
) -> dict[str, Any]:
    return await engine.search(q, mode=mode, limit=limit)


@app.post("/api/radio")
async def api_radio(payload: RadioRequest) -> dict[str, Any]:
    """Generate a YouTube Music-style algorithmic 'Up Next' radio queue from a seed track."""
    return await radio.generate_up_next(
        payload.seed.model_dump(),
        exclude_ids=payload.exclude_ids,
        exclude_keys=payload.exclude_keys,
        mode=payload.mode,
        limit=payload.limit,
    )


@app.get("/api/for-you")
async def api_for_you(
    limit: int = Query(12, ge=4, le=24),
    refresh: bool = Query(False),
    exclude: str = Query(""),
) -> dict[str, Any]:
    """Generate personalized 'Recomendado para ti' tracks from the active profile's tastes."""
    excl_ids = {x.strip() for x in (exclude or "").split(",") if x.strip()}
    return await radio.generate_for_you(limit=limit, refresh=refresh, exclude_ids=excl_ids)


@app.post("/api/tracks/feedback")
async def api_track_feedback(payload: FeedbackRequest) -> dict[str, Any]:
    """Record implicit/explicit feedback (complete, skip, dismiss) to refine taste learning."""
    res = db.record_feedback(payload.track.model_dump(), payload.event)
    if payload.event in ("complete", "dismiss"):
        radio._for_you_cache.pop(getattr(db, "active_profile_id", "default"), None)
    return res


@app.get("/api/taste")
async def api_taste_summary() -> dict[str, Any]:
    """Return a clean summary of learned artist affinities and listening stats for the active profile."""
    profile = db.get_taste_profile()
    return {
        "top_artists": profile["top_artists"],
        "stats": profile["stats"],
    }


@app.post("/api/taste/reset")
async def api_taste_reset() -> dict[str, Any]:
    """Reset learned taste scores & skip/dismiss feedback for the active profile."""
    db.reset_taste_profile()
    radio.invalidate_caches()
    return {"reset": True}


# ------------------------------------------------------------------
# Track Registration, History, Likes, Lyrics
# ------------------------------------------------------------------


@app.get("/api/artist")
async def api_artist(
    id: str = Query("", alias="id"),
    name: str = Query(""),
) -> dict[str, Any]:
    return await engine.get_artist_detail(artist_id=id, name=name)


@app.get("/api/album/{album_id}")
async def api_album(album_id: str) -> dict[str, Any]:
    res = await engine.get_album_detail(album_id)
    if not res:
        raise HTTPException(status_code=404, detail="Álbum no encontrado.")
    return res


@app.post("/api/tracks/prefetch")
async def api_prefetch_track(track: TrackPayload) -> dict[str, Any]:
    """Ensure track exists in DB, pre-resolve stream URL, and warm LRU audio cache."""
    saved = db.upsert_track(track.model_dump())
    lp = saved.get("local_path") or ""
    if not (lp and Path(lp).is_file()):
        async def _bg() -> None:
            try:
                resolved = await engine.resolve_stream(saved)
                st_now = db.get_settings()
                _schedule_audio_cache_warm(
                    saved["id"],
                    resolved,
                    bool(st_now.get("censorship_filter", False)),
                    int(st_now.get("audio_cache_mb", 300) or 0),
                )
            except Exception:
                pass
        asyncio.create_task(_bg())
    return {"prefetching": True, "track_id": saved["id"]}


@app.post("/api/tracks/play")
async def api_record_play(track: TrackPayload) -> dict[str, Any]:
    saved = db.record_play(track.model_dump())
    return {"track": saved}


@app.post("/api/tracks/prepare")
async def api_prepare_track(track: TrackPayload) -> dict[str, Any]:
    """Ensure a track is persisted in SQLite before streaming or downloading."""
    saved = db.upsert_track(track.model_dump())
    return {"track": saved}


@app.get("/api/likes")
async def api_get_likes() -> dict[str, Any]:
    return {"tracks": db.get_liked_tracks()}


@app.post("/api/likes/toggle")
async def api_toggle_like(track: TrackPayload) -> dict[str, Any]:
    liked = db.toggle_like(track.model_dump())
    return {"track_id": track.id, "is_liked": liked}


@app.get("/api/history")
async def api_get_history() -> dict[str, Any]:
    return {
        "recently_played": db.get_recently_played(30),
        "most_played": db.get_most_played(16),
    }


@app.get("/api/lyrics/{track_id}")
async def api_lyrics(
    track_id: str,
    title: str = Query(""),
    artist: str = Query(""),
) -> dict[str, Any]:
    track = db.get_track(track_id) or {"id": track_id, "title": title, "artist": artist}
    if title and not track.get("title"):
        track["title"] = title
    if artist and not track.get("artist"):
        track["artist"] = artist
    return await engine.get_lyrics(track)


# ------------------------------------------------------------------
# Audio Streaming Proxy (Local + Online Full-Length with Range Support)
# ------------------------------------------------------------------


@app.get("/api/stream/{track_id}")
async def api_stream_track(track_id: str, request: Request, retry: int = Query(0)):
    track = db.get_track(track_id)
    if not track:
        raise HTTPException(status_code=404, detail="Canción no encontrada.")

    # 1. Serve immediately from disk if downloaded or locally imported (containment-checked)
    local_path = track.get("local_path") or ""
    if local_path:
        lp_obj = Path(local_path)
        allowed_read_dirs = (DOWNLOADS_DIR, UPLOADS_DIR, Path.home() / "Music")
        if is_path_within(lp_obj, allowed_read_dirs) and lp_obj.suffix.lower() in AUDIO_EXTS and lp_obj.is_file():
            mime, _ = mimetypes.guess_type(str(lp_obj))
            return FileResponse(
                path=str(lp_obj),
                media_type=mime or "audio/mpeg",
                headers={"Accept-Ranges": "bytes", "Cache-Control": "public, max-age=3600"},
            )

    if retry:
        engine.invalidate_stream_cache(track_id)

    settings_now = db.get_settings()
    censorship_filter = bool(settings_now.get("censorship_filter", False))
    cache_limit_mb = int(settings_now.get("audio_cache_mb", 300) or 0)
    cache_file = _audio_cache_path(track_id, censorship_filter)

    # 1b. Serve immediately from LRU offline audio cache if available (and not retrying)
    if not retry and cache_limit_mb > 0 and cache_file.is_file() and cache_file.stat().st_size > 16384:
        try:
            os.utime(cache_file, None)
        except OSError:
            pass
        return FileResponse(
            path=str(cache_file),
            media_type="audio/mp4",
            headers={"Accept-Ranges": "bytes", "Cache-Control": "public, max-age=3600", "X-DSound-Cache": "HIT"},
        )

    # 2. Resolve online full-length stream and proxy with HTTP Range support
    try:
        resolved = await engine.resolve_stream(track)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    range_header = request.headers.get("range")
    upstream_headers = dict(resolved.get("headers") or {})
    if range_header:
        upstream_headers["Range"] = range_header

    client = _get_stream_http_client()
    req = client.build_request("GET", resolved["url"], headers=upstream_headers)
    upstream = await client.send(req, stream=True)

    # Retry once if cached URL expired (403/410)
    if upstream.status_code in (403, 410):
        await upstream.aclose()
        engine.invalidate_stream_cache(track_id)
        try:
            resolved = await engine.resolve_stream(track)
            upstream_headers = dict(resolved.get("headers") or {})
            if range_header:
                upstream_headers["Range"] = range_header
            req = client.build_request("GET", resolved["url"], headers=upstream_headers)
            upstream = await client.send(req, stream=True)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    if upstream.status_code >= 400:
        status_code = upstream.status_code
        await upstream.aclose()
        raise HTTPException(status_code=502, detail=f"Fuente de audio respondió {status_code}")

    resp_headers: dict[str, str] = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "no-store",
    }
    for h in ("content-length", "content-range"):
        val = upstream.headers.get(h)
        if val:
            resp_headers[h.title()] = val

    media_type = upstream.headers.get("content-type") or resolved.get("mime") or "audio/mp4"

    should_cache = False
    expected_total_bytes = 0
    if cache_limit_mb > 0 and not cache_file.is_file():
        if upstream.status_code == 200:
            should_cache = True
            expected_total_bytes = int(upstream.headers.get("content-length") or 0)
        elif upstream.status_code == 206:
            cr = upstream.headers.get("content-range") or ""
            m_cr = re.match(r"bytes\s+0-(\d+)/(\d+)", cr)
            if m_cr and int(m_cr.group(1)) + 1 == int(m_cr.group(2)):
                should_cache = True
                expected_total_bytes = int(m_cr.group(2))

    if not should_cache and cache_limit_mb > 0 and not cache_file.is_file():
        _schedule_audio_cache_warm(track_id, resolved, censorship_filter, cache_limit_mb)

    async def _body_iter():
        part_path = cache_file.with_suffix(".part") if should_cache else None
        fh = None
        written = 0
        completed = False
        if part_path is not None:
            try:
                AUDIO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                fh = open(part_path, "wb")
            except OSError:
                fh = None
        try:
            async for chunk in upstream.aiter_bytes(chunk_size=65536):
                if fh is not None and chunk:
                    try:
                        fh.write(chunk)
                        written += len(chunk)
                    except OSError:
                        try:
                            fh.close()
                        except Exception:
                            pass
                        fh = None
                yield chunk
            completed = True
        finally:
            await upstream.aclose()
            if fh is not None:
                try:
                    fh.close()
                except Exception:
                    pass
            if part_path is not None:
                ok_size = completed and written > 16384 and (expected_total_bytes == 0 or written >= expected_total_bytes)
                if ok_size:
                    try:
                        part_path.replace(cache_file)
                        _enforce_audio_cache_lru(cache_limit_mb)
                    except OSError:
                        part_path.unlink(missing_ok=True)
                else:
                    part_path.unlink(missing_ok=True)

    return StreamingResponse(
        _body_iter(),
        status_code=upstream.status_code,
        media_type=media_type,
        headers=resp_headers,
    )


# ------------------------------------------------------------------
# Downloads (Universal MP3/M4A for External Players & Mobile)
# ------------------------------------------------------------------


@app.post("/api/downloads/start")
async def api_start_download(payload: DownloadRequest) -> dict[str, Any]:
    track_data = payload.track.model_dump()
    job = await downloader.enqueue_download(
        track_data,
        fmt=payload.format,
        bitrate=payload.bitrate,
    )
    # Proactively cache lyrics in SQLite so downloaded tracks have lyrics offline
    async def _cache_lyrics_bg() -> None:
        try:
            await engine.get_lyrics(track_data)
        except Exception:
            pass

    asyncio.create_task(_cache_lyrics_bg())
    return {"job": job}


@app.get("/api/downloads")
async def api_list_downloads() -> dict[str, Any]:
    _scan_downloads_folder_sync()
    return {
        "tracks": db.get_downloaded_tracks(),
        "jobs": downloader.get_all_jobs(),
        "downloads_dir": str(DOWNLOADS_DIR),
        "device_id": _get_device_id(),
    }


@app.get("/api/downloads/status/{track_id}")
async def api_download_status(track_id: str) -> dict[str, Any]:
    job = downloader.get_job(track_id)
    track = db.get_track(track_id)
    return {"job": job, "track": track}


@app.delete("/api/downloads/job/{track_id}")
async def api_dismiss_download_job(track_id: str) -> dict[str, Any]:
    removed = downloader.dismiss_job(track_id)
    return {"dismissed": removed, "jobs": downloader.get_all_jobs()}


@app.post("/api/downloads/retry/{track_id}")
async def api_retry_download_job(track_id: str) -> dict[str, Any]:
    track = db.get_track(track_id)
    if not track:
        raise HTTPException(status_code=404, detail="Canción no encontrada.")
    old_job = downloader.get_job(track_id) or {}
    st = db.get_settings()
    fmt = old_job.get("format") or st.get("download_format", "mp3")
    br = old_job.get("bitrate") or st.get("download_bitrate", "320")
    downloader.dismiss_job(track_id)
    job = await downloader.enqueue_download(track, fmt=fmt, bitrate=br)
    return {"job": job}


@app.get("/api/downloads/{track_id}/file")
async def api_download_file(track_id: str):
    """Serve the downloaded MP3/M4A as a browser/mobile attachment for external players."""
    track = db.get_track(track_id)
    if not track or not track.get("local_path"):
        raise HTTPException(status_code=404, detail="Archivo no descargado todavía.")
    path = Path(track["local_path"])
    if not (is_path_within(path, (DOWNLOADS_DIR, UPLOADS_DIR, Path.home() / "Music")) and path.suffix.lower() in AUDIO_EXTS):
        raise HTTPException(status_code=403, detail="Ruta de archivo no permitida.")
    if not path.is_file():
        db.remove_download_flag(track_id)
        raise HTTPException(status_code=404, detail="El archivo ya no existe en disco.")

    mime, _ = mimetypes.guess_type(str(path))
    safe_ascii = sanitize_filename(path.stem).encode("ascii", "ignore").decode("ascii") or "track"
    ext = path.suffix.lower() or ".mp3"
    utf8_name = quote(path.name)
    return FileResponse(
        path=str(path),
        media_type=mime or "audio/mpeg",
        headers={
            "Content-Disposition": f"attachment; filename=\"{safe_ascii}{ext}\"; filename*=UTF-8''{utf8_name}"
        },
    )


@app.delete("/api/downloads/{track_id}")
async def api_delete_download(track_id: str) -> dict[str, Any]:
    track = db.get_track(track_id)
    if not track:
        raise HTTPException(status_code=404, detail="Canción no encontrada.")
    local_path = track.get("local_path") or ""
    if local_path:
        p = Path(local_path)
        if is_path_within(p, (DOWNLOADS_DIR, UPLOADS_DIR)) and p.is_file():
            try:
                p.unlink()
            except OSError:
                pass
    if track.get("is_local_import"):
        db.delete_local_track(track_id)
    else:
        db.remove_download_flag(track_id)
    downloader.jobs.pop(track_id, None)
    return {"deleted": True, "track_id": track_id}


@app.post("/api/downloads/open-folder")
async def api_open_downloads_folder(request: Request) -> dict[str, Any]:
    client_host = request.client.host if request.client else None
    if not is_loopback_host(client_host):
        raise HTTPException(status_code=403, detail="Solo disponible desde el ordenador local.")
    ensure_directories()
    folder = str(DOWNLOADS_DIR)
    try:
        if sys.platform.startswith("win"):
            os.startfile(folder)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])
        return {"opened": True, "path": folder}
    except Exception as exc:
        return {"opened": False, "path": folder, "error": str(exc)}


# ------------------------------------------------------------------
# Local Music Upload (Import MP3/M4A/WAV/FLAC from PC or Phone)
# ------------------------------------------------------------------


@app.post("/api/local/upload")
async def api_upload_local_audio(files: list[UploadFile] = File(...)) -> dict[str, Any]:
    ensure_directories()
    imported: list[dict[str, Any]] = []
    for file in files:
        orig_name = file.filename or "audio.mp3"
        ext = Path(orig_name).suffix.lower()
        if ext not in AUDIO_EXTS:
            continue
        track_id = f"imp_{uuid.uuid4().hex[:12]}"
        safe_stem = sanitize_filename(Path(orig_name).stem)
        dest = UPLOADS_DIR / f"{safe_stem}_{track_id[-4:]}{ext}"
        written = 0
        try:
            with dest.open("wb") as out_f:
                while chunk := await file.read(65536):
                    written += len(chunk)
                    if written > MAX_AUDIO_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail=f"El archivo '{orig_name}' supera el límite de 50 MB.",
                        )
                    out_f.write(chunk)
        except HTTPException:
            dest.unlink(missing_ok=True)
            raise
        except Exception as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=f"Error guardando archivo: {exc}") from exc
        meta = _extract_local_metadata(dest, track_id)
        saved = db.upsert_track(meta)
        imported.append(saved)
    return {"imported": imported, "count": len(imported)}


def _extract_embedded_cover(file_path: Path) -> bytes | None:
    """Extract embedded cover art bytes from MP3 (APIC), M4A (covr), or FLAC/OGG audio files."""
    try:
        audio = MutagenFile(str(file_path))
        if audio is not None:
            tags = getattr(audio, "tags", None)
            if tags:
                for key in list(tags.keys()):
                    if str(key).startswith("APIC"):
                        data = getattr(tags[key], "data", None)
                        if data:
                            return bytes(data)
                if "covr" in tags and tags["covr"]:
                    return bytes(tags["covr"][0])
                if "metadata_block_picture" in tags and tags["metadata_block_picture"]:
                    import base64
                    from mutagen.flac import Picture

                    raw_pic = base64.b64decode(tags["metadata_block_picture"][0])
                    return bytes(Picture(raw_pic).data)
            if hasattr(audio, "pictures") and audio.pictures:
                data = getattr(audio.pictures[0], "data", None)
                if data:
                    return bytes(data)
    except Exception:
        pass
    # Fallback: read ID3 header directly (handles MP3s where MPEG frame sync fails)
    try:
        from mutagen.id3 import ID3

        id3 = ID3(str(file_path))
        for key in list(id3.keys()):
            if str(key).startswith("APIC"):
                data = getattr(id3[key], "data", None)
                if data:
                    return bytes(data)
    except Exception:
        return None
    return None


def _ensure_local_track_cover(track: dict[str, Any] | None) -> Path | None:
    """Return cached local cover path for a track, extracting embedded MP3/M4A art on demand."""
    if not track or not track.get("id"):
        return None
    safe_id = re.sub(r"[^a-zA-Z0-9._-]", "_", str(track["id"]))
    cover_file = COVERS_DIR / f"{safe_id}.jpg"
    if is_path_within(cover_file, (COVERS_DIR,)) and cover_file.is_file() and cover_file.stat().st_size > 100:
        return cover_file

    # Also check legacy cover_url pointing to /api/covers/<file>
    raw_cov = str(track.get("cover_url") or "")
    if raw_cov.startswith("/api/covers/"):
        legacy = COVERS_DIR / Path(raw_cov[len("/api/covers/"):]).name
        if is_path_within(legacy, (COVERS_DIR,)) and legacy.is_file() and legacy.stat().st_size > 100:
            return legacy

    local_path_str = track.get("local_path") or ""
    if local_path_str:
        local_path = Path(local_path_str)
        allowed_cover_dirs = (DOWNLOADS_DIR, UPLOADS_DIR, Path.home() / "Music")
        if is_path_within(local_path, allowed_cover_dirs) and local_path.suffix.lower() in AUDIO_EXTS and local_path.is_file():
            art_bytes = _extract_embedded_cover(local_path)
            if art_bytes and len(art_bytes) > 100:
                try:
                    cover_file.write_bytes(art_bytes)
                    return cover_file
                except Exception:
                    return None
    return None


@app.get("/api/covers/{filename}")
async def api_local_cover(filename: str):
    safe = Path(filename).name
    path = COVERS_DIR / safe
    if not is_path_within(path, (COVERS_DIR,)) or not path.is_file():
        raise HTTPException(status_code=404, detail="Portada no encontrada.")
    return FileResponse(str(path), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/tracks/{track_id}/cover")
async def api_track_local_cover(track_id: str):
    """Serve embedded or cached local cover art for downloaded/local tracks (works 100% offline)."""
    track = db.get_track(track_id)
    cover_path = await asyncio.to_thread(_ensure_local_track_cover, track)
    if cover_path is None:
        raise HTTPException(status_code=404, detail="Portada local no encontrada.")
    return FileResponse(str(cover_path), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


# ------------------------------------------------------------------
# Playlists CRUD
# ------------------------------------------------------------------


@app.get("/api/playlists")
async def api_list_playlists() -> dict[str, Any]:
    return {"playlists": db.list_playlists()}


@app.post("/api/playlists")
async def api_create_playlist(payload: PlaylistCreate) -> dict[str, Any]:
    pl = db.create_playlist(payload.name, payload.description, payload.cover_gradient)
    return {"playlist": pl}


@app.get("/api/playlists/{playlist_id}")
async def api_get_playlist(playlist_id: str) -> dict[str, Any]:
    pl = db.get_playlist(playlist_id)
    if not pl:
        raise HTTPException(status_code=404, detail="Playlist no encontrada.")
    return {"playlist": pl}


@app.put("/api/playlists/{playlist_id}")
async def api_update_playlist(playlist_id: str, payload: PlaylistUpdate) -> dict[str, Any]:
    pl = db.update_playlist(playlist_id, payload.name, payload.description)
    if not pl:
        raise HTTPException(status_code=404, detail="Playlist no encontrada.")
    return {"playlist": pl}


@app.delete("/api/playlists/{playlist_id}")
async def api_delete_playlist(playlist_id: str) -> dict[str, Any]:
    ok = db.delete_playlist(playlist_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Playlist no encontrada.")
    return {"deleted": True}


@app.post("/api/playlists/{playlist_id}/tracks")
async def api_add_playlist_track(playlist_id: str, track: TrackPayload) -> dict[str, Any]:
    td = track.model_dump()
    pl = db.add_track_to_playlist(playlist_id, td)
    if not pl:
        raise HTTPException(status_code=404, detail="Playlist no encontrada.")
    auto_queued = False
    if pl.get("auto_offline"):
        stored = db.get_track(td.get("id", "")) or td
        if not stored.get("is_downloaded") and not stored.get("local_path"):
            st = db.get_settings()
            await downloader.enqueue_download(
                stored,
                fmt=st.get("download_format", "mp3"),
                bitrate=st.get("download_bitrate", "320"),
            )
            auto_queued = True
    return {"playlist": pl, "auto_download_queued": auto_queued}


@app.post("/api/playlists/{playlist_id}/offline")
async def api_playlist_auto_offline(playlist_id: str, payload: PlaylistOfflineRequest) -> dict[str, Any]:
    pl = db.set_playlist_auto_offline(playlist_id, payload.enabled)
    if not pl:
        raise HTTPException(status_code=404, detail="Playlist no encontrada.")
    queued = 0
    if payload.enabled:
        st = db.get_settings()
        fmt = st.get("download_format", "mp3")
        br = st.get("download_bitrate", "320")
        for tr in pl.get("tracks") or []:
            if not tr.get("is_downloaded") and not tr.get("local_path"):
                await downloader.enqueue_download(tr, fmt=fmt, bitrate=br)
                queued += 1
    return {"playlist": pl, "queued_downloads": queued}


@app.post("/api/playlists/{playlist_id}/tracks/batch")
async def api_add_playlist_tracks_batch(playlist_id: str, payload: PlaylistBatchTracksRequest) -> dict[str, Any]:
    raw_tracks = [t.model_dump() for t in payload.tracks]
    pl = db.add_tracks_to_playlist_batch(playlist_id, raw_tracks)
    if not pl:
        raise HTTPException(status_code=404, detail="Playlist no encontrada.")
    return {"playlist": pl, "added_count": len(raw_tracks)}


@app.get("/api/smart-playlists")
async def api_smart_playlists() -> dict[str, Any]:
    return {"smart_playlists": db.get_smart_playlists()}


@app.delete("/api/playlists/{playlist_id}/tracks/{track_id}")
async def api_remove_playlist_track(playlist_id: str, track_id: str) -> dict[str, Any]:
    pl = db.remove_track_from_playlist(playlist_id, track_id)
    if not pl:
        raise HTTPException(status_code=404, detail="Playlist no encontrada.")
    return {"playlist": pl}


@app.put("/api/playlists/{playlist_id}/reorder")
async def api_reorder_playlist(playlist_id: str, payload: PlaylistReorderRequest) -> dict[str, Any]:
    pl = db.reorder_playlist_tracks(playlist_id, payload.track_ids)
    if not pl:
        raise HTTPException(status_code=404, detail="Playlist no encontrada.")
    return {"playlist": pl}


@app.post("/api/playlists/import-url")
async def api_import_youtube_playlist(payload: PlaylistImportUrlRequest) -> dict[str, Any]:
    if not is_safe_playlist_import_url(payload.url):
        raise HTTPException(
            status_code=400,
            detail="Usa una URL pública válida de YouTube, Spotify o Deezer.",
        )
    try:
        extracted = await engine.extract_playlist_from_url(payload.url, limit=300)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"No se pudo importar la playlist: {exc}") from exc
    tracks = extracted.get("tracks") or []
    if not tracks:
        raise HTTPException(status_code=404, detail="No se encontraron canciones en ese enlace.")
    src_label = extracted.get("source") or "Enlace"
    pl_name = (payload.name or "").strip() or extracted.get("title") or "Playlist Importada"
    pl = db.create_playlist(pl_name, f"Importada desde {src_label} ({len(tracks)} canciones)")
    full = db.add_tracks_to_playlist_batch(pl["id"], tracks) or pl
    return {"playlist": full, "imported_count": len(tracks), "source": src_label}


@app.post("/api/playlists/import-csv")
async def api_import_csv_playlist(payload: PlaylistImportCsvRequest) -> dict[str, Any]:
    raw_name = (payload.name or "").strip()
    if not raw_name and payload.filename:
        raw_name = Path(payload.filename).stem.replace("_", " ").strip()[:80]
    fallback_title = raw_name or "Playlist Importada (CSV)"
    try:
        extracted = await engine.extract_playlist_from_csv(
            payload.content, fallback_title=fallback_title, limit=300
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"No se pudo importar el CSV: {exc}") from exc
    tracks = extracted.get("tracks") or []
    if not tracks:
        raise HTTPException(status_code=404, detail="No se encontraron canciones en el archivo.")
    pl_name = raw_name or extracted.get("title") or "Playlist CSV"
    pl = db.create_playlist(pl_name, f"Importada desde CSV/Texto ({len(tracks)} canciones)")
    full = db.add_tracks_to_playlist_batch(pl["id"], tracks) or pl
    return {"playlist": full, "imported_count": len(tracks), "source": "CSV"}


@app.post("/api/tracks/versions")
async def api_track_versions(payload: TrackVersionsRequest) -> dict[str, Any]:
    track = payload.track.model_dump()
    try:
        return await engine.find_track_versions(track, limit=14)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"No se pudieron buscar versiones: {exc}") from exc


@app.post("/api/tracks/source")
async def api_select_track_source(payload: TrackSelectSourceRequest) -> dict[str, Any]:
    yt_id = payload.youtube_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", yt_id):
        raise HTTPException(status_code=400, detail="ID de fuente de audio inválido.")
    track = payload.track.model_dump()
    track["youtube_id"] = yt_id
    saved = db.upsert_track(track)
    db.set_pinned_source(saved["id"], yt_id, payload.resolved_title.strip()[:160])
    engine.invalidate_stream_cache(saved["id"])
    _evict_audio_cache_for_track(saved["id"])
    return {
        "ok": True,
        "track_id": saved["id"],
        "youtube_id": yt_id,
        "resolved_title": payload.resolved_title.strip(),
    }


@app.put("/api/tracks/{track_id}/metadata")
async def api_update_track_metadata(track_id: str, payload: TrackMetadataUpdateRequest) -> dict[str, Any]:
    updated = db.update_track_metadata(track_id, payload.title, payload.artist, payload.album)
    if not updated:
        raise HTTPException(status_code=404, detail="Canción no encontrada.")
    return {"track": updated}


# ------------------------------------------------------------------
# Settings & Mobile Companion QR Code
# ------------------------------------------------------------------


@app.get("/api/settings")
async def api_get_settings() -> dict[str, Any]:
    return {"settings": db.get_settings()}


@app.post("/api/settings")
async def api_save_settings(payload: SettingsUpdate) -> dict[str, Any]:
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    saved = db.save_settings(updates)
    if any(k in updates for k in ("telemetry_enabled", "telemetry_dsn")):
        configure_telemetry(
            enabled=bool(saved.get("telemetry_enabled", False)),
            dsn=str(saved.get("telemetry_dsn") or ""),
            install_id=str(saved.get("telemetry_install_id") or ""),
        )
    return {"settings": saved, "telemetry_status": get_telemetry_status()}


# ------------------------------------------------------------------
# Multi-Profile Management & Portable JSON Backup (PC <-> Android)
# ------------------------------------------------------------------


@app.get("/api/profiles")
async def api_list_profiles() -> dict[str, Any]:
    return db.list_profiles()


@app.post("/api/profiles")
async def api_create_profile(payload: ProfileCreate) -> dict[str, Any]:
    created = db.create_profile(payload.name, payload.avatar_color)
    if payload.switch:
        db.switch_profile(created["id"])
        radio.invalidate_caches()
    return {
        "profile": created,
        "profiles": db.list_profiles(),
        "settings": db.get_settings(),
    }


def _get_device_id() -> str:
    """Return a persistent unique identifier for this DSoundPro installation."""
    ensure_directories()
    id_file = DATA_DIR / "device_id.txt"
    try:
        if id_file.is_file():
            existing = id_file.read_text(encoding="utf-8").strip()
            if len(existing) >= 16:
                return existing
    except Exception:
        pass
    new_id = f"pc_{uuid.uuid4().hex}"
    try:
        id_file.write_text(new_id, encoding="utf-8")
    except Exception:
        pass
    return new_id


def _is_self_sync_url(base_url: str, local_port: int = DEFAULT_PORT) -> bool:
    """Return True if base_url targets this same device/port (loopback or own LAN IP)."""
    try:
        parsed = urlparse(base_url)
        host = (parsed.hostname or "").strip().lower()
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not host:
            return True
        if host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}:
            return True
        own_ips = {get_local_ip().lower()}
        try:
            import socket
            for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
                own_ips.add(ip.lower())
        except Exception:
            pass
        if host in own_ips and port == int(local_port):
            return True
    except Exception:
        return False
    return False


@app.get("/api/profiles/export")
async def api_export_profile():
    snap = db.export_profile_snapshot()
    snap["device_id"] = _get_device_id()
    pname = sanitize_filename(snap.get("profile", {}).get("name") or "perfil", max_length=40)
    raw = json.dumps(snap, ensure_ascii=False, indent=2).encode("utf-8")
    return Response(
        content=raw,
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="dsoundpro_perfil_{pname}.json"'
        },
    )


@app.post("/api/profiles/import")
async def api_import_profile(request: Request) -> dict[str, Any]:
    raw_body = await request.body()
    if len(raw_body) > MAX_PROFILE_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="El archivo de perfil supera el límite de 5 MB.")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
        summary = db.import_profile_snapshot(payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Archivo de perfil inválido: {exc}") from exc
    radio.invalidate_caches()
    return {**summary, "settings": db.get_settings()}


@app.post("/api/sync/pull")
async def api_sync_pull(payload: SyncPullRequest, request: Request) -> dict[str, Any]:
    """Pull & merge a profile snapshot directly over local Wi-Fi from another DSoundPro instance."""
    raw_url = payload.server_url.strip()
    parsed = urlparse(raw_url)
    base_url = f"{parsed.scheme}://{parsed.netloc}".rstrip("/") if parsed.scheme and parsed.netloc else raw_url.rstrip("/")
    token = payload.token.strip() or (parse_qs(parsed.query).get("token") or [""])[0].strip()
    if not is_private_lan_url(base_url):
        raise HTTPException(
            status_code=400,
            detail="Por seguridad, la sincronización directa solo permite direcciones de red local (Wi-Fi).",
        )
    local_port = request.url.port or DEFAULT_PORT
    if _is_self_sync_url(base_url, local_port):
        raise HTTPException(
            status_code=400,
            detail="No puedes sincronizar este dispositivo consigo mismo.",
        )
    headers = {"X-DSound-Token": token} if token else {}
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.get(f"{base_url}/api/profiles/export", headers=headers)
            if resp.status_code == 401:
                raise HTTPException(status_code=401, detail="Token de sincronización inválido o expirado.")
            if resp.status_code >= 400:
                raise HTTPException(status_code=502, detail=f"El servidor respondió {resp.status_code}")
            if len(resp.content) > MAX_PROFILE_IMPORT_BYTES:
                raise HTTPException(status_code=413, detail="Respaldo demasiado grande (>5 MB).")
            data = resp.json()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"No se pudo conectar al otro dispositivo: {exc}") from exc

    remote_device_id = str((data or {}).get("device_id") or "").strip()
    if remote_device_id and remote_device_id == _get_device_id():
        raise HTTPException(
            status_code=400,
            detail="No puedes sincronizar este dispositivo consigo mismo.",
        )

    summary = db.import_profile_snapshot(data)
    radio.invalidate_caches()
    return {**summary, "settings": db.get_settings()}


@app.post("/api/sync/pull-downloads")
async def api_sync_pull_downloads(payload: SyncPullRequest, request: Request) -> dict[str, Any]:
    """Pull missing downloaded MP3/M4A files directly over local Wi-Fi from another DSoundPro instance."""
    raw_url = payload.server_url.strip()
    parsed = urlparse(raw_url)
    base_url = f"{parsed.scheme}://{parsed.netloc}".rstrip("/") if parsed.scheme and parsed.netloc else raw_url.rstrip("/")
    token = payload.token.strip() or (parse_qs(parsed.query).get("token") or [""])[0].strip()
    if not is_private_lan_url(base_url):
        raise HTTPException(status_code=400, detail="Solo se permiten direcciones de red local (Wi-Fi).")
    local_port = request.url.port or DEFAULT_PORT
    if _is_self_sync_url(base_url, local_port):
        raise HTTPException(status_code=400, detail="No puedes sincronizar este dispositivo consigo mismo.")

    headers = {"X-DSound-Token": token} if token else {}
    existing_ids = {t["id"] for t in db.get_downloaded_tracks()}
    synced, skipped, failed = 0, 0, 0
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r_list = await client.get(f"{base_url}/api/downloads", headers=headers)
            if r_list.status_code == 401:
                raise HTTPException(status_code=401, detail="Token de sincronización inválido.")
            if r_list.status_code >= 400:
                raise HTTPException(status_code=502, detail=f"El otro dispositivo respondió {r_list.status_code}")
            list_json = r_list.json() or {}
            remote_device_id = str(list_json.get("device_id") or "").strip()
            if remote_device_id and remote_device_id == _get_device_id():
                raise HTTPException(status_code=400, detail="No puedes sincronizar este dispositivo consigo mismo.")
            remote_tracks = list_json.get("tracks") or []
            for tr in remote_tracks[:40]:
                tid = str(tr.get("id") or "")
                if not tid:
                    continue
                if tid in existing_ids:
                    skipped += 1
                    continue
                ext = str(tr.get("file_format") or "mp3").lower().lstrip(".")
                if f".{ext}" not in AUDIO_EXTS:
                    ext = "mp3"
                fname = sanitize_filename(f"{tr.get('artist', 'Artista')} - {tr.get('title', tid)}") + f".{ext}"
                dest = DOWNLOADS_DIR / fname
                try:
                    total = 0
                    async with client.stream("GET", f"{base_url}/api/downloads/{quote(tid, safe='')}/file", headers=headers) as rf:
                        if rf.status_code != 200:
                            failed += 1
                            continue
                        with dest.open("wb") as out:
                            async for chunk in rf.aiter_bytes(65536):
                                total += len(chunk)
                                if total > MAX_AUDIO_UPLOAD_BYTES:
                                    raise ValueError("Archivo supera 50 MB")
                                out.write(chunk)
                    saved = db.upsert_track({**tr, "local_path": str(dest), "file_format": ext, "file_size": total, "is_downloaded": True})
                    db.mark_downloaded(saved["id"], str(dest), ext, total)
                    existing_ids.add(saved["id"])
                    synced += 1
                except Exception:
                    dest.unlink(missing_ok=True)
                    failed += 1
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"No se pudo conectar al otro dispositivo: {exc}") from exc
    return {"synced_count": synced, "skipped_count": skipped, "failed_count": failed}


def _desktop_music_folders() -> list[dict[str, Any]]:
    """List subfolders under ~/Music containing audio files for Desktop local folder selection."""
    music_dir = Path.home() / "Music"
    counts: dict[str, int] = {}
    if music_dir.is_dir():
        try:
            for f in music_dir.rglob("*"):
                if f.is_file() and f.suffix.lower() in AUDIO_EXTS:
                    p = str(f.parent.resolve())
                    counts[p] = counts.get(p, 0) + 1
        except Exception:
            pass
        if str(music_dir.resolve()) not in counts:
            counts[str(music_dir.resolve())] = 0
    out: list[dict[str, Any]] = []
    home_str = str(Path.home().resolve())
    for p, cnt in sorted(counts.items(), key=lambda x: (-x[1], x[0].lower())):
        lbl = p.replace(home_str, "~").lstrip("\\/")
        out.append({"path": p, "label": lbl or p, "count": cnt, "is_noise": False})
    return out


def _desktop_path_in_folders(file_path: Path, allowed_folders: list[str] | None) -> bool:
    if allowed_folders is None:
        return True
    if not allowed_folders:
        return False
    parent_low = str(file_path.parent.resolve()).replace("\\", "/").rstrip("/").lower()
    for fld in allowed_folders:
        f_low = fld.replace("\\", "/").rstrip("/").lower()
        if f_low and (parent_low == f_low or parent_low.startswith(f_low + "/")):
            return True
    return False


@app.get("/api/local/folders")
async def api_list_local_folders() -> dict[str, Any]:
    folders = await asyncio.to_thread(_desktop_music_folders)
    st = db.get_settings()
    configured = bool(st.get("local_music_folders_configured", False))
    saved = [str(f) for f in (st.get("local_music_folders") or []) if str(f).strip()]
    selected = saved if configured else [f["path"] for f in folders]
    return {"folders": folders, "selected_folders": selected, "configured": configured}


@app.put("/api/local/folders")
async def api_save_local_folders(payload: dict[str, Any]) -> dict[str, Any]:
    raw_folders = payload.get("folders")
    if not isinstance(raw_folders, list):
        raise HTTPException(status_code=400, detail="Lista de carpetas inválida.")
    cleaned = [str(f).strip().rstrip("/\\") for f in raw_folders if str(f).strip()]
    db.save_settings({"local_music_folders": cleaned, "local_music_folders_configured": True})
    scan_res = await api_scan_device_music()
    return {"selected_folders": cleaned, **scan_res}


@app.post("/api/local/scan-device")
async def api_scan_device_music() -> dict[str, Any]:
    """Scan local Downloads, Uploads, and user's ~/Music folder (respecting selected folders)."""
    _scan_downloads_folder_sync()
    st = db.get_settings()
    configured = bool(st.get("local_music_folders_configured", False))
    allowed = (
        [str(f).strip().rstrip("/\\") for f in (st.get("local_music_folders") or []) if str(f).strip()]
        if configured
        else None
    )
    pruned = db.prune_unselected_local_tracks(allowed) if configured else 0
    music_dir = Path.home() / "Music"
    scanned = 0
    if music_dir.is_dir():
        for file_path in music_dir.rglob("*"):
            if scanned >= 400:
                break
            if not file_path.is_file() or file_path.suffix.lower() not in AUDIO_EXTS:
                continue
            if not _desktop_path_in_folders(file_path, allowed):
                continue
            tid = "local:" + hashlib.md5(str(file_path.resolve()).encode("utf-8")).hexdigest()[:16]
            if db.get_track(tid):
                continue
            title = file_path.stem
            artist = "Música Local"
            album = file_path.parent.name or "Música"
            duration = 0
            try:
                audio_meta = MutagenFile(str(file_path), easy=True)
                if audio_meta is not None:
                    if getattr(audio_meta, "info", None) and getattr(audio_meta.info, "length", None):
                        duration = int(audio_meta.info.length)
                    if "title" in audio_meta and audio_meta["title"]:
                        title = str(audio_meta["title"][0])
                    if "artist" in audio_meta and audio_meta["artist"]:
                        artist = str(audio_meta["artist"][0])
                    if "album" in audio_meta and audio_meta["album"]:
                        album = str(audio_meta["album"][0])
            except Exception:
                pass
            db.upsert_track(
                {
                    "id": tid,
                    "title": title,
                    "artist": artist,
                    "album": album,
                    "duration": duration,
                    "source": "local",
                    "local_path": str(file_path.resolve()),
                    "file_format": file_path.suffix.lstrip(".").lower(),
                    "file_size": file_path.stat().st_size,
                    "is_downloaded": True,
                    "is_local_import": True,
                }
            )
            scanned += 1
    return {"scanned_count": scanned, "pruned_count": pruned, "total_local": len(db.get_downloaded_tracks())}


@app.get("/api/diagnostics")
async def api_diagnostics(test: int = Query(0)) -> dict[str, Any]:
    """Return engine health diagnostics (yt-dlp version, FFmpeg, offline caches, optional live probe)."""
    import shutil
    import yt_dlp

    ffmpeg_ok = bool(shutil.which("ffmpeg"))
    if not ffmpeg_ok:
        try:
            import imageio_ffmpeg
            ffmpeg_ok = bool(imageio_ffmpeg.get_ffmpeg_exe())
        except Exception:
            ffmpeg_ok = False
    yt_ver = getattr(getattr(yt_dlp, "version", None), "__version__", "desconocida")
    probe = None
    if test == 1:
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                r = await client.get("https://api.deezer.com/chart/0/tracks?limit=1")
                probe = {"catalog_ok": r.status_code == 200, "status_code": r.status_code}
        except Exception as exc:
            probe = {"catalog_ok": False, "error": str(exc)[:120]}
    cache_st = _audio_cache_stats()
    return {
        "platform": detect_platform_name(),
        "version": __version__,
        "yt_dlp_version": yt_ver,
        "ffmpeg_available": ffmpeg_ok,
        "downloads_count": len(db.get_downloaded_tracks()),
        "lyrics_cached_count": db.get_lyrics_cache_count(),
        "audio_cache_mb_used": cache_st["mb"],
        "audio_cache_count": cache_st["count"],
        "telemetry": get_telemetry_status(),
        "probe": probe,
    }


@app.post("/api/telemetry/event")
async def api_telemetry_event(payload: TelemetryEventRequest) -> dict[str, Any]:
    """Receive sanitized frontend error/log events and forward to GlitchTip/Sentry."""
    event_id = capture_frontend_event(payload.model_dump())
    return {
        "accepted": True,
        "forwarded": bool(event_id),
        "event_id": event_id,
        "category": payload.category,
    }


@app.post("/api/telemetry/report")
async def api_telemetry_report(payload: TelemetryBugReportRequest) -> dict[str, Any]:
    """Receive a user-submitted bug report with diagnostics context and forward to GlitchTip."""
    diag = await api_diagnostics(test=0)
    event_id = capture_bug_report(
        category=payload.category,
        description=payload.description,
        diagnostics=diag,
        breadcrumbs=payload.breadcrumbs,
        client_meta=payload.client_meta,
    )
    return {
        "accepted": True,
        "forwarded": bool(event_id),
        "event_id": event_id,
        "category": payload.category,
        "diagnostics_attached": bool(diag),
    }


@app.post("/api/telemetry/test")
async def api_telemetry_test() -> dict[str, Any]:
    """Send a controlled test telemetry event to verify GlitchTip connectivity."""
    st = db.get_settings()
    configure_telemetry(
        enabled=bool(st.get("telemetry_enabled", False)),
        dsn=str(st.get("telemetry_dsn") or ""),
        install_id=str(st.get("telemetry_install_id") or ""),
    )
    return send_test_event()


@app.get("/api/stats")
async def api_listening_stats() -> dict[str, Any]:
    return db.get_listening_stats()


@app.post("/api/cache/audio/clear")
async def api_clear_audio_cache() -> dict[str, Any]:
    return _clear_audio_cache()


@app.get("/api/system/check-ytdlp")
async def api_check_ytdlp_update() -> dict[str, Any]:
    res = await asyncio.to_thread(check_ytdlp_update)
    res["auto_update_ytdlp"] = bool(db.get_settings().get("auto_update_ytdlp", True))
    return res


@app.post("/api/system/update-ytdlp")
async def api_update_ytdlp() -> dict[str, Any]:
    try:
        res = await asyncio.to_thread(update_ytdlp_now)
        if res.get("updated"):
            engine._stream_cache.clear()
        return res
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/system/rollback-ytdlp")
async def api_rollback_ytdlp() -> dict[str, Any]:
    try:
        res = await asyncio.to_thread(rollback_ytdlp_override)
        engine._stream_cache.clear()
        return res
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/profiles/{profile_id}/switch")
async def api_switch_profile(profile_id: str) -> dict[str, Any]:
    active = db.switch_profile(profile_id)
    if not active:
        raise HTTPException(status_code=404, detail="Perfil no encontrado.")
    radio.invalidate_caches()
    return {
        "active_profile": active,
        "profiles": db.list_profiles(),
        "settings": db.get_settings(),
    }


@app.put("/api/profiles/{profile_id}")
async def api_update_profile(profile_id: str, payload: ProfileUpdate) -> dict[str, Any]:
    updated = db.update_profile(profile_id, payload.name, payload.avatar_color)
    if not updated:
        raise HTTPException(status_code=404, detail="Perfil no encontrado.")
    return {"profile": updated, "profiles": db.list_profiles()}


@app.delete("/api/profiles/{profile_id}")
async def api_delete_profile(profile_id: str) -> dict[str, Any]:
    if profile_id == "default":
        raise HTTPException(status_code=400, detail="No se puede eliminar el perfil Principal.")
    ok = db.delete_profile(profile_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Perfil no encontrado.")
    radio.invalidate_caches()
    return {"deleted": True, "profiles": db.list_profiles(), "settings": db.get_settings()}


@app.get("/api/network/info")
async def api_network_info(request: Request) -> dict[str, Any]:
    port = request.url.port or DEFAULT_PORT
    local_ip = get_local_ip()
    base_mobile = f"http://{local_ip}:{port}"
    return {
        "local_url": f"http://localhost:{port}",
        "mobile_url": f"{base_mobile}/?token={SESSION_TOKEN}",
        "sync_url": base_mobile,
        "sync_token": SESSION_TOKEN,
        "ip": local_ip,
        "port": port,
        "device_id": _get_device_id(),
        "downloads_dir": str(DOWNLOADS_DIR),
    }


@app.get("/api/network/qr")
async def api_network_qr(request: Request):
    port = request.url.port or DEFAULT_PORT
    local_ip = get_local_ip()
    url = f"http://{local_ip}:{port}/?token={SESSION_TOKEN}"
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#6088ff", back_color="#121212")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


# ------------------------------------------------------------------
# PWA & Frontend SPA Hosting
# ------------------------------------------------------------------


@app.get("/favicon.ico")
async def favicon():
    ico = STATIC_DIR / "icons" / "dsoundpro.ico"
    if ico.is_file():
        return FileResponse(str(ico), media_type="image/x-icon")
    return Response(status_code=404)


@app.get("/manifest.json")
async def pwa_manifest():
    return FileResponse(str(STATIC_DIR / "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
async def pwa_sw():
    return FileResponse(
        str(STATIC_DIR / "sw.js"),
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.is_file():
        return JSONResponse({"message": "DSoundPro frontend aún no inicializado."})
    return FileResponse(str(index_file), media_type="text/html")
