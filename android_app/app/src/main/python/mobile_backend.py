"""DSoundPro Embedded Android Python Backend (100% Pure Python for Chaquopy).

Runs a lightweight multithreaded HTTP server on 127.0.0.1:8765 powering the full
Spotify-style DSoundPro UI, full-length streaming with HTTP Range 206, synced lyrics,
SQLite library/playlists, and universal M4A/MP3 downloads exported directly to
Android's public Music/DSoundPro/ folder with embedded cover art & metadata.
"""

from __future__ import annotations

APP_VERSION = "V2026.12.15"

import csv
import hashlib
import importlib
import io
import ipaddress
import json
import math
import mimetypes
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/javascript", ".js")
import os
import random
import re
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unicodedata
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from email.parser import BytesParser
from email.policy import default as email_default_policy
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import parse_qs, quote, unquote, urlparse

import requests
from mutagen import File as MutagenFile
from mutagen.id3 import APIC, COMM, ID3, TALB, TIT2, TPE1, error as ID3Error
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover

TELEMETRY_RELEASE_CHANNEL = os.environ.get("DSOUNDPRO_CHANNEL", "beta").strip().lower()
if TELEMETRY_RELEASE_CHANNEL not in ("beta", "prod"):
    TELEMETRY_RELEASE_CHANNEL = "beta"
TELEMETRY_DEFAULT_ENABLED = TELEMETRY_RELEASE_CHANNEL != "prod"
DEFAULT_TELEMETRY_DSN = os.environ.get(
    "DSOUNDPRO_TELEMETRY_DSN",
    "https://d8701aef537347aba2dad0f995587000@telemetry.gardic-coder.dev/1",
).strip()

_TEL_LOCK = threading.RLock()
_TEL_STATE: dict[str, Any] = {
    "enabled": False,
    "dsn": "",
    "install_id": "",
    "initialized": False,
}
_TEL_PATH_RE = re.compile(r"(/data/user/\d+/|/storage/emulated/\d+/|/home/|/Users/)[^/\s\"']+")
_TEL_TOKEN_RE = re.compile(r"([?&]token=)[^&\s\"']+", re.IGNORECASE)


def _tel_scrub_text(val: str) -> str:
    if not val:
        return val
    out = _TEL_PATH_RE.sub(r"\1<REDACTED>", val)
    return _TEL_TOKEN_RE.sub(r"\1<REDACTED>", out)


def _tel_scrub_obj(obj: Any, depth: int = 0) -> Any:
    if depth > 8:
        return obj
    if isinstance(obj, str):
        return _tel_scrub_text(obj)
    if isinstance(obj, list):
        return [_tel_scrub_obj(i, depth + 1) for i in obj]
    if isinstance(obj, dict):
        return {
            k: ("<REDACTED>" if str(k).lower() in ("x-dsound-token", "authorization", "cookie", "password", "secret") else _tel_scrub_obj(v, depth + 1))
            for k, v in obj.items()
        }
    return obj


def _tel_before_send(event: dict[str, Any], _hint: Any = None) -> dict[str, Any]:
    if isinstance(event, dict):
        u = event.get("user")
        if isinstance(u, dict):
            u.pop("ip_address", None)
            u.pop("email", None)
            u.pop("username", None)
    return _tel_scrub_obj(event)


def get_mobile_telemetry_status() -> dict[str, Any]:
    with _TEL_LOCK:
        return {
            "enabled": bool(_TEL_STATE["enabled"]),
            "configured": bool(_TEL_STATE["enabled"] and _TEL_STATE["initialized"] and _TEL_STATE["dsn"]),
            "channel": TELEMETRY_RELEASE_CHANNEL,
            "default_enabled": TELEMETRY_DEFAULT_ENABLED,
            "platform": "Android",
        }


def configure_mobile_telemetry(enabled: bool, dsn: str = "", install_id: str = "") -> dict[str, Any]:
    with _TEL_LOCK:
        clean_dsn = (dsn or DEFAULT_TELEMETRY_DSN or "").strip()
        inst_id = (install_id or "").strip() or str(uuid.uuid4())
        _TEL_STATE["enabled"] = bool(enabled)
        _TEL_STATE["dsn"] = clean_dsn
        _TEL_STATE["install_id"] = inst_id
        try:
            import sentry_sdk
        except ImportError:
            _TEL_STATE["initialized"] = False
            return get_mobile_telemetry_status()
        if not enabled or not (clean_dsn.startswith("https://") or clean_dsn.startswith("http://")):
            try:
                sentry_sdk.init(dsn=None)
            except Exception:
                pass
            _TEL_STATE["initialized"] = False
            return get_mobile_telemetry_status()
        try:
            yt_ver = getattr(getattr(yt_dlp, "version", None), "__version__", "unknown")
            sentry_sdk.init(
                dsn=clean_dsn,
                release=f"dsoundpro@{APP_VERSION}",
                environment=TELEMETRY_RELEASE_CHANNEL,
                send_default_pii=False,
                traces_sample_rate=0.0,
                before_send=_tel_before_send,
                shutdown_timeout=2,
            )
            sentry_sdk.set_user({"id": inst_id})
            sentry_sdk.set_tag("platform", "Android")
            sentry_sdk.set_tag("app_version", APP_VERSION)
            sentry_sdk.set_tag("yt_dlp_version", str(yt_ver))
            sentry_sdk.set_tag("channel", TELEMETRY_RELEASE_CHANNEL)
            _TEL_STATE["initialized"] = True
        except Exception:
            _TEL_STATE["initialized"] = False
        return get_mobile_telemetry_status()


def _tel_scope(sentry_sdk: Any) -> Any:
    return sentry_sdk.new_scope() if hasattr(sentry_sdk, "new_scope") else sentry_sdk.push_scope()


def capture_mobile_frontend_event(payload: dict[str, Any]) -> str | None:
    with _TEL_LOCK:
        if not (_TEL_STATE["enabled"] and _TEL_STATE["initialized"]):
            return None
    try:
        import sentry_sdk
        cat = _tel_scrub_text(str(payload.get("category") or "js_runtime"))
        lvl = str(payload.get("level") or "error").lower()
        if lvl not in ("fatal", "error", "warning", "info", "debug"):
            lvl = "error"
        etype = _tel_scrub_text(str(payload.get("error_type") or "FrontendError"))
        msg = _tel_scrub_text(str(payload.get("message") or "Frontend error"))
        stack = _tel_scrub_text(str(payload.get("stack") or ""))
        ctx = _tel_scrub_obj(payload.get("context") or {})
        bcs = _tel_scrub_obj(payload.get("breadcrumbs") or [])
        with _tel_scope(sentry_sdk) as scope:
            scope.set_tag("source", "frontend")
            scope.set_tag("category", cat)
            scope.fingerprint = [cat, etype, msg[:120]]
            if isinstance(ctx, dict):
                scope.set_context("frontend", ctx)
            if stack:
                scope.set_extra("js_stack", stack)
            if isinstance(bcs, list):
                for bc in bcs[-20:]:
                    if isinstance(bc, dict):
                        sentry_sdk.add_breadcrumb(category=str(bc.get("category") or "ui"), message=str(bc.get("message") or ""), level=str(bc.get("level") or "info"))
            return sentry_sdk.capture_message(f"[{etype}] {msg}", level=lvl)
    except Exception:
        return None


def capture_mobile_bug_report(category: str, description: str, diagnostics: dict[str, Any], breadcrumbs: list[Any], client_meta: dict[str, Any]) -> str | None:
    with _TEL_LOCK:
        if not (_TEL_STATE["enabled"] and _TEL_STATE["initialized"]):
            return None
    try:
        import sentry_sdk
        cat = _tel_scrub_text(str(category or "other"))[:48]
        desc = _tel_scrub_text(str(description or ""))[:3000]
        with _tel_scope(sentry_sdk) as scope:
            scope.set_tag("source", "user_bug_report")
            scope.set_tag("report_category", cat)
            scope.fingerprint = ["user_bug_report", cat, desc[:80]]
            scope.set_context("diagnostics", _tel_scrub_obj(diagnostics))
            if isinstance(client_meta, dict):
                scope.set_context("client", _tel_scrub_obj(client_meta))
            if isinstance(breadcrumbs, list):
                for bc in breadcrumbs[-20:]:
                    if isinstance(bc, dict):
                        sentry_sdk.add_breadcrumb(category=str(bc.get("category") or "ui"), message=str(bc.get("message") or ""), level=str(bc.get("level") or "info"))
            eid = sentry_sdk.capture_message(f"[Bug Report - {cat}] {desc}", level="warning")
        sentry_sdk.flush(timeout=4.0)
        return eid
    except Exception:
        return None


def send_mobile_test_event() -> dict[str, Any]:
    with _TEL_LOCK:
        if not _TEL_STATE["enabled"]:
            return {"ok": False, "detail": "La telemetría está desactivada en Configuración."}
        if not (_TEL_STATE["dsn"].startswith("https://") or _TEL_STATE["dsn"].startswith("http://")):
            return {"ok": False, "detail": "No hay un DSN válido configurado."}
        if not _TEL_STATE["initialized"]:
            return {"ok": False, "detail": "El SDK sentry-sdk no está inicializado."}
    try:
        import sentry_sdk
        with _tel_scope(sentry_sdk) as scope:
            scope.set_tag("source", "connectivity_test")
            scope.fingerprint = ["dsoundpro_connectivity_test", "Android"]
            eid = sentry_sdk.capture_message(f"DSoundPro Telemetry Test (Android / {APP_VERSION})", level="info")
        sentry_sdk.flush(timeout=5.0)
        return {"ok": bool(eid), "event_id": eid, "platform": "Android", "channel": TELEMETRY_RELEASE_CHANNEL}
    except Exception as exc:
        return {"ok": False, "detail": _tel_scrub_text(str(exc))[:200]}


_YT_DLP_MOD: Any = None
_YT_DLP_LOCK = threading.Lock()
_YT_DLP_UPDATE_LOCK = threading.Lock()
_PYPI_YTDLP_JSON_URL = "https://pypi.org/pypi/yt-dlp/json"
_ALLOWED_WHEEL_HOSTS = {"files.pythonhosted.org", "pypi.org"}
_MAX_WHEEL_BYTES = 25 * 1024 * 1024
_YTDLP_AUTO_CHECK_INTERVAL = 24 * 3600


def _ytdlp_ver_tuple(ver: str) -> tuple[int, ...]:
    out: list[int] = []
    for tok in str(ver or "").strip().split("."):
        d = "".join(c for c in tok if c.isdigit())
        if d:
            out.append(int(d))
    return tuple(out)


def _is_newer_ytdlp(latest: str, current: str) -> bool:
    lt, ct = _ytdlp_ver_tuple(latest), _ytdlp_ver_tuple(current)
    if lt and ct:
        return lt > ct
    return bool(latest and current and latest != current and latest > current)


def _is_ytdlp_override_present(override_dir: Path) -> bool:
    return (override_dir / "yt_dlp" / "__init__.py").is_file()


def _set_ytdlp_sys_path(override_dir: Path, enable: bool = True) -> None:
    resolved = override_dir.resolve()
    sys.path[:] = [p for p in sys.path if Path(p).resolve() != resolved]
    if enable and _is_ytdlp_override_present(override_dir):
        sys.path.insert(0, str(resolved))


def _activate_ytdlp_override(override_dir: Path) -> bool:
    if not _is_ytdlp_override_present(override_dir):
        return False
    _set_ytdlp_sys_path(override_dir, enable=True)
    return True


def _reload_ytdlp_module(override_dir: Path, use_override: bool = True) -> Any:
    global _YT_DLP_MOD
    with _YT_DLP_LOCK:
        _set_ytdlp_sys_path(override_dir, enable=use_override)
        for mod_name in list(sys.modules.keys()):
            if mod_name == "yt_dlp" or mod_name.startswith("yt_dlp."):
                sys.modules.pop(mod_name, None)
        importlib.invalidate_caches()
        mod = importlib.import_module("yt_dlp")
        _ = mod.YoutubeDL
        ver = str(getattr(getattr(mod, "version", None), "__version__", "") or "")
        if not ver:
            raise RuntimeError("Módulo yt_dlp inválido")
        _YT_DLP_MOD = mod
        return mod


def _get_yt_dlp() -> Any:
    """Lazy-import yt_dlp so Android cold boot & offline UI become ready faster."""
    global _YT_DLP_MOD
    if _YT_DLP_MOD is None:
        with _YT_DLP_LOCK:
            if _YT_DLP_MOD is None:
                try:
                    import yt_dlp as _mod
                    _ = _mod.YoutubeDL
                    _YT_DLP_MOD = _mod
                except Exception:
                    # Auto-rollback if override dir is corrupt
                    if APP is not None and _is_ytdlp_override_present(APP.ytdlp_override_dir):
                        shutil.rmtree(APP.ytdlp_override_dir, ignore_errors=True)
                        _set_ytdlp_sys_path(APP.ytdlp_override_dir, enable=False)
                        for mn in list(sys.modules.keys()):
                            if mn == "yt_dlp" or mn.startswith("yt_dlp."):
                                sys.modules.pop(mn, None)
                        importlib.invalidate_caches()
                    import yt_dlp as _mod
                    _YT_DLP_MOD = _mod
    return _YT_DLP_MOD


def _fetch_pypi_ytdlp_wheel(session: requests.Session, timeout: float = 8.0) -> dict[str, Any]:
    r = session.get(_PYPI_YTDLP_JSON_URL, headers={"Accept": "application/json"}, timeout=timeout)
    r.raise_for_status()
    data = r.json()
    latest = str((data.get("info") or {}).get("version") or "")
    wheel_url, wheel_sha = "", ""
    for item in data.get("urls") or []:
        if item.get("packagetype") == "bdist_wheel" and str(item.get("filename") or "").endswith("-py3-none-any.whl"):
            wheel_url = str(item.get("url") or "")
            wheel_sha = str((item.get("digests") or {}).get("sha256") or "")
            break
    if wheel_url:
        p = urlparse(wheel_url)
        if p.scheme != "https" or (p.hostname or "").lower() not in _ALLOWED_WHEEL_HOSTS:
            raise ValueError("URL de wheel no permitida")
    return {"latest": latest, "wheel_url": wheel_url, "sha256": wheel_sha}


def _safe_extract_ytdlp_wheel(wheel_bytes: bytes, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    has_init = False
    with zipfile.ZipFile(io.BytesIO(wheel_bytes), "r") as zf:
        for member in zf.infolist():
            name = member.filename.replace("\\", "/")
            if not name or name.endswith("/"):
                continue
            if not (name.startswith("yt_dlp/") or ".dist-info/" in name):
                continue
            target = (dest_dir / name).resolve()
            if not _is_path_within(target, (dest_resolved,)):
                raise ValueError(f"Ruta inválida en wheel: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)
            if name == "yt_dlp/__init__.py":
                has_init = True
    if not has_init:
        raise RuntimeError("El wheel no contiene yt_dlp/__init__.py")

USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Mobile Safari/537.36"
)

GENRE_CARDS = [
    {"id": "latin", "name": "Reggaetón & Urbano", "query": "reggaeton hits 2025", "color": "#e11d48", "accent": "#fb7185"},
    {"id": "pop", "name": "Pop Global", "query": "top pop hits", "color": "#8b5cf6", "accent": "#c084fc"},
    {"id": "rock", "name": "Rock & Alternativo", "query": "best rock classics", "color": "#dc2626", "accent": "#f87171"},
    {"id": "electronic", "name": "Electrónica & House", "query": "deep house electronic mix", "color": "#0891b2", "accent": "#22d3ee"},
    {"id": "hiphop", "name": "Hip-Hop & Trap", "query": "hip hop rap hits", "color": "#d97706", "accent": "#fbbf24"},
    {"id": "lofi", "name": "Lo-Fi & Estudio", "query": "lofi chill beats", "color": "#4f46e5", "accent": "#818cf8"},
    {"id": "salsa", "name": "Salsa & Bachata", "query": "salsa romantica bachata", "color": "#ea580c", "accent": "#fb923c"},
    {"id": "indie", "name": "Indie & Chill", "query": "indie chill vibes", "color": "#059669", "accent": "#34d399"},
    {"id": "workout", "name": "Entrenamiento", "query": "workout gym motivation music", "color": "#be123c", "accent": "#f43f5e"},
    {"id": "classics", "name": "Clásicos 80s & 90s", "query": "80s 90s greatest hits", "color": "#0284c7", "accent": "#38bdf8"},
    {"id": "acoustic", "name": "Acústico", "query": "acoustic guitar covers", "color": "#65a30d", "accent": "#a3e635"},
    {"id": "soundtracks", "name": "Cine & Gaming", "query": "epic movie soundtrack ost", "color": "#7c3aed", "accent": "#a78bfa"},
]

CURATED_MIXES = [
    {"id": "mix-top-global", "title": "Top Éxitos Mundiales", "subtitle": "Las canciones más escuchadas hoy", "query": "top hits 2025", "gradient": "linear-gradient(135deg, #1ed760 0%, #0f5132 100%)"},
    {"id": "mix-latino", "title": "Vibras Latinas", "subtitle": "Reggaetón, pop latino y ritmos del momento", "query": "bad bunny karol g feid rauw alejandro", "gradient": "linear-gradient(135deg, #f43f5e 0%, #881337 100%)"},
    {"id": "mix-focus", "title": "Deep Focus & Chill", "subtitle": "Beats suaves y lo-fi para concentrarte", "query": "lofi synthwave chill instrumental", "gradient": "linear-gradient(135deg, #6366f1 0%, #1e1b4b 100%)"},
    {"id": "mix-rock", "title": "Leyendas del Rock", "subtitle": "Guitarras inolvidables de todas las décadas", "query": "queen arctic monkeys coldplay linkin park", "gradient": "linear-gradient(135deg, #f97316 0%, #7c2d12 100%)"},
]

AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac", ".webm"}
_LRC_RE = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)")
_PAREN_RE = re.compile(r"[\(\[\{].*?[\)\]\}]")
_FEAT_RE = re.compile(r"\b(?:feat\.?|ft\.?|featuring|with|con)\b.*$", re.IGNORECASE)
_NOISE_RE = re.compile(
    r"\b(?:official\s+(?:music\s+)?video|official\s+audio|lyric\s+video|lyrics|letra|"
    r"visualizer|audio|video\s+oficial|remastered(?:\s+\d{4})?|hd|4k|hq)\b",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_ARTIST_SPLIT_RE = re.compile(r"\s*(?:,|&|;|/|\bfeat\.?\b|\bft\.?\b|\bfeaturing\b|\bwith\b|\bx\b)\s*", re.IGNORECASE)


def _strip_accents(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def _norm_artist_key(artist: str) -> str:
    raw = _strip_accents(artist or "").lower().replace(" - topic", "").strip()
    primary = _ARTIST_SPLIT_RE.split(raw)[0] if raw else ""
    primary = re.sub(r"^(?:official\s+)|(?:\s*(?:official|vevo))$", "", primary).strip()
    return _NON_ALNUM_RE.sub("", primary)


def _norm_title_key(title: str) -> str:
    raw = _strip_accents(title or "").lower()
    raw = _PAREN_RE.sub(" ", raw)
    raw = _FEAT_RE.sub(" ", raw)
    raw = _NOISE_RE.sub(" ", raw)
    return _NON_ALNUM_RE.sub("", raw)


def _canonical_track_key(artist: str, title: str) -> str:
    return f"{_norm_artist_key(artist)}::{_norm_title_key(title)}"


_YT_STOPWORDS = {
    "the", "a", "an", "in", "on", "of", "to", "for", "and", "or", "at", "by", "from", "with",
    "el", "la", "los", "las", "de", "del", "en", "y", "con", "por", "para", "un", "una",
}
_YT_UNWANTED_VARIANTS = (
    "cover", "piano", "guitar", "karaoke", "instrumental", "8d", "slowed", "sped up",
    "nightcore", "remix", "live", "concert", "reaction", "tutorial", "sheets", "sheet music",
    "voiceover", "amv", "best part", "1 hour", "10 hours", "loop", "extended", "pitched",
    "acoustic", "acustico", "unplugged", "demo", "stripped", "orchestral", "symphonic",
    "synthesis", "ballad", "lofi", "lo fi", "reimagined", "alternate", "alternative",
    "sessions", "bliss mix", "choir", "strings", "mashup",
)
_YT_STRONG_ALT_VARIANTS = (
    "demo", "synthesis", "acoustic", "acustico", "unplugged", "orchestral", "symphonic",
    "stripped", "piano", "ballad", "lofi", "lo fi", "reimagined", "bliss mix",
    "karaoke", "instrumental", "cover", "live", "concert", "slowed", "sped up", "nightcore",
)


def _has_variant_term(norm_text: str, term: str) -> bool:
    if not norm_text or not term:
        return False
    return f" {term} " in f" {norm_text} "
_YT_VERSION_KEYWORDS = {
    "remix", "mix", "acoustic", "acustico", "live", "vivo", "unplugged", "demo",
    "instrumental", "karaoke", "slowed", "sped", "nightcore", "reverb", "vip",
    "edit", "dub", "extended", "orchestral", "piano", "stripped", "club", "mashup",
    "reprise", "alternate", "alternative", "version", "session", "sessions",
    "pt", "part", "parte", "deluxe", "spanish", "english", "japanese", "korean",
}
_YT_COLLAB_MARKER_RE = re.compile(
    r"^\s*(?:with|feat\.?|ft\.?|featuring|con|x|&)\s+(.+)$",
    re.IGNORECASE,
)
_YT_SOUNDTRACK_RE = re.compile(
    r"^\s*(?:from\b|original\s+(?:motion\s+picture|soundtrack|score)|ost\b|del\s+soundtrack)",
    re.IGNORECASE,
)
_YT_MUSIC_VIDEO_RE = re.compile(
    r"\b(?:official\s+(?:music\s+)?video|music\s+video|video\s+oficial|official\s+m/?v|"
    r"videoclip|video\s+clip|m/v|mv|official\s+clip|short\s+film)\b",
    re.IGNORECASE,
)
_YT_PURE_AUDIO_RE = re.compile(
    r"\b(?:official\s+audio|audio\s+oficial|official\s+lyric\s+video|lyric\s+video|"
    r"official\s+visualizer|visualizer|provided\s+to\s+youtube|pseudo\s+video)\b",
    re.IGNORECASE,
)
_YT_CLEAN_RE = re.compile(
    r"\b(?:clean(?:\s+version|\s+edit|\s+audio)?|censored|censurada|radio\s+edit|"
    r"edited(?:\s+version)?|family\s+friendly|kidz\s+bop|no\s+curse)\b",
    re.IGNORECASE,
)
_YT_EXPLICIT_RE = re.compile(
    r"\b(?:explicit|uncensored|sin\s+censura|dirty(?:\s+version)?|unedited|parental\s+advisory)\b",
    re.IGNORECASE,
)
_YT_QUALIFIER_IGNORE = _YT_STOPWORDS | {
    "official", "audio", "video", "music", "lyric", "lyrics", "letra", "visualizer",
    "hd", "4k", "hq", "explicit", "clean", "remaster", "remastered", "single", "album",
    "prod", "by", "feat", "ft", "featuring", "with", "con", "and", "y", "x", "from",
    "series", "original", "motion", "picture", "soundtrack", "ost", "movie", "film",
    "edition", "bonus", "track", "radio",
}


def _norm_match_text(text: str) -> str:
    return _NON_ALNUM_RE.sub(" ", _strip_accents(text).lower()).strip()


def _match_tokens(text: str) -> set[str]:
    return {t for t in _norm_match_text(text).split() if len(t) >= 2}


def _extract_version_qualifiers(title: str, artist: str = "") -> tuple[list[str], list[str]]:
    collab_tokens: list[str] = []
    version_tokens: list[str] = []

    def _add_tokens(raw_text: str, dest: list[str], keep_version_words: bool = False) -> None:
        for tok in _norm_match_text(raw_text).split():
            if len(tok) < 2:
                continue
            if keep_version_words and tok in _YT_VERSION_KEYWORDS:
                if tok not in dest:
                    dest.append(tok)
                continue
            if tok in _YT_QUALIFIER_IGNORE:
                continue
            if tok not in dest:
                dest.append(tok)

    for m in re.finditer(r"[\(\[]([^\)\]]+)[\)\]]", title or ""):
        inner = m.group(1).strip()
        if not inner:
            continue
        cm = _YT_COLLAB_MARKER_RE.match(inner)
        if cm:
            _add_tokens(cm.group(1), collab_tokens, keep_version_words=False)
            continue
        inner_tokens = _norm_match_text(inner).split()
        has_version_kw = any(tok in _YT_VERSION_KEYWORDS for tok in inner_tokens)
        if _YT_SOUNDTRACK_RE.match(inner) and not has_version_kw:
            continue
        if has_version_kw:
            _add_tokens(inner, version_tokens, keep_version_words=True)

    no_paren = _PAREN_RE.sub(" ", title or "").strip()
    inline_feat = re.search(r"\b(?:feat\.?|ft\.?|featuring)\s+(.+)$", no_paren, flags=re.IGNORECASE)
    if inline_feat:
        _add_tokens(inline_feat.group(1), collab_tokens, keep_version_words=False)
    if " - " in no_paren:
        suffix = no_paren.split(" - ", 1)[1].strip()
        if any(tok in _YT_VERSION_KEYWORDS for tok in _norm_match_text(suffix).split()):
            _add_tokens(suffix, version_tokens, keep_version_words=True)

    artist_parts = [
        p.strip()
        for p in re.split(r"\s*(?:,|&|;|/|\bfeat\.?\b|\bft\.?\b|\bwith\b)\s*", artist or "", flags=re.IGNORECASE)
        if p.strip()
    ]
    for sec_artist in artist_parts[1:]:
        _add_tokens(sec_artist, collab_tokens, keep_version_words=False)

    return collab_tokens, version_tokens


def _strip_title_noise(title: str) -> str:
    s = _PAREN_RE.sub(" ", title or "")
    s = _NOISE_RE.sub(" ", s)
    return _norm_match_text(s)


def _score_yt_candidate(
    entry: dict[str, Any],
    target_title: str,
    target_artist: str,
    expected_duration: int = 0,
    censorship_filter: bool = False,
) -> float:
    raw_cand_title = str(entry.get("title") or "")
    raw_channel = str(entry.get("channel") or entry.get("uploader") or "")
    cand_dur = int(entry.get("duration") or 0)

    t_title_clean = _strip_title_noise(target_title)
    t_artist_clean = _norm_match_text(
        re.split(r"\s*(?:,|&|;|/|\bfeat\.?\b|\bft\.?\b)\s*", target_artist or "", flags=re.IGNORECASE)[0]
    )
    c_full_norm = _norm_match_text(raw_cand_title)
    c_title_clean = _strip_title_noise(raw_cand_title)
    c_after_dash = _strip_title_noise(raw_cand_title.split(" - ", 1)[1]) if " - " in raw_cand_title else c_title_clean
    c_chan_norm = _norm_match_text(raw_channel)
    is_topic = raw_channel.strip().lower().endswith("- topic")
    c_chan_artist = _norm_match_text(raw_channel.replace(" - Topic", "").replace(" - topic", ""))

    score = 0.0
    t_tokens = [w for w in t_title_clean.split() if w]
    c_tokens = set(c_full_norm.split())
    if t_title_clean:
        if c_title_clean == t_title_clean or c_after_dash == t_title_clean:
            score += 6.0
        elif t_title_clean in c_full_norm:
            score += 4.0
        elif t_tokens:
            score += 3.0 * (sum(1 for w in t_tokens if w in c_tokens) / len(t_tokens))

        distinctive = [w for w in t_tokens if w not in _YT_STOPWORDS and len(w) >= 2] or t_tokens
        missing = [w for w in distinctive if w not in c_tokens]
        if missing:
            score -= 6.0 * (len(missing) / max(1, len(distinctive)))

    if t_artist_clean:
        artist_in_chan = t_artist_clean in c_chan_artist or c_chan_artist == t_artist_clean
        artist_in_title = t_artist_clean in c_full_norm
        if is_topic and artist_in_chan:
            score += 5.5
        elif artist_in_chan:
            score += 2.6
        elif is_topic and not artist_in_chan:
            score -= 3.5
        elif artist_in_title:
            score += 1.6
        else:
            score -= 1.2

    if expected_duration > 0 and cand_dur > 0:
        diff = abs(cand_dur - expected_duration)
        ratio = cand_dur / expected_duration
        if diff <= 4:
            score += 4.0
        elif diff <= 10:
            score += 2.8
        elif diff <= 20:
            score += 1.2
        elif diff > 45 or ratio > 1.45 or ratio < 0.65:
            score -= 4.5
        else:
            score -= 1.5
    elif cand_dur > 0 and (cand_dur < 30 or cand_dur > 900):
        score -= 3.0

    collab_tokens, version_tokens = _extract_version_qualifiers(target_title, target_artist)
    required_qualifiers = list(dict.fromkeys(collab_tokens + version_tokens))
    cand_ctx_tokens = set(f"{c_full_norm} {c_chan_norm}".split())
    if required_qualifiers:
        matched_q = [w for w in required_qualifiers if w in cand_ctx_tokens]
        missing_q = [w for w in required_qualifiers if w not in cand_ctx_tokens]
        if matched_q:
            score += 5.5 * (len(matched_q) / len(required_qualifiers))
        if missing_q:
            score -= 7.5 * (len(missing_q) / len(required_qualifiers))

    req_ctx = f"{_norm_match_text(target_title)} {_norm_match_text(target_artist)}"
    cand_ctx = f"{c_full_norm} {c_chan_norm}"
    collab_matched = bool(collab_tokens and any(w in cand_ctx_tokens for w in collab_tokens))
    for kw in _YT_UNWANTED_VARIANTS:
        if kw == "remix" and collab_matched:
            continue
        if _has_variant_term(cand_ctx, kw) and not _has_variant_term(req_ctx, kw):
            score -= 5.8 if kw in _YT_STRONG_ALT_VARIANTS else 3.8

    is_music_video = bool(_YT_MUSIC_VIDEO_RE.search(raw_cand_title))
    wants_video = bool(_YT_MUSIC_VIDEO_RE.search(target_title or ""))
    is_pure_audio = is_topic or (bool(_YT_PURE_AUDIO_RE.search(raw_cand_title)) and not is_music_video)

    if is_music_video and not wants_video:
        score -= 4.2
        if expected_duration > 0 and cand_dur > 0 and abs(cand_dur - expected_duration) > 10:
            score -= 2.0
    elif is_topic:
        score += 2.2
    elif is_pure_audio:
        score += 2.4

    cand_is_clean = bool(_YT_CLEAN_RE.search(raw_cand_title))
    cand_is_explicit = bool(_YT_EXPLICIT_RE.search(raw_cand_title))
    target_wants_clean = bool(_YT_CLEAN_RE.search(target_title or ""))
    if censorship_filter:
        if cand_is_clean:
            score += 5.5
        if cand_is_explicit:
            score -= 5.5
    else:
        if cand_is_clean and not target_wants_clean:
            score -= 6.5
        if cand_is_explicit:
            score += 2.2

    return round(score, 3)


def _is_yt_mismatched(
    resolved_title: str,
    resolved_duration: int,
    track: dict[str, Any],
    censorship_filter: bool = False,
) -> bool:
    if (track.get("source") or "") == "youtube" or str(track.get("id") or "").startswith("yt_"):
        return False
    expected_dur = int(track.get("duration") or 0)
    if expected_dur > 0 and resolved_duration > 0:
        diff = abs(resolved_duration - expected_dur)
        ratio = resolved_duration / expected_dur
        if diff > 25 and (ratio > 1.3 or ratio < 0.75):
            return True
    t_clean = _strip_title_noise(track.get("title") or "")
    t_tokens = [w for w in t_clean.split() if w]
    distinctive = [w for w in t_tokens if w not in _YT_STOPWORDS and len(w) >= 2] or t_tokens
    if distinctive and resolved_title:
        c_tokens = set(_norm_match_text(resolved_title).split())
        missing = [w for w in distinctive if w not in c_tokens]
        if len(missing) / len(distinctive) >= 0.5:
            return True
    collab_tokens, version_tokens = _extract_version_qualifiers(
        track.get("title") or "",
        track.get("artist") or "",
    )
    required_qualifiers = list(dict.fromkeys(collab_tokens + version_tokens))
    if required_qualifiers and resolved_title:
        c_tokens = set(_norm_match_text(resolved_title).split())
        if not any(w in c_tokens for w in required_qualifiers):
            return True
    if resolved_title:
        target_title = track.get("title") or ""
        if _YT_MUSIC_VIDEO_RE.search(resolved_title) and not _YT_MUSIC_VIDEO_RE.search(target_title):
            return True
        if not censorship_filter and _YT_CLEAN_RE.search(resolved_title) and not _YT_CLEAN_RE.search(target_title):
            return True
        if censorship_filter and _YT_EXPLICIT_RE.search(resolved_title):
            return True
        req_norm = f"{_norm_match_text(target_title)} {_norm_match_text(track.get('artist') or '')}"
        res_norm = _norm_match_text(resolved_title)
        for kw in _YT_STRONG_ALT_VARIANTS:
            if _has_variant_term(res_norm, kw) and not _has_variant_term(req_norm, kw):
                return True
    return False


def _classify_yt_version(title: str, channel: str = "") -> str:
    raw = title or ""
    norm = _norm_match_text(raw)
    chan_lower = (channel or "").lower()
    if _has_variant_term(norm, "synthesis") or _has_variant_term(norm, "orchestral") or _has_variant_term(norm, "symphonic"):
        return "Orquestal / Synthesis"
    if _has_variant_term(norm, "acoustic") or _has_variant_term(norm, "acustico") or _has_variant_term(norm, "unplugged") or _has_variant_term(norm, "stripped"):
        return "Acústica"
    if _has_variant_term(norm, "demo"):
        return "Demo"
    if _has_variant_term(norm, "live") or _has_variant_term(norm, "concert"):
        return "En vivo"
    if _has_variant_term(norm, "remix") or _has_variant_term(norm, "bliss mix"):
        return "Remix / Mix"
    if _has_variant_term(norm, "piano") or _has_variant_term(norm, "cover"):
        return "Piano / Cover"
    if _has_variant_term(norm, "slowed") or _has_variant_term(norm, "sped up") or _has_variant_term(norm, "nightcore"):
        return "Slowed / Sped Up"
    if _has_variant_term(norm, "instrumental") or _has_variant_term(norm, "karaoke"):
        return "Instrumental"
    if _YT_CLEAN_RE.search(raw):
        return "Versión Clean"
    if _YT_MUSIC_VIDEO_RE.search(raw):
        return "Video Oficial"
    if chan_lower.endswith("- topic") or "official audio" in raw.lower() or "audio oficial" in raw.lower():
        return "Audio Oficial"
    if "remaster" in norm:
        return "Estudio (Remastered)"
    return "Audio / Estudio"


def _find_best_yt_id(track: dict[str, Any], censorship_filter: bool = False) -> str:
    artist = (track.get("artist") or "").strip()
    title = (track.get("title") or "").strip()
    expected_dur = int(track.get("duration") or 0)
    clean_title = _PAREN_RE.sub("", title).strip() or title
    collab_tokens, version_tokens = _extract_version_qualifiers(title, artist)
    qualifier_str = " ".join(dict.fromkeys(collab_tokens + version_tokens))
    flat_opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}
    candidates: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def _run_flat(query: str, count: int) -> None:
        try:
            with _get_yt_dlp().YoutubeDL(flat_opts) as ydl:
                info = ydl.extract_info(f"ytsearch{count}:{query}", download=False)
                for e in (info or {}).get("entries") or []:
                    if e and e.get("id") and str(e["id"]) not in seen_ids:
                        seen_ids.add(str(e["id"]))
                        candidates.append(e)
        except Exception:
            pass

    if censorship_filter:
        _run_flat(f"{artist} - {title} clean version official audio".strip(), 6)
    elif qualifier_str:
        _run_flat(f'{artist} "{clean_title}" {qualifier_str} "Provided to YouTube"'.strip(), 6)
    else:
        _run_flat(f'{artist} "{clean_title}" "Provided to YouTube"'.strip(), 6)
    best_id, best_score = "", -1e9
    for e in candidates:
        sc = _score_yt_candidate(e, title, artist, expected_dur, censorship_filter=censorship_filter)
        if sc > best_score:
            best_score, best_id = sc, str(e["id"])
    early_threshold = 13.0 if (qualifier_str or censorship_filter) else 11.5
    if best_id and best_score >= early_threshold:
        return best_id

    if censorship_filter:
        _run_flat(f"{artist} - {clean_title} radio edit clean audio".strip(), 8)
    elif qualifier_str:
        _run_flat(f'{artist} - {title} "official audio"'.strip(), 8)
    else:
        _run_flat(f'{artist} - {clean_title} "official audio"'.strip(), 8)
    for e in candidates:
        sc = _score_yt_candidate(e, title, artist, expected_dur, censorship_filter=censorship_filter)
        if sc > best_score:
            best_score, best_id = sc, str(e["id"])
    return best_id

_SERVER_STARTED = False
_DB_LOCK = threading.RLock()
MAX_AUDIO_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_PROFILE_IMPORT_BYTES = 5 * 1024 * 1024
_ALLOWED_ORIGIN = "http://127.0.0.1:8765"
_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}


def _sanitize_hex_color(color: str, default: str = "#1e4fa3") -> str:
    raw = (color or "").strip()
    return raw if re.match(r"^#[0-9a-fA-F]{6}$", raw) else default


def _sanitize_gradient(gradient: str, default: str = "linear-gradient(135deg, #1e4fa3 0%, #0b2254 100%)") -> str:
    raw = (gradient or "").strip()
    if not raw or len(raw) > 180 or re.search(r"(?:;|url\s*\(|expression\s*\(|<|>|\"|'|@import|javascript:)", raw, re.I):
        return default
    return raw if re.match(r"^linear-gradient\(\s*[0-9a-zA-Z\s,%#().\-]+\)$", raw) else default


def _is_path_within(path: Path, allowed_dirs: tuple[Path, ...]) -> bool:
    try:
        resolved = path.resolve()
        return any(resolved.is_relative_to(b.resolve()) for b in allowed_dirs)
    except Exception:
        return False


def _is_safe_external_url(url: str, allow_http: bool = False) -> bool:
    raw = (url or "").strip()
    if not raw or len(raw) > 2048:
        return False
    try:
        p = urlparse(raw)
    except Exception:
        return False
    if p.scheme.lower() not in ({"https", "http"} if allow_http else {"https"}):
        return False
    host = (p.hostname or "").strip().lower()
    if not host or host in {"localhost", "ip6-localhost"} or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified)
    except ValueError:
        return True


def _is_safe_youtube_url(url: str) -> bool:
    try:
        p = urlparse((url or "").strip())
        return p.scheme.lower() in {"https", "http"} and (p.hostname or "").lower() in _YOUTUBE_HOSTS
    except Exception:
        return False


def _is_private_lan_url(url: str) -> bool:
    try:
        p = urlparse((url or "").strip())
        if p.scheme.lower() not in {"http", "https"}:
            return False
        host = (p.hostname or "").strip().lower()
        if host in {"localhost", "127.0.0.1", "::1"}:
            return True
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
            return False
        return ip.is_private or ip.is_loopback
    except Exception:
        return False


def sanitize_filename(name: str, max_len: int = 110) -> str:
    bad = '<>:"/\\|?*\r\n\t'
    cleaned = "".join("_" if ch in bad else ch for ch in (name or "track"))
    cleaned = " ".join(cleaned.split()).strip(" .")
    return (cleaned or "track")[:max_len].rstrip(" .")


def get_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(1.0)
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


class MobileDB:
    def __init__(self, db_path: Path) -> None:
        self.default_db_path = Path(db_path)
        self.base_dir = self.default_db_path.parent
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.profiles_dir = self.base_dir / "profiles"
        self.profiles_file = self.base_dir / "profiles.json"
        self.db_path = self.default_db_path
        self.active_profile_id = "default"
        self._load_or_init_profiles()
        self._init_schema()

    def _read_profiles(self) -> dict[str, Any]:
        default_entry = {
            "id": "default",
            "name": "Principal",
            "avatar_color": "#1e4fa3",
            "db_file": self.default_db_path.name,
            "created_at": time.time(),
        }
        if self.profiles_file.is_file():
            try:
                data = json.loads(self.profiles_file.read_text(encoding="utf-8"))
                profs = data.get("profiles") or []
                if isinstance(profs, list) and profs:
                    if not any(p.get("id") == "default" for p in profs):
                        profs.insert(0, default_entry)
                    aid = str(data.get("active_id") or "default")
                    if not any(p.get("id") == aid for p in profs):
                        aid = "default"
                    return {"active_id": aid, "profiles": profs}
            except Exception:
                pass
        return {"active_id": "default", "profiles": [default_entry]}

    def _write_profiles(self, reg: dict[str, Any]) -> None:
        self.profiles_file.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")

    def _profile_db(self, prof: dict[str, Any]) -> Path:
        if prof.get("id") == "default":
            return self.default_db_path
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        return self.profiles_dir / Path(prof.get("db_file") or f"{prof['id']}.db").name

    def _load_or_init_profiles(self) -> None:
        with _DB_LOCK:
            reg = self._read_profiles()
            if not self.profiles_file.is_file():
                self._write_profiles(reg)
            act = next((p for p in reg["profiles"] if p["id"] == reg["active_id"]), reg["profiles"][0])
            self.active_profile_id = act["id"]
            self.db_path = self._profile_db(act)

    def list_profiles(self) -> dict[str, Any]:
        with _DB_LOCK:
            reg = self._read_profiles()
            return {"active_id": self.active_profile_id, "profiles": reg["profiles"]}

    def get_active_profile(self) -> dict[str, Any]:
        with _DB_LOCK:
            reg = self._read_profiles()
            return next((p for p in reg["profiles"] if p["id"] == self.active_profile_id), reg["profiles"][0])

    def create_profile(self, name: str, avatar_color: str = "#1e4fa3") -> dict[str, Any]:
        pid = f"prof_{uuid.uuid4().hex[:8]}"
        entry = {
            "id": pid,
            "name": (name or "").strip()[:40] or "Nuevo Perfil",
            "avatar_color": _sanitize_hex_color(avatar_color, "#1e4fa3"),
            "db_file": f"{pid}.db",
            "created_at": time.time(),
        }
        with _DB_LOCK:
            reg = self._read_profiles()
            reg["profiles"].append(entry)
            self._write_profiles(reg)
        return entry

    def update_profile(self, pid: str, name: str, avatar_color: str = "") -> dict[str, Any] | None:
        with _DB_LOCK:
            reg = self._read_profiles()
            for p in reg["profiles"]:
                if p["id"] == pid:
                    if (name or "").strip():
                        p["name"] = name.strip()[:40]
                    if (avatar_color or "").strip():
                        p["avatar_color"] = _sanitize_hex_color(avatar_color, p.get("avatar_color", "#1e4fa3"))
                    self._write_profiles(reg)
                    return p
        return None

    def switch_profile(self, pid: str) -> dict[str, Any] | None:
        with _DB_LOCK:
            reg = self._read_profiles()
            target = next((p for p in reg["profiles"] if p["id"] == pid), None)
            if not target:
                return None
            reg["active_id"] = target["id"]
            self._write_profiles(reg)
            self.active_profile_id = target["id"]
            self.db_path = self._profile_db(target)
            self.close()
            self._init_schema()
            return target

    def delete_profile(self, pid: str) -> bool:
        if pid == "default":
            return False
        with _DB_LOCK:
            reg = self._read_profiles()
            target = next((p for p in reg["profiles"] if p["id"] == pid), None)
            if not target:
                return False
            reg["profiles"] = [p for p in reg["profiles"] if p["id"] != pid]
            if self.active_profile_id == pid:
                reg["active_id"] = "default"
                self.active_profile_id = "default"
                self.db_path = self.default_db_path
                self.close()
                self._init_schema()
            self._write_profiles(reg)
            dbf = self._profile_db(target)
            for sfx in ("", "-wal", "-shm"):
                try:
                    Path(str(dbf) + sfx).unlink(missing_ok=True)
                except OSError:
                    pass
            return True

    def close(self) -> None:
        with _DB_LOCK:
            c = getattr(self, "_shared_conn", None)
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
                self._shared_conn = None
                self._shared_conn_path = None

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def _get_shared_conn(self) -> sqlite3.Connection:
        c = getattr(self, "_shared_conn", None)
        cp = getattr(self, "_shared_conn_path", None)
        if c is not None and cp == self.db_path:
            return c
        if c is not None:
            try:
                c.close()
            except Exception:
                pass
        c = sqlite3.connect(str(self.db_path), check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL;")
        c.execute("PRAGMA synchronous=NORMAL;")
        c.execute("PRAGMA foreign_keys=ON;")
        c.execute("PRAGMA busy_timeout=5000;")
        c.execute("PRAGMA temp_store=MEMORY;")
        self._shared_conn = c
        self._shared_conn_path = self.db_path
        return c

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        with _DB_LOCK:
            c = self._get_shared_conn()
            with c:
                yield c

    def _init_schema(self) -> None:
        with _DB_LOCK, self._conn() as c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS tracks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    artist TEXT NOT NULL,
                    album TEXT DEFAULT '',
                    duration INTEGER DEFAULT 0,
                    cover_url TEXT DEFAULT '',
                    source TEXT DEFAULT 'online',
                    youtube_id TEXT DEFAULT '',
                    preview_url TEXT DEFAULT '',
                    local_path TEXT DEFAULT '',
                    file_format TEXT DEFAULT '',
                    file_size INTEGER DEFAULT 0,
                    is_downloaded INTEGER DEFAULT 0,
                    is_local_import INTEGER DEFAULT 0,
                    play_count INTEGER DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS likes (
                    track_id TEXT PRIMARY KEY,
                    liked_at REAL NOT NULL,
                    FOREIGN KEY (track_id) REFERENCES tracks(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS playlists (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    cover_gradient TEXT DEFAULT 'linear-gradient(135deg, #1ed760 0%, #0d5c2e 100%)',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS playlist_tracks (
                    playlist_id TEXT NOT NULL,
                    track_id TEXT NOT NULL,
                    position INTEGER NOT NULL,
                    added_at REAL NOT NULL,
                    PRIMARY KEY (playlist_id, track_id),
                    FOREIGN KEY (playlist_id) REFERENCES playlists(id) ON DELETE CASCADE,
                    FOREIGN KEY (track_id) REFERENCES tracks(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS play_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track_id TEXT NOT NULL,
                    played_at REAL NOT NULL,
                    FOREIGN KEY (track_id) REFERENCES tracks(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS lyrics_cache (
                    track_id TEXT PRIMARY KEY,
                    synced_lyrics TEXT DEFAULT '',
                    plain_lyrics TEXT DEFAULT '',
                    fetched_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS artist_affinity (
                    artist_key TEXT PRIMARY KEY,
                    artist_name TEXT NOT NULL,
                    score REAL DEFAULT 0.0,
                    plays INTEGER DEFAULT 0,
                    completes INTEGER DEFAULT 0,
                    skips INTEGER DEFAULT 0,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS track_feedback (
                    track_id TEXT PRIMARY KEY,
                    completes INTEGER DEFAULT 0,
                    skips INTEGER DEFAULT 0,
                    dismissed INTEGER DEFAULT 0,
                    last_event_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS pinned_sources (
                    track_id TEXT PRIMARY KEY,
                    youtube_id TEXT NOT NULL,
                    resolved_title TEXT DEFAULT '',
                    updated_at REAL NOT NULL
                );
                """
            )
            try:
                c.execute("ALTER TABLE playlists ADD COLUMN auto_offline INTEGER DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            cnt = c.execute("SELECT COUNT(*) FROM playlists").fetchone()[0]
            if cnt == 0:
                now = time.time()
                c.executemany(
                    "INSERT OR IGNORE INTO playlists (id, name, description, cover_gradient, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                    [
                        ("pl-mix-movil", "Mi Mix Diario", "Tus canciones favoritas en el celular.", "linear-gradient(135deg, #1ed760 0%, #0e7a57 100%)", now, now),
                        ("pl-chill-movil", "Modo Enfoque & Chill", "Música relajante para cualquier momento.", "linear-gradient(135deg, #6366f1 0%, #3b0764 100%)", now, now),
                    ],
                )

    def _row_to_track(self, row: sqlite3.Row, liked_ids: set[str] | None = None) -> dict[str, Any]:
        d = dict(row)
        lp = d.get("local_path") or ""
        exists = bool(lp and Path(lp).is_file())
        d["is_downloaded"] = bool(d.get("is_downloaded") and exists)
        d["is_local_import"] = bool(d.get("is_local_import") and exists)
        d["has_local_file"] = exists
        if liked_ids is not None:
            d["is_liked"] = d["id"] in liked_ids
        return d

    def get_liked_ids(self) -> set[str]:
        with _DB_LOCK, self._conn() as c:
            return {r["track_id"] for r in c.execute("SELECT track_id FROM likes").fetchall()}

    def upsert_track(self, track: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        tid = str(track["id"])
        with _DB_LOCK, self._conn() as c:
            ex = c.execute("SELECT * FROM tracks WHERE id = ?", (tid,)).fetchone()
            if ex:
                c.execute(
                    """
                    UPDATE tracks SET
                        title = COALESCE(NULLIF(?, ''), title),
                        artist = COALESCE(NULLIF(?, ''), artist),
                        album = COALESCE(NULLIF(?, ''), album),
                        duration = CASE WHEN ? > 0 THEN ? ELSE duration END,
                        cover_url = COALESCE(NULLIF(?, ''), cover_url),
                        youtube_id = COALESCE(NULLIF(?, ''), youtube_id),
                        preview_url = COALESCE(NULLIF(?, ''), preview_url),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        track.get("title", ""), track.get("artist", ""), track.get("album", ""),
                        int(track.get("duration") or 0), int(track.get("duration") or 0),
                        track.get("cover_url", ""), track.get("youtube_id", ""), track.get("preview_url", ""),
                        now, tid,
                    ),
                )
            else:
                c.execute(
                    """
                    INSERT INTO tracks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        tid, track.get("title") or "Sin título", track.get("artist") or "Artista",
                        track.get("album") or "", int(track.get("duration") or 0),
                        track.get("cover_url") or "", track.get("source") or "online",
                        track.get("youtube_id") or "", track.get("preview_url") or "",
                        track.get("local_path") or "", track.get("file_format") or "",
                        int(track.get("file_size") or 0),
                        1 if track.get("is_downloaded") else 0,
                        1 if track.get("is_local_import") else 0,
                        now, now,
                    ),
                )
            row = c.execute("SELECT * FROM tracks WHERE id = ?", (tid,)).fetchone()
            return self._row_to_track(row, self.get_liked_ids())

    def get_track(self, tid: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._conn() as c:
            row = c.execute("SELECT * FROM tracks WHERE id = ?", (tid,)).fetchone()
            return self._row_to_track(row, self.get_liked_ids()) if row else None

    def set_youtube_id(self, tid: str, ytid: str, dur: int = 0) -> None:
        with _DB_LOCK, self._conn() as c:
            c.execute(
                "UPDATE tracks SET youtube_id = ?, duration = CASE WHEN ? > 0 AND duration = 0 THEN ? ELSE duration END, updated_at = ? WHERE id = ?",
                (ytid, dur, dur, time.time(), tid),
            )

    def get_pinned_source(self, tid: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._conn() as c:
            row = c.execute(
                "SELECT track_id, youtube_id, resolved_title, updated_at FROM pinned_sources WHERE track_id = ?",
                (tid,),
            ).fetchone()
            return dict(row) if row else None

    def set_pinned_source(self, tid: str, ytid: str, resolved_title: str = "") -> None:
        now = time.time()
        with _DB_LOCK, self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO pinned_sources (track_id, youtube_id, resolved_title, updated_at) VALUES (?, ?, ?, ?)",
                (tid, ytid, resolved_title, now),
            )
            c.execute("UPDATE tracks SET youtube_id = ?, updated_at = ? WHERE id = ?", (ytid, now, tid))

    def update_track_metadata(self, tid: str, title: str, artist: str, album: str = "") -> dict[str, Any] | None:
        now = time.time()
        ct = (title or "").strip()[:160]
        ca = (artist or "").strip()[:160]
        cal = (album or "").strip()[:160]
        with _DB_LOCK, self._conn() as c:
            if not c.execute("SELECT 1 FROM tracks WHERE id = ?", (tid,)).fetchone():
                return None
            c.execute(
                """
                UPDATE tracks SET
                    title = CASE WHEN ? != '' THEN ? ELSE title END,
                    artist = CASE WHEN ? != '' THEN ? ELSE artist END,
                    album = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (ct, ct, ca, ca, cal, now, tid),
            )
            row = c.execute("SELECT * FROM tracks WHERE id = ?", (tid,)).fetchone()
            return self._row_to_track(row, self.get_liked_ids()) if row else None

    def mark_downloaded(self, tid: str, path: str, fmt: str, size: int) -> None:
        with _DB_LOCK, self._conn() as c:
            c.execute(
                "UPDATE tracks SET local_path=?, file_format=?, file_size=?, is_downloaded=1, updated_at=? WHERE id=?",
                (path, fmt, size, time.time(), tid),
            )
        tr = self.get_track(tid)
        if tr:
            self.record_feedback(tr, "download")

    def remove_download(self, tid: str) -> None:
        with _DB_LOCK, self._conn() as c:
            c.execute("UPDATE tracks SET local_path='', file_format='', file_size=0, is_downloaded=0, updated_at=? WHERE id=?", (time.time(), tid))

    def delete_local_track(self, tid: str) -> None:
        with _DB_LOCK, self._conn() as c:
            c.execute("DELETE FROM tracks WHERE id=? AND is_local_import=1", (tid,))

    def prune_unselected_local_tracks(self, allowed_folders: list[str] | None, skip_noise: bool = True) -> int:
        """Remove scanned external device tracks (id LIKE 'local:%') outside selected folders."""
        removed = 0
        with _DB_LOCK, self._conn() as c:
            rows = c.execute(
                "SELECT id, local_path FROM tracks WHERE id LIKE 'local:%' AND is_local_import = 1"
            ).fetchall()
            for r in rows:
                lp = str(r["local_path"] or "")
                keep = _is_local_path_allowed(lp, allowed_folders, skip_noise=skip_noise)
                if not keep:
                    c.execute("DELETE FROM tracks WHERE id = ?", (r["id"],))
                    removed += 1
        return removed

    def get_downloads(self) -> list[dict[str, Any]]:
        with _DB_LOCK, self._conn() as c:
            rows = c.execute("SELECT * FROM tracks WHERE is_downloaded=1 OR is_local_import=1 ORDER BY updated_at DESC").fetchall()
            lk = self.get_liked_ids()
            return [t for r in rows if (t := self._row_to_track(r, lk))["has_local_file"]]

    def toggle_like(self, track: dict[str, Any]) -> bool:
        saved = self.upsert_track(track)
        tid = saved["id"]
        with _DB_LOCK, self._conn() as c:
            if c.execute("SELECT 1 FROM likes WHERE track_id=?", (tid,)).fetchone():
                c.execute("DELETE FROM likes WHERE track_id=?", (tid,))
                liked = False
            else:
                c.execute("INSERT INTO likes VALUES (?, ?)", (tid, time.time()))
                liked = True
        self.record_feedback(saved, "like" if liked else "unlike")
        return liked

    def get_likes(self) -> list[dict[str, Any]]:
        with _DB_LOCK, self._conn() as c:
            rows = c.execute("SELECT t.* FROM tracks t JOIN likes l ON l.track_id=t.id ORDER BY l.liked_at DESC").fetchall()
            lk = self.get_liked_ids()
            return [self._row_to_track(r, lk) for r in rows]

    def record_play(self, track: dict[str, Any]) -> dict[str, Any]:
        saved = self.upsert_track(track)
        tid = saved["id"]
        now = time.time()
        with _DB_LOCK, self._conn() as c:
            c.execute("INSERT INTO play_history (track_id, played_at) VALUES (?, ?)", (tid, now))
            c.execute("UPDATE tracks SET play_count = play_count + 1, updated_at = ? WHERE id = ?", (now, tid))
        return self.get_track(tid) or saved

    def get_recent(self, limit: int = 16) -> list[dict[str, Any]]:
        with _DB_LOCK, self._conn() as c:
            rows = c.execute(
                "SELECT t.*, MAX(h.played_at) lp FROM play_history h JOIN tracks t ON t.id=h.track_id GROUP BY t.id ORDER BY lp DESC LIMIT ?",
                (limit,),
            ).fetchall()
            lk = self.get_liked_ids()
            return [self._row_to_track(r, lk) for r in rows]

    def get_most_played(self, limit: int = 12) -> list[dict[str, Any]]:
        with _DB_LOCK, self._conn() as c:
            rows = c.execute("SELECT * FROM tracks WHERE play_count > 0 ORDER BY play_count DESC LIMIT ?", (limit,)).fetchall()
            lk = self.get_liked_ids()
            return [self._row_to_track(r, lk) for r in rows]

    def list_playlists(self) -> list[dict[str, Any]]:
        with _DB_LOCK, self._conn() as c:
            rows = c.execute("SELECT * FROM playlists ORDER BY created_at DESC").fetchall()
            out = []
            for r in rows:
                pl = dict(r)
                st = c.execute(
                    """
                    SELECT COUNT(*) cnt,
                           (SELECT t.cover_url FROM playlist_tracks pt2 JOIN tracks t ON t.id=pt2.track_id
                            WHERE pt2.playlist_id=? AND t.cover_url!='' ORDER BY pt2.position ASC LIMIT 1) cov
                    FROM playlist_tracks WHERE playlist_id=?
                    """,
                    (pl["id"], pl["id"]),
                ).fetchone()
                pl["track_count"] = st["cnt"] if st else 0
                pl["cover_url"] = (st["cov"] or "") if st else ""
                pl["auto_offline"] = bool(pl.get("auto_offline"))
                tids = c.execute(
                    "SELECT track_id FROM playlist_tracks WHERE playlist_id=? ORDER BY position ASC",
                    (pl["id"],),
                ).fetchall()
                pl["track_ids"] = [tr["track_id"] for tr in tids]
                out.append(pl)
            return out

    def get_playlist(self, pid: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._conn() as c:
            r = c.execute("SELECT * FROM playlists WHERE id=?", (pid,)).fetchone()
            if not r:
                return None
            pl = dict(r)
            trows = c.execute(
                "SELECT t.* FROM playlist_tracks pt JOIN tracks t ON t.id=pt.track_id WHERE pt.playlist_id=? ORDER BY pt.position ASC",
                (pid,),
            ).fetchall()
            lk = self.get_liked_ids()
            tracks = [self._row_to_track(x, lk) for x in trows]
            pl["tracks"] = tracks
            pl["track_count"] = len(tracks)
            pl["auto_offline"] = bool(pl.get("auto_offline"))
            pl["cover_url"] = next((t["cover_url"] for t in tracks if t.get("cover_url")), "")
            return pl

    def set_playlist_auto_offline(self, pid: str, enabled: bool) -> dict[str, Any] | None:
        with _DB_LOCK, self._conn() as c:
            cur = c.execute(
                "UPDATE playlists SET auto_offline=?, updated_at=? WHERE id=?",
                (1 if enabled else 0, time.time(), pid),
            )
            if cur.rowcount == 0:
                return None
        return self.get_playlist(pid)

    def get_listening_stats(self) -> dict[str, Any]:
        with _DB_LOCK, self._conn() as c:
            tot = c.execute(
                """
                SELECT COUNT(*) AS plays,
                       COALESCE(SUM(CASE WHEN t.duration > 0 THEN t.duration ELSE 195 END), 0) AS total_sec
                FROM play_history ph
                LEFT JOIN tracks t ON t.id = ph.track_id
                """
            ).fetchone()
            likes_cnt = int(c.execute("SELECT COUNT(*) FROM likes").fetchone()[0])
            dl_cnt = int(c.execute("SELECT COUNT(*) FROM tracks WHERE is_downloaded=1 AND local_path != ''").fetchone()[0])
            day_rows = c.execute(
                "SELECT DISTINCT date(played_at, 'unixepoch', 'localtime') AS d FROM play_history ORDER BY d DESC"
            ).fetchall()

            import datetime as _dt
            days = [str(r["d"]) for r in day_rows if r["d"]]
            streak = 0
            if days:
                today = _dt.date.today()
                cursor = today
                day_set = set(days)
                if cursor.isoformat() not in day_set and (today - _dt.timedelta(days=1)).isoformat() in day_set:
                    cursor = today - _dt.timedelta(days=1)
                while cursor.isoformat() in day_set:
                    streak += 1
                    cursor -= _dt.timedelta(days=1)

            top_art = c.execute(
                """
                SELECT t.artist, COUNT(*) AS plays,
                       MAX(CASE WHEN t.cover_url != '' THEN t.cover_url ELSE '' END) AS cover_url
                FROM play_history ph
                INNER JOIN tracks t ON t.id = ph.track_id
                WHERE t.artist != ''
                GROUP BY LOWER(t.artist)
                ORDER BY plays DESC
                LIMIT 5
                """
            ).fetchall()
            top_tr = c.execute(
                """
                SELECT t.*, COUNT(*) AS plays
                FROM play_history ph
                INNER JOIN tracks t ON t.id = ph.track_id
                GROUP BY ph.track_id
                ORDER BY plays DESC, MAX(ph.played_at) DESC
                LIMIT 5
                """
            ).fetchall()
            lk = self.get_liked_ids()

        total_plays = int(tot["plays"] or 0) if tot else 0
        total_sec = int(tot["total_sec"] or 0) if tot else 0
        top_tracks = []
        for r in top_tr:
            d = self._row_to_track(r, lk)
            d["plays"] = int(r["plays"] or 0)
            top_tracks.append(d)
        return {
            "total_plays": total_plays,
            "total_minutes": round(total_sec / 60),
            "total_hours": round(total_sec / 3600, 1),
            "likes_count": likes_cnt,
            "downloads_count": dl_cnt,
            "streak_days": streak,
            "active_days": len(days),
            "top_artists": [{"artist": r["artist"], "plays": int(r["plays"] or 0), "cover_url": r["cover_url"] or ""} for r in top_art],
            "top_tracks": top_tracks,
        }

    def get_smart_playlists(self) -> list[dict[str, Any]]:
        now = time.time()
        month_ago = now - 30 * 86400
        two_weeks_ago = now - 14 * 86400
        with _DB_LOCK, self._conn() as c:
            lk = self.get_liked_ids()
            top_month_rows = c.execute(
                """
                SELECT t.*, COUNT(*) AS recent_plays FROM play_history ph
                INNER JOIN tracks t ON t.id = ph.track_id
                WHERE ph.played_at >= ? GROUP BY ph.track_id
                ORDER BY recent_plays DESC, MAX(ph.played_at) DESC LIMIT 30
                """,
                (month_ago,),
            ).fetchall()
            forgotten_rows = c.execute(
                """
                SELECT t.*, MAX(ph.played_at) AS last_played FROM likes l
                INNER JOIN tracks t ON t.id = l.track_id
                LEFT JOIN play_history ph ON ph.track_id = t.id
                GROUP BY t.id HAVING last_played IS NULL OR last_played < ?
                ORDER BY l.liked_at DESC LIMIT 30
                """,
                (two_weeks_ago,),
            ).fetchall()
            offline_rows = c.execute(
                "SELECT * FROM tracks WHERE is_downloaded = 1 OR is_local_import = 1 ORDER BY updated_at DESC LIMIT 100"
            ).fetchall()
            disc_rows = c.execute(
                "SELECT * FROM tracks WHERE play_count BETWEEN 1 AND 2 ORDER BY created_at DESC LIMIT 25"
            ).fetchall()
        offline = [t for t in (self._row_to_track(r, lk) for r in offline_rows) if t.get("has_local_file") or t.get("is_downloaded")]
        return [
            {"id": "smart-top-month", "name": "Favoritas del Mes", "subtitle": "Tus más escuchadas de los últimos 30 días", "icon": "fa-fire", "gradient": "linear-gradient(135deg, #f97316 0%, #9a3412 100%)", "tracks": [self._row_to_track(r, lk) for r in top_month_rows]},
            {"id": "smart-forgotten", "name": "Olvidadas que te encantaban", "subtitle": "Me Gusta que no suenan hace semanas", "icon": "fa-clock-rotate-left", "gradient": "linear-gradient(135deg, #8b5cf6 0%, #3b0764 100%)", "tracks": [self._row_to_track(r, lk) for r in forgotten_rows]},
            {"id": "smart-offline", "name": "Listo para Viaje (Offline)", "subtitle": "Descargas e importaciones sin internet", "icon": "fa-plane-departure", "gradient": "linear-gradient(135deg, #10b981 0%, #064e3b 100%)", "tracks": offline},
            {"id": "smart-discoveries", "name": "Descubrimientos Recientes", "subtitle": "Joyas nuevas en tu historial", "icon": "fa-compass", "gradient": "linear-gradient(135deg, #2b59ff 0%, #172554 100%)", "tracks": [self._row_to_track(r, lk) for r in disc_rows]},
        ]

    def create_playlist(self, name: str, desc: str = "") -> dict[str, Any]:
        pid = f"pl-{uuid.uuid4().hex[:10]}"
        now = time.time()
        grads = [
            "linear-gradient(135deg, #1ed760 0%, #0d5c2e 100%)",
            "linear-gradient(135deg, #ec4899 0%, #6d28d9 100%)",
            "linear-gradient(135deg, #06b6d4 0%, #1d4ed8 100%)",
        ]
        with _DB_LOCK, self._conn() as c:
            c.execute(
                "INSERT INTO playlists (id, name, description, cover_gradient, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (pid, name.strip() or "Playlist", desc.strip(), grads[int(now) % len(grads)], now, now),
            )
        return self.get_playlist(pid)  # type: ignore[return-value]

    def update_playlist(self, pid: str, name: str, desc: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._conn() as c:
            c.execute("UPDATE playlists SET name=?, description=?, updated_at=? WHERE id=?", (name.strip(), desc.strip(), time.time(), pid))
        return self.get_playlist(pid)

    def delete_playlist(self, pid: str) -> None:
        with _DB_LOCK, self._conn() as c:
            c.execute("DELETE FROM playlists WHERE id=?", (pid,))

    def add_playlist_track(self, pid: str, track: dict[str, Any]) -> dict[str, Any] | None:
        saved = self.upsert_track(track)
        now = time.time()
        with _DB_LOCK, self._conn() as c:
            pos = c.execute("SELECT COALESCE(MAX(position),0)+1 FROM playlist_tracks WHERE playlist_id=?", (pid,)).fetchone()[0]
            c.execute("INSERT OR IGNORE INTO playlist_tracks VALUES (?, ?, ?, ?)", (pid, saved["id"], pos, now))
        self.record_feedback(saved, "add_playlist")
        return self.get_playlist(pid)

    def add_playlist_tracks_batch(self, pid: str, tracks: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not tracks:
            return self.get_playlist(pid)
        now = time.time()
        with _DB_LOCK, self._conn() as c:
            if not c.execute("SELECT 1 FROM playlists WHERE id=?", (pid,)).fetchone():
                return None
            pos = int(c.execute("SELECT COALESCE(MAX(position),0) FROM playlist_tracks WHERE playlist_id=?", (pid,)).fetchone()[0] or 0)
            for track in tracks:
                if not isinstance(track, dict) or not track.get("id"):
                    continue
                tid = str(track["id"])
                ex = c.execute("SELECT 1 FROM tracks WHERE id=?", (tid,)).fetchone()
                if ex:
                    c.execute(
                        """
                        UPDATE tracks SET
                            title = COALESCE(NULLIF(?, ''), title),
                            artist = COALESCE(NULLIF(?, ''), artist),
                            album = COALESCE(NULLIF(?, ''), album),
                            duration = CASE WHEN ? > 0 THEN ? ELSE duration END,
                            cover_url = COALESCE(NULLIF(?, ''), cover_url),
                            source = COALESCE(NULLIF(?, ''), source),
                            youtube_id = COALESCE(NULLIF(?, ''), youtube_id),
                            preview_url = COALESCE(NULLIF(?, ''), preview_url),
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            track.get("title") or "", track.get("artist") or "", track.get("album") or "",
                            int(track.get("duration") or 0), int(track.get("duration") or 0),
                            track.get("cover_url") or "", track.get("source") or "",
                            track.get("youtube_id") or "", track.get("preview_url") or "", now, tid,
                        ),
                    )
                else:
                    c.execute(
                        "INSERT INTO tracks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
                        (
                            tid, track.get("title") or "Sin título", track.get("artist") or "Artista",
                            track.get("album") or "", int(track.get("duration") or 0),
                            track.get("cover_url") or "", track.get("source") or "online",
                            track.get("youtube_id") or "", track.get("preview_url") or "",
                            track.get("local_path") or "", track.get("file_format") or "",
                            int(track.get("file_size") or 0),
                            1 if track.get("is_downloaded") else 0,
                            1 if track.get("is_local_import") else 0,
                            now, now,
                        ),
                    )
                pos += 1
                c.execute("INSERT OR IGNORE INTO playlist_tracks VALUES (?, ?, ?, ?)", (pid, tid, pos, now))
            c.execute("UPDATE playlists SET updated_at=? WHERE id=?", (now, pid))
        return self.get_playlist(pid)

    def remove_playlist_track(self, pid: str, tid: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._conn() as c:
            c.execute("DELETE FROM playlist_tracks WHERE playlist_id=? AND track_id=?", (pid, tid))
        return self.get_playlist(pid)

    def reorder_playlist_tracks(self, pid: str, track_ids: list[str]) -> dict[str, Any] | None:
        with _DB_LOCK, self._conn() as c:
            if not c.execute("SELECT 1 FROM playlists WHERE id=?", (pid,)).fetchone():
                return None
            rows = c.execute("SELECT track_id FROM playlist_tracks WHERE playlist_id=? ORDER BY position ASC, added_at ASC", (pid,)).fetchall()
            ex = [str(r["track_id"]) for r in rows]
            ex_set = set(ex)
            ordered = [str(x) for x in track_ids if str(x) in ex_set]
            seen = set(ordered)
            for tid in ex:
                if tid not in seen:
                    ordered.append(tid)
            for pos, tid in enumerate(ordered, start=1):
                c.execute("UPDATE playlist_tracks SET position=? WHERE playlist_id=? AND track_id=?", (pos, pid, tid))
            c.execute("UPDATE playlists SET updated_at=? WHERE id=?", (time.time(), pid))
        return self.get_playlist(pid)

    def get_lyrics_cache(self, tid: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._conn() as c:
            r = c.execute("SELECT synced_lyrics, plain_lyrics FROM lyrics_cache WHERE track_id=?", (tid,)).fetchone()
            return dict(r) if r else None

    def save_lyrics_cache(self, tid: str, synced: str, plain: str) -> None:
        with _DB_LOCK, self._conn() as c:
            c.execute("INSERT OR REPLACE INTO lyrics_cache VALUES (?, ?, ?, ?)", (tid, synced, plain, time.time()))

    def record_feedback(self, track: dict[str, Any], event: str) -> dict[str, Any]:
        weights = {
            "like": 2.5,
            "unlike": -1.5,
            "complete": 1.5,
            "download": 1.8,
            "add_playlist": 1.8,
            "skip": -0.8,
            "dismiss": -1.0,
        }
        delta = weights.get(event)
        if delta is None:
            return {"recorded": False}
        now = time.time()
        tid = str(track.get("id") or "")
        aname = (track.get("artist") or "").strip()
        ak = _norm_artist_key(aname)
        with _DB_LOCK, self._conn() as c:
            if ak and aname.lower() not in ("youtube", "música local", "artista desconocido", "artista"):
                row = c.execute("SELECT score, plays, completes, skips FROM artist_affinity WHERE artist_key=?", (ak,)).fetchone()
                if row:
                    ns = max(-8.0, min(25.0, float(row["score"]) + delta))
                    c.execute(
                        "UPDATE artist_affinity SET artist_name=?, score=?, plays=?, completes=?, skips=?, updated_at=? WHERE artist_key=?",
                        (
                            aname,
                            ns,
                            int(row["plays"]) + (1 if event in ("complete", "skip") else 0),
                            int(row["completes"]) + (1 if event == "complete" else 0),
                            int(row["skips"]) + (1 if event == "skip" else 0),
                            now,
                            ak,
                        ),
                    )
                else:
                    c.execute(
                        "INSERT INTO artist_affinity VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            ak,
                            aname,
                            max(-8.0, min(25.0, delta)),
                            1 if event in ("complete", "skip") else 0,
                            1 if event == "complete" else 0,
                            1 if event == "skip" else 0,
                            now,
                        ),
                    )
            if tid and event in ("complete", "skip", "dismiss"):
                fr = c.execute("SELECT completes, skips, dismissed FROM track_feedback WHERE track_id=?", (tid,)).fetchone()
                ci = 1 if event == "complete" else 0
                si = 1 if event == "skip" else 0
                di = 1 if event == "dismiss" else 0
                if fr:
                    c.execute(
                        "UPDATE track_feedback SET completes=?, skips=?, dismissed=?, last_event_at=? WHERE track_id=?",
                        (int(fr["completes"]) + ci, int(fr["skips"]) + si, int(fr["dismissed"]) + di, now, tid),
                    )
                else:
                    c.execute("INSERT INTO track_feedback VALUES (?, ?, ?, ?, ?)", (tid, ci, si, di, now))
        return {"recorded": True, "event": event, "artist_key": ak}

    def reset_taste_profile(self) -> None:
        with _DB_LOCK, self._conn() as c:
            c.execute("DELETE FROM artist_affinity")
            c.execute("DELETE FROM track_feedback")

    def get_taste_profile(self) -> dict[str, Any]:
        with _DB_LOCK, self._conn() as c:
            aff_rows = c.execute("SELECT artist_key, artist_name, score, completes, skips FROM artist_affinity ORDER BY score DESC").fetchall()
            artist_rows = c.execute(
                """
                SELECT DISTINCT t.artist FROM tracks t JOIN likes l ON l.track_id = t.id
                UNION
                SELECT artist FROM (
                    SELECT artist FROM tracks WHERE play_count >= 2 ORDER BY play_count DESC LIMIT 30
                )
                """
            ).fetchall()
            recent_rows = c.execute("SELECT track_id FROM play_history ORDER BY played_at DESC LIMIT 30").fetchall()
            fb_rows = c.execute("SELECT track_id, completes, skips, dismissed FROM track_feedback").fetchall()
            likes_cnt = c.execute("SELECT COUNT(*) FROM likes").fetchone()[0]
            plays_cnt = c.execute("SELECT COUNT(*) FROM play_history").fetchone()[0]

        artist_scores: dict[str, float] = {}
        artist_names: dict[str, str] = {}
        tot_c, tot_s = 0, 0
        for r in aff_rows:
            ak = str(r["artist_key"])
            artist_scores[ak] = float(r["score"])
            artist_names[ak] = str(r["artist_name"])
            tot_c += int(r["completes"] or 0)
            tot_s += int(r["skips"] or 0)

        liked_artists: set[str] = set()
        for r in artist_rows:
            nm = (r["artist"] or "").strip()
            ak = _norm_artist_key(nm)
            if ak:
                liked_artists.add(ak)
                if ak not in artist_scores:
                    artist_scores[ak] = 2.0
                    artist_names[ak] = nm
        for ak, sc in artist_scores.items():
            if sc >= 1.5:
                liked_artists.add(ak)

        disliked = {
            str(r["track_id"])
            for r in fb_rows
            if int(r["dismissed"] or 0) >= 1 or (int(r["skips"] or 0) >= 2 and int(r["completes"] or 0) == 0)
        }
        top_artists = [
            {"artist_key": ak, "artist_name": artist_names.get(ak, ak), "score": round(sc, 2)}
            for ak, sc in sorted(artist_scores.items(), key=lambda kv: kv[1], reverse=True)
            if sc > 0.4
        ][:10]

        return {
            "liked_artists": liked_artists,
            "artist_scores": artist_scores,
            "disliked_track_ids": disliked,
            "recent_track_ids": {str(r["track_id"]) for r in recent_rows},
            "top_artists": top_artists,
            "stats": {
                "likes_count": int(likes_cnt),
                "total_plays": int(plays_cnt),
                "learned_artists": len(top_artists),
                "completes": tot_c,
                "skips": tot_s,
            },
        }

    def export_profile_snapshot(self) -> dict[str, Any]:
        prof = self.get_active_profile()
        pls = [p for x in self.list_playlists() if (p := self.get_playlist(x["id"]))]
        with _DB_LOCK, self._conn() as c:
            aff = [dict(r) for r in c.execute("SELECT * FROM artist_affinity").fetchall()]
            fb = [dict(r) for r in c.execute("SELECT * FROM track_feedback").fetchall()]
            pinned = [dict(r) for r in c.execute("SELECT track_id, youtube_id, resolved_title FROM pinned_sources").fetchall()]
            liked_rows = c.execute(
                "SELECT t.*, l.liked_at AS _liked_at FROM tracks t JOIN likes l ON l.track_id=t.id ORDER BY l.liked_at DESC"
            ).fetchall()

        def _clean(t: dict[str, Any]) -> dict[str, Any]:
            item = {
                "id": t.get("id", ""), "title": t.get("title", ""), "artist": t.get("artist", ""),
                "album": t.get("album", ""), "duration": int(t.get("duration") or 0),
                "cover_url": t.get("cover_url", ""), "source": t.get("source", "online"),
                "youtube_id": t.get("youtube_id", ""), "preview_url": t.get("preview_url", ""),
            }
            if t.get("_liked_at") is not None:
                item["liked_at"] = float(t["_liked_at"])
            return item

        liked_export = [_clean(dict(r)) for r in liked_rows]
        return {
            "app": "DSoundPro", "schema_version": 2, "exported_at": time.time(),
            "profile": {"name": prof.get("name", "Principal"), "avatar_color": _sanitize_hex_color(prof.get("avatar_color", "#1e4fa3"))},
            "settings": self.get_settings(),
            "likes": liked_export,
            "liked_track_ids": [t["id"] for t in liked_export if t.get("id")],
            "playlists": [{"name": p["name"], "description": p.get("description", ""), "cover_gradient": p.get("cover_gradient", ""), "auto_offline": bool(p.get("auto_offline")), "tracks": [_clean(t) for t in (p.get("tracks") or [])]} for p in pls],
            "history": [_clean(t) for t in self.get_recent(50)],
            "artist_affinity": aff,
            "track_feedback": fb,
            "pinned_sources": pinned,
        }

    def import_profile_snapshot(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("Archivo inválido")
        st = payload.get("settings")
        if isinstance(st, dict) and st:
            allowed = {"download_format", "download_bitrate", "eq_preset", "eq_gains", "custom_eq_presets", "audio_effects", "crossfade", "normalize_volume", "censorship_filter", "audio_cache_mb", "audio_output_id", "audio_output_label", "autoplay_radio", "theme_color", "dynamic_ambient"}
            flt = {k: v for k, v in st.items() if k in allowed}
            if flt:
                self.save_settings(flt)
        likes_n = 0
        raw_likes = payload.get("likes") or []
        base_ts = time.time()
        imported_like_ids: set[str] = set()
        for idx, tr in enumerate(raw_likes):
            if isinstance(tr, dict) and tr.get("id"):
                s = self.upsert_track(tr)
                liked_ts = float(tr.get("liked_at") or (base_ts - idx * 0.001))
                with _DB_LOCK, self._conn() as c:
                    c.execute("INSERT OR REPLACE INTO likes (track_id, liked_at) VALUES (?, ?)", (s["id"], liked_ts))
                imported_like_ids.add(s["id"])
                likes_n += 1
        by_name = {p["name"].strip().lower(): p["id"] for p in self.list_playlists()}
        pls_n = 0
        for pl in payload.get("playlists") or []:
            if not isinstance(pl, dict) or not pl.get("name"):
                continue
            nm = str(pl["name"]).strip()
            pid = by_name.get(nm.lower())
            if not pid:
                pid = self.create_playlist(nm, str(pl.get("description") or ""))["id"]
                by_name[nm.lower()] = pid
                if pl.get("auto_offline"):
                    self.set_playlist_auto_offline(pid, True)
            pl_tracks = [tr for tr in (pl.get("tracks") or []) if isinstance(tr, dict) and tr.get("id")]
            if pl_tracks:
                self.add_playlist_tracks_batch(pid, pl_tracks)
            pls_n += 1
        for idx, tid in enumerate(payload.get("liked_track_ids") or []):
            tid_s = str(tid or "").strip()
            if not tid_s or tid_s in imported_like_ids:
                continue
            with _DB_LOCK, self._conn() as c:
                if c.execute("SELECT 1 FROM tracks WHERE id = ?", (tid_s,)).fetchone():
                    c.execute(
                        "INSERT OR IGNORE INTO likes (track_id, liked_at) VALUES (?, ?)",
                        (tid_s, base_ts - (len(raw_likes) + idx) * 0.001),
                    )
                    imported_like_ids.add(tid_s)
                    likes_n += 1
        art_n = 0
        now = time.time()
        with _DB_LOCK, self._conn() as c:
            for a in payload.get("artist_affinity") or []:
                ak, an = str(a.get("artist_key") or "").strip(), str(a.get("artist_name") or "").strip()
                if not ak or not an:
                    continue
                sc = max(-8.0, min(25.0, float(a.get("score") or 0.0)))
                c.execute(
                    """
                    INSERT INTO artist_affinity VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(artist_key) DO UPDATE SET
                        score=MAX(-8.0, MIN(25.0, (artist_affinity.score + excluded.score)/2.0)),
                        plays=artist_affinity.plays+excluded.plays,
                        completes=artist_affinity.completes+excluded.completes,
                        skips=artist_affinity.skips+excluded.skips,
                        updated_at=excluded.updated_at
                    """,
                    (ak, an, sc, int(a.get("plays") or 0), int(a.get("completes") or 0), int(a.get("skips") or 0), now),
                )
                art_n += 1
            for fb in payload.get("track_feedback") or []:
                tid = str(fb.get("track_id") or "").strip()
                if tid:
                    c.execute("INSERT OR REPLACE INTO track_feedback VALUES (?, ?, ?, ?, ?)", (tid, int(fb.get("completes") or 0), int(fb.get("skips") or 0), int(fb.get("dismissed") or 0), now))
            for ps in payload.get("pinned_sources") or []:
                if not isinstance(ps, dict):
                    continue
                tid, yt_id = str(ps.get("track_id") or "").strip(), str(ps.get("youtube_id") or "").strip()
                if not tid or not yt_id:
                    continue
                c.execute(
                    "INSERT OR REPLACE INTO pinned_sources (track_id, youtube_id, resolved_title, updated_at) VALUES (?, ?, ?, ?)",
                    (tid, yt_id, str(ps.get("resolved_title") or "")[:160], now),
                )
                c.execute("UPDATE tracks SET youtube_id=?, updated_at=? WHERE id=?", (yt_id, now, tid))
        return {"imported": True, "likes_imported": likes_n, "playlists_imported": pls_n, "artists_imported": art_n}

    def get_lyrics_cache_count(self) -> int:
        with _DB_LOCK, self._conn() as c:
            r = c.execute("SELECT COUNT(*) cnt FROM lyrics_cache").fetchone()
            return int(r["cnt"]) if r else 0

    def get_settings(self) -> dict[str, Any]:
        defaults: dict[str, Any] = {
            "download_format": "m4a",
            "download_bitrate": "256",
            "eq_preset": "Flat",
            "eq_gains": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "custom_eq_presets": {},
            "audio_effects": {},
            "crossfade": False,
            "normalize_volume": False,
            "censorship_filter": False,
            "audio_cache_mb": 300,
            "audio_output_id": "default",
            "audio_output_label": "",
            "autoplay_radio": True,
            "auto_update_ytdlp": True,
            "local_music_folders": [],
            "local_music_folders_configured": False,
            "theme_color": "indigo",
            "dynamic_ambient": False,
            "telemetry_enabled": TELEMETRY_DEFAULT_ENABLED,
            "telemetry_notice_seen": False,
            "telemetry_dsn": DEFAULT_TELEMETRY_DSN,
            "telemetry_install_id": "",
            "telemetry_channel": TELEMETRY_RELEASE_CHANNEL,
        }
        with _DB_LOCK, self._conn() as c:
            for r in c.execute("SELECT key, value FROM settings").fetchall():
                try:
                    defaults[r["key"]] = json.loads(r["value"])
                except Exception:
                    defaults[r["key"]] = r["value"]
            if not defaults.get("telemetry_install_id"):
                new_id = str(uuid.uuid4())
                defaults["telemetry_install_id"] = new_id
                c.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", ("telemetry_install_id", json.dumps(new_id)))
        defaults["telemetry_channel"] = TELEMETRY_RELEASE_CHANNEL
        return defaults

    def save_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        with _DB_LOCK, self._conn() as c:
            for k, v in updates.items():
                c.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (k, json.dumps(v)))
        return self.get_settings()

    def enrich(self, tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not tracks:
            return []
        lk = self.get_liked_ids()
        ids = [str(t["id"]) for t in tracks]
        ph = ",".join("?" for _ in ids)
        lmap: dict[str, dict[str, Any]] = {}
        with _DB_LOCK, self._conn() as c:
            for r in c.execute(f"SELECT id, local_path, file_format, file_size, is_downloaded, youtube_id FROM tracks WHERE id IN ({ph})", ids).fetchall():
                lmap[r["id"]] = dict(r)
        res = []
        for t in tracks:
            item = dict(t)
            tid = str(item["id"])
            item["is_liked"] = tid in lk
            s = lmap.get(tid)
            if s:
                lp = s.get("local_path") or ""
                ex = bool(lp and Path(lp).is_file())
                item["is_downloaded"] = bool(s.get("is_downloaded") and ex)
                item["has_local_file"] = ex
                item["file_format"] = s.get("file_format") or ""
                item["file_size"] = s.get("file_size") or 0
                if not item.get("youtube_id") and s.get("youtube_id"):
                    item["youtube_id"] = s["youtube_id"]
            else:
                item.setdefault("is_downloaded", False)
                item.setdefault("has_local_file", False)
            res.append(item)
        return res


class MobileAppState:
    def __init__(self, files_dir: Path, static_dir: Path, bridge: Any) -> None:
        self.files_dir = files_dir
        self.static_dir = static_dir
        self.downloads_dir = files_dir / "downloads"
        self.uploads_dir = files_dir / "uploads"
        self.covers_dir = files_dir / "covers"
        self.audio_cache_dir = files_dir / "audio_cache"
        self.ytdlp_override_dir = files_dir / "yt_dlp_override"
        for d in (self.downloads_dir, self.uploads_dir, self.covers_dir, self.audio_cache_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.device_id = self._load_or_create_device_id()
        _activate_ytdlp_override(self.ytdlp_override_dir)
        self.db = MobileDB(files_dir / "dsoundpro.db")
        self.bridge = bridge
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.home_cache: dict[str, Any] = {}
        self.stream_cache: dict[str, dict[str, Any]] = {}
        self._resolve_locks: dict[str, threading.Lock] = {}
        self._resolve_locks_guard = threading.Lock()
        self._audio_cache_warming: set[str] = set()
        self._warm_lock = threading.Lock()
        self.radio_cache: dict[str, dict[str, Any]] = {}
        self.for_you_cache: dict[str, Any] = {}
        self.jobs: dict[str, dict[str, Any]] = {}

    def _load_or_create_device_id(self) -> str:
        id_file = self.files_dir / "device_id.txt"
        try:
            if id_file.is_file():
                existing = id_file.read_text(encoding="utf-8").strip()
                if len(existing) >= 16:
                    return existing
        except Exception:
            pass
        new_id = f"mob_{uuid.uuid4().hex}"
        try:
            id_file.write_text(new_id, encoding="utf-8")
        except Exception:
            pass
        return new_id

    @staticmethod
    def is_self_sync_url(base_url: str, local_port: int = 8765) -> bool:
        try:
            parsed = urlparse(base_url)
            host = (parsed.hostname or "").strip().lower()
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            if not host or host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}:
                return True
            if host == get_local_ip().lower() and port == int(local_port):
                return True
        except Exception:
            return False
        return False

    def audio_cache_path(self, tid: str, censorship_filter: bool) -> Path:
        key = hashlib.sha256(f"{tid}:{int(censorship_filter)}".encode("utf-8")).hexdigest()[:32]
        return self.audio_cache_dir / f"{key}.m4a"

    def update_ytdlp_now(self, force: bool = False) -> dict[str, Any]:
        with _YT_DLP_UPDATE_LOCK:
            yt_mod = _get_yt_dlp()
            current = str(getattr(getattr(yt_mod, "version", None), "__version__", "desconocida"))
            info = _fetch_pypi_ytdlp_wheel(self.session, timeout=10.0)
            latest = info["latest"] or current
            wheel_url = info["wheel_url"]
            expected_sha = info["sha256"].lower()
            if not force and not _is_newer_ytdlp(latest, current):
                return {
                    "updated": False,
                    "already_latest": True,
                    "current": current,
                    "latest": latest,
                    "override_active": _is_ytdlp_override_present(self.ytdlp_override_dir),
                    "message": f"yt-dlp ya está al día ({current}).",
                }
            if not wheel_url or not expected_sha:
                raise RuntimeError("No se encontró el paquete wheel oficial con SHA-256 en PyPI.")
            resp = self.session.get(wheel_url, timeout=30)
            resp.raise_for_status()
            wheel_bytes = resp.content
            if len(wheel_bytes) > _MAX_WHEEL_BYTES or len(wheel_bytes) < 100_000:
                raise RuntimeError("Tamaño de paquete yt-dlp inesperado.")
            if hashlib.sha256(wheel_bytes).hexdigest().lower() != expected_sha:
                raise RuntimeError("Fallo de verificación SHA-256 al descargar yt-dlp.")

            staging = self.files_dir / "yt_dlp_override_staging"
            backup = self.files_dir / "yt_dlp_override_bak"
            shutil.rmtree(staging, ignore_errors=True)
            shutil.rmtree(backup, ignore_errors=True)
            try:
                _safe_extract_ytdlp_wheel(wheel_bytes, staging)
                if self.ytdlp_override_dir.exists():
                    self.ytdlp_override_dir.rename(backup)
                staging.rename(self.ytdlp_override_dir)
                new_mod = _reload_ytdlp_module(self.ytdlp_override_dir, use_override=True)
                new_ver = str(getattr(getattr(new_mod, "version", None), "__version__", latest))
                shutil.rmtree(backup, ignore_errors=True)
                self.stream_cache.clear()
                return {
                    "updated": True,
                    "already_latest": False,
                    "previous": current,
                    "current": new_ver,
                    "latest": latest,
                    "override_active": True,
                    "message": f"Motor yt-dlp actualizado a {new_ver}.",
                }
            except Exception as exc:
                shutil.rmtree(staging, ignore_errors=True)
                shutil.rmtree(self.ytdlp_override_dir, ignore_errors=True)
                if backup.exists():
                    try:
                        backup.rename(self.ytdlp_override_dir)
                    except Exception:
                        shutil.rmtree(backup, ignore_errors=True)
                try:
                    _reload_ytdlp_module(self.ytdlp_override_dir, use_override=_is_ytdlp_override_present(self.ytdlp_override_dir))
                except Exception:
                    pass
                raise RuntimeError(f"Actualización revertida automáticamente: {exc}") from exc

    def rollback_ytdlp_override(self) -> dict[str, Any]:
        with _YT_DLP_UPDATE_LOCK:
            if self.ytdlp_override_dir.exists():
                shutil.rmtree(self.ytdlp_override_dir, ignore_errors=True)
            mod = _reload_ytdlp_module(self.ytdlp_override_dir, use_override=False)
            ver = str(getattr(getattr(mod, "version", None), "__version__", "desconocida"))
            self.stream_cache.clear()
            return {
                "rolled_back": True,
                "current": ver,
                "override_active": False,
                "message": f"Restaurada la versión incluida de yt-dlp ({ver}).",
            }

    def maybe_auto_update_ytdlp(self) -> None:
        try:
            st = self.db.get_settings()
            if not st.get("auto_update_ytdlp", True):
                return
            last_ts = float(st.get("ytdlp_last_check_ts", 0) or 0)
            now = time.time()
            if now - last_ts < _YTDLP_AUTO_CHECK_INTERVAL:
                return
            self.db.save_settings({"ytdlp_last_check_ts": int(now)})
            yt_mod = _get_yt_dlp()
            current = str(getattr(getattr(yt_mod, "version", None), "__version__", ""))
            info = _fetch_pypi_ytdlp_wheel(self.session, timeout=8.0)
            if _is_newer_ytdlp(info.get("latest") or "", current) and info.get("wheel_url"):
                self.update_ytdlp_now()
        except Exception:
            pass

    def audio_cache_stats(self) -> dict[str, Any]:
        self.audio_cache_dir.mkdir(parents=True, exist_ok=True)
        total, count = 0, 0
        for f in self.audio_cache_dir.iterdir():
            if f.is_file() and f.suffix == ".m4a":
                try:
                    total += f.stat().st_size
                    count += 1
                except OSError:
                    pass
        return {"count": count, "bytes": total, "mb": round(total / (1024 * 1024), 1)}

    def enforce_audio_cache_lru(self, max_mb: int) -> None:
        if max_mb <= 0:
            return
        limit_bytes = int(max_mb) * 1024 * 1024
        files = []
        total = 0
        for f in self.audio_cache_dir.iterdir():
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
        for _mt, sz, p in files:
            if total <= limit_bytes:
                break
            try:
                p.unlink(missing_ok=True)
                total -= sz
            except OSError:
                pass

    def clear_audio_cache(self) -> dict[str, Any]:
        removed = 0
        for f in self.audio_cache_dir.iterdir():
            if f.is_file() and f.suffix in (".m4a", ".part"):
                try:
                    f.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    pass
        return {"removed": removed, **self.audio_cache_stats()}

    def evict_audio_cache_for_track(self, tid: str) -> None:
        for cf in (False, True):
            p = self.audio_cache_path(tid, cf)
            try:
                p.unlink(missing_ok=True)
                p.with_suffix(".part").unlink(missing_ok=True)
            except OSError:
                pass

    def schedule_audio_cache_warm(
        self, tid: str, resolved: dict[str, Any], censorship_filter: bool, cache_limit_mb: int
    ) -> None:
        url = (resolved or {}).get("url") or ""
        if cache_limit_mb <= 0 or not url or not _is_safe_external_url(url):
            return
        cache_file = self.audio_cache_path(tid, censorship_filter)
        warm_key = f"{tid}:{int(censorship_filter)}"
        with self._warm_lock:
            if cache_file.is_file() or warm_key in self._audio_cache_warming:
                return
            self._audio_cache_warming.add(warm_key)

        def _warm() -> None:
            part_path = cache_file.with_suffix(f".warm_{uuid.uuid4().hex[:6]}.part")
            try:
                self.audio_cache_dir.mkdir(parents=True, exist_ok=True)
                hdrs = dict(resolved.get("headers") or {})
                with self.session.get(url, headers=hdrs, stream=True, timeout=45) as resp:
                    if resp.status_code >= 400:
                        return
                    expected = int(resp.headers.get("Content-Length") or 0)
                    written = 0
                    with open(part_path, "wb") as fh:
                        for chunk in resp.iter_content(chunk_size=65536):
                            if chunk:
                                fh.write(chunk)
                                written += len(chunk)
                    if written > 16384 and (expected == 0 or written >= expected):
                        if not cache_file.is_file():
                            part_path.replace(cache_file)
                            self.enforce_audio_cache_lru(cache_limit_mb)
            except Exception:
                pass
            finally:
                part_path.unlink(missing_ok=True)
                with self._warm_lock:
                    self._audio_cache_warming.discard(warm_key)

        threading.Thread(target=_warm, daemon=True).start()

    def invalidate_radio_caches(self) -> None:
        self.radio_cache.clear()
        self.for_you_cache.clear()

    def _norm_dz(self, x: dict[str, Any]) -> dict[str, Any]:
        alb = x.get("album") or {}
        art = x.get("artist") or {}
        return {
            "id": f"dz_{x['id']}",
            "title": x.get("title_short") or x.get("title") or "Sin título",
            "artist": art.get("name") or "Artista",
            "album": alb.get("title") or "Single",
            "duration": int(x.get("duration") or 0),
            "cover_url": alb.get("cover_xl") or alb.get("cover_big") or alb.get("cover_medium") or "",
            "source": "deezer",
            "youtube_id": "",
            "preview_url": x.get("preview") or "",
        }

    def get_home(self) -> dict[str, Any]:
        now = time.time()
        cached = self.home_cache.get("data")
        if not cached or now > self.home_cache.get("exp", 0):
            trending, artists = [], []
            try:
                r = self.session.get("https://api.deezer.com/chart/0", params={"limit": 24}, timeout=10)
                if r.status_code == 200:
                    data = r.json()
                    for t in (data.get("tracks") or {}).get("data") or []:
                        trending.append(self._norm_dz(t))
                    for a in ((data.get("artists") or {}).get("data") or [])[:12]:
                        artists.append({"id": str(a.get("id")), "name": a.get("name") or "", "picture_url": a.get("picture_big") or a.get("picture_medium") or ""})
            except Exception:
                pass
            cached = {"trending": trending, "top_artists": artists}
            self.home_cache = {"data": cached, "exp": now + 900}
        return {
            "recently_played": self.db.get_recent(12),
            "most_played": self.db.get_most_played(10),
            "trending": self.db.enrich(cached["trending"]),
            "top_artists": cached["top_artists"],
            "genres": GENRE_CARDS,
            "curated_mixes": CURATED_MIXES,
            "playlists": self.db.list_playlists(),
        }

    def yt_search(self, q: str, limit: int = 12) -> list[dict[str, Any]]:
        is_url = q.startswith("http://") or q.startswith("https://")
        if is_url and not _is_safe_external_url(q, allow_http=False):
            return []
        target = q if is_url else f"ytsearch{limit}:{q}"
        opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True, "noplaylist": not is_url}
        out = []
        try:
            with _get_yt_dlp().YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target, download=False)
                entries = info.get("entries") if info and "entries" in info else ([info] if info else [])
                for e in entries or []:
                    if not e or not e.get("id"):
                        continue
                    vid = str(e["id"])
                    raw = (e.get("title") or "Sin título").strip()
                    ch = (e.get("channel") or e.get("uploader") or "YouTube").replace(" - Topic", "").strip()
                    artist, title = ch, raw
                    if " - " in raw and len(raw.split(" - ", 1)[0]) < 45:
                        artist, title = [p.strip() for p in raw.split(" - ", 1)]
                    out.append({
                        "id": f"yt_{vid}",
                        "title": title,
                        "artist": artist,
                        "album": "YouTube Music",
                        "duration": int(e.get("duration") or 0),
                        "cover_url": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                        "source": "youtube",
                        "youtube_id": vid,
                        "preview_url": "",
                    })
        except Exception:
            pass
        return out

    def search(self, q: str, mode: str = "all") -> dict[str, Any]:
        q = q.strip()
        if not q:
            return {"tracks": [], "artists": [], "query": ""}
        if mode == "youtube" or q.startswith("http://") or q.startswith("https://"):
            return {"tracks": self.db.enrich(self.yt_search(q)), "artists": [], "query": q, "mode": "youtube"}
        if mode == "lyrics":
            return self._search_by_lyrics(q)
        tracks, artists = [], []
        try:
            r = self.session.get("https://api.deezer.com/search/track", params={"q": q, "limit": 24}, timeout=10)
            if r.status_code == 200:
                tracks = [self._norm_dz(x) for x in (r.json().get("data") or [])]
            ra = self.session.get("https://api.deezer.com/search/artist", params={"q": q, "limit": 6}, timeout=8)
            if ra.status_code == 200:
                for a in (ra.json().get("data") or [])[:6]:
                    artists.append({"id": str(a.get("id")), "name": a.get("name") or "", "picture_url": a.get("picture_big") or ""})
        except Exception:
            pass
        if not tracks:
            tracks = self.yt_search(q, 10)
        return {"tracks": self.db.enrich(tracks), "artists": artists, "query": q, "mode": "catalog"}

    def _search_by_lyrics(self, query: str, limit: int = 10) -> dict[str, Any]:
        try:
            r = self.session.get("https://lrclib.net/api/search", params={"q": query}, timeout=9)
            items = r.json() if r.status_code == 200 else []
        except Exception:
            items = []
        cands, seen = [], set()
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            tn, ta = str(it.get("trackName") or "").strip(), str(it.get("artistName") or "").strip()
            if not tn:
                continue
            key = f"{_norm_match_text(ta)}::{_norm_match_text(tn)}"
            if key in seen:
                continue
            seen.add(key)
            cands.append({"title": tn, "artist": ta, "album": str(it.get("albumName") or ""), "duration": int(it.get("duration") or 0)})
            if len(cands) >= limit:
                break

        def _res(c: dict[str, Any]) -> dict[str, Any]:
            q = f"{c['artist']} {c['title']}".strip()
            dz = self._dz_get("/search/track", {"q": q, "limit": 2})
            if dz and dz.get("data"):
                return self._norm_dz(dz["data"][0])
            dig = hashlib.sha1(q.encode("utf-8", errors="ignore")).hexdigest()[:12]
            return {"id": f"lrc_{dig}", "title": c["title"], "artist": c["artist"] or "Artista", "album": c["album"], "duration": c["duration"], "cover_url": "", "source": "online", "youtube_id": "", "preview_url": ""}

        with ThreadPoolExecutor(max_workers=6) as pool:
            tracks = list(pool.map(_res, cands)) if cands else []
        if not tracks:
            fb = self._dz_get("/search/track", {"q": query, "limit": 8})
            tracks = [self._norm_dz(x) for x in ((fb or {}).get("data") or [])]
        return {"tracks": self.db.enrich(tracks), "artists": [], "query": query, "mode": "lyrics"}

    def _dz_get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        try:
            r = self.session.get(f"https://api.deezer.com{path}", params=params, timeout=8)
            if r.status_code == 200:
                d = r.json()
                if isinstance(d, dict) and "error" not in d:
                    return d
        except Exception:
            pass
        return None

    def _fetch_yt_mix(self, yt_id: str, limit: int = 20) -> list[dict[str, Any]]:
        if not yt_id:
            return []
        url = f"https://www.youtube.com/watch?v={yt_id}&list=RD{yt_id}"
        opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True, "playlistend": limit}
        out: list[dict[str, Any]] = []
        try:
            with _get_yt_dlp().YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                for e in (info or {}).get("entries") or []:
                    if not e or not e.get("id"):
                        continue
                    vid = str(e["id"])
                    if vid == yt_id:
                        continue
                    dur = int(e.get("duration") or 0)
                    if dur > 0 and (dur < 45 or dur > 720):
                        continue
                    raw = (e.get("title") or "Sin título").strip()
                    ch = (e.get("channel") or e.get("uploader") or "YouTube").replace(" - Topic", "").strip()
                    artist, title = ch, raw
                    if " - " in raw and len(raw.split(" - ", 1)[0]) < 45:
                        artist, title = [p.strip() for p in raw.split(" - ", 1)]
                    out.append({
                        "id": f"yt_{vid}",
                        "title": title,
                        "artist": artist,
                        "album": "YouTube Mix",
                        "duration": dur,
                        "cover_url": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                        "source": "youtube",
                        "youtube_id": vid,
                        "preview_url": "",
                    })
        except Exception:
            pass
        return out

    def _gather_radio_pool(self, seed: dict[str, Any]) -> list[dict[str, Any]]:
        seed_id = str(seed.get("id") or "")
        ck = seed_id or _canonical_track_key(seed.get("artist", ""), seed.get("title", ""))
        now = time.time()
        cached = self.radio_cache.get(ck)
        if cached and now < cached.get("exp", 0):
            return cached["candidates"]

        yt_id = (seed.get("youtube_id") or "").strip()
        if not yt_id and seed_id.startswith("yt_"):
            yt_id = seed_id[3:]
        if not yt_id:
            saved = self.db.get_track(seed_id)
            if saved and saved.get("youtube_id"):
                yt_id = str(saved["youtube_id"]).strip()

        def _resolve_dz() -> dict[str, Any] | None:
            dz_tid = seed_id[3:] if seed_id.startswith("dz_") else ""
            if not dz_tid:
                artist = (seed.get("artist") or "").strip()
                title = _PAREN_RE.sub("", seed.get("title") or "").strip()
                q = f"{artist} {title}".strip()
                if not q:
                    return None
                res = self._dz_get("/search/track", {"q": q, "limit": 5})
                items = (res or {}).get("data") or []
                if not items:
                    return None
                sak = _norm_artist_key(artist)
                chosen = next((it for it in items if sak and _norm_artist_key((it.get("artist") or {}).get("name") or "") == sak), items[0])
                dz_tid = str(chosen.get("id") or "")
            if not dz_tid:
                return None
            detail = self._dz_get(f"/track/{dz_tid}")
            if not detail or not (detail.get("artist") or {}).get("id"):
                return None
            aid = str(detail["artist"]["id"])
            collabs = [str(c.get("id")) for c in (detail.get("contributors") or []) if c.get("id") and str(c["id"]) != aid]
            return {"artist_id": aid, "contributors": collabs[:2]}

        candidates: list[dict[str, Any]] = []
        want_yt = bool(yt_id) and (seed.get("source") == "youtube" or seed_id.startswith("yt_") or seed.get("source") == "local")

        with ThreadPoolExecutor(max_workers=6) as ex:
            f_dz = ex.submit(_resolve_dz)
            f_yt = ex.submit(self._fetch_yt_mix, yt_id, 20) if want_yt else None
            dz_seed = f_dz.result()
            yt_tracks = f_yt.result() if f_yt else []

            for idx, tr in enumerate(yt_tracks):
                candidates.append({"track": tr, "signal": "yt_mix", "signal_rank": idx, "dz_rank": 0})

            if dz_seed and dz_seed.get("artist_id"):
                aid = dz_seed["artist_id"]
                f_rad = ex.submit(self._dz_get, f"/artist/{aid}/radio", {"limit": 25})
                f_rel = ex.submit(self._dz_get, f"/artist/{aid}/related", {"limit": 10})
                f_top = ex.submit(self._dz_get, f"/artist/{aid}/top", {"limit": 10})
                f_cols = [ex.submit(self._dz_get, f"/artist/{cid}/top", {"limit": 6}) for cid in dz_seed.get("contributors") or []]

                for idx, it in enumerate((f_rad.result() or {}).get("data") or []):
                    candidates.append({"track": self._norm_dz(it), "signal": "dz_radio", "signal_rank": idx, "dz_rank": int(it.get("rank") or 0)})
                for idx, it in enumerate((f_top.result() or {}).get("data") or []):
                    candidates.append({"track": self._norm_dz(it), "signal": "same_artist", "signal_rank": idx, "dz_rank": int(it.get("rank") or 0)})
                for fc in f_cols:
                    for idx, it in enumerate((fc.result() or {}).get("data") or []):
                        candidates.append({"track": self._norm_dz(it), "signal": "collab", "signal_rank": idx, "dz_rank": int(it.get("rank") or 0)})

                rel_artists = ((f_rel.result() or {}).get("data") or [])[:6]
                f_rtops = [(r_idx, ex.submit(self._dz_get, f"/artist/{ra['id']}/top", {"limit": 5})) for r_idx, ra in enumerate(rel_artists) if ra.get("id")]
                for r_idx, fut in f_rtops:
                    for t_idx, it in enumerate((fut.result() or {}).get("data") or []):
                        candidates.append({
                            "track": self._norm_dz(it),
                            "signal": "related_artist",
                            "signal_rank": r_idx * 5 + t_idx,
                            "rel_artist_rank": r_idx,
                            "dz_rank": int(it.get("rank") or 0),
                        })

        if len(candidates) < 12:
            if not yt_id:
                found = self.yt_search(f"{seed.get('artist', '')} {seed.get('title', '')}".strip(), 1)
                if found and found[0].get("youtube_id"):
                    yt_id = found[0]["youtube_id"]
            if yt_id and not want_yt:
                for idx, tr in enumerate(self._fetch_yt_mix(yt_id, 20)):
                    candidates.append({"track": tr, "signal": "yt_mix", "signal_rank": idx, "dz_rank": 0})

        if len(candidates) < 5:
            for idx, tr in enumerate(self.db.get_downloads()[:20]):
                candidates.append({"track": tr, "signal": "local_library", "signal_rank": idx, "dz_rank": 0})

        self.radio_cache[ck] = {"candidates": candidates, "exp": now + 900}
        if len(self.radio_cache) > 30:
            oldest = sorted(self.radio_cache.items(), key=lambda kv: kv[1].get("exp", 0))[0][0]
            self.radio_cache.pop(oldest, None)
        return candidates

    def generate_radio(
        self,
        seed: dict[str, Any],
        exclude_ids: list[str] | None = None,
        exclude_keys: list[str] | None = None,
        mode: str = "mix",
        limit: int = 18,
    ) -> dict[str, Any]:
        mode = mode if mode in ("mix", "discover", "artist") else "mix"
        limit = max(5, min(30, int(limit or 18)))
        raw = self._gather_radio_pool(seed)

        seed_id = str(seed.get("id") or "")
        seed_ak = _norm_artist_key(seed.get("artist") or "")
        seed_ck = _canonical_track_key(seed.get("artist") or "", seed.get("title") or "")
        ex_ids = {str(x) for x in (exclude_ids or []) if x}
        ex_keys = {str(x) for x in (exclude_keys or []) if x}
        taste = self.db.get_taste_profile()
        liked_artists: set[str] = taste["liked_artists"]
        artist_scores: dict[str, float] = taste.get("artist_scores") or {}
        disliked_ids: set[str] = taste.get("disliked_track_ids") or set()
        recent_ids: set[str] = taste["recent_track_ids"]

        merged: dict[str, dict[str, Any]] = {}
        for entry in raw:
            tr = entry["track"]
            tid = str(tr.get("id") or "")
            if not tid or tid == seed_id or tid in ex_ids:
                continue
            ck = _canonical_track_key(tr.get("artist") or "", tr.get("title") or "")
            if not ck or ck == "::" or ck == seed_ck or ck in ex_keys:
                continue
            cur = merged.get(ck)
            if cur is None:
                merged[ck] = {
                    "track": dict(tr),
                    "artist_key": _norm_artist_key(tr.get("artist") or ""),
                    "signals": {entry["signal"]},
                    "best_signal_rank": int(entry.get("signal_rank", 10)),
                    "rel_artist_rank": int(entry.get("rel_artist_rank", 5)),
                    "dz_rank": int(entry.get("dz_rank", 0)),
                }
            else:
                cur["signals"].add(entry["signal"])
                cur["best_signal_rank"] = min(cur["best_signal_rank"], int(entry.get("signal_rank", 10)))
                cur["dz_rank"] = max(cur["dz_rank"], int(entry.get("dz_rank", 0)))
                if cur["track"].get("source") == "youtube" and tr.get("source") == "deezer":
                    ytid = cur["track"].get("youtube_id") or ""
                    cur["track"] = dict(tr)
                    if ytid:
                        cur["track"]["youtube_id"] = ytid

        scored: list[dict[str, Any]] = []
        for item in merged.values():
            sigs = item["signals"]
            same = bool(seed_ak and item["artist_key"] == seed_ak)
            base = 0.0
            if mode == "mix":
                if "yt_mix" in sigs: base = max(base, 1.15 - min(0.25, item["best_signal_rank"] * 0.012))
                if "collab" in sigs: base = max(base, 1.12)
                if "dz_radio" in sigs: base = max(base, 1.05 - min(0.20, item["best_signal_rank"] * 0.008))
                if "related_artist" in sigs: base = max(base, 0.98 * max(0.68, 1.0 - item["rel_artist_rank"] * 0.05))
                if "same_artist" in sigs: base = max(base, 0.84)
                if base == 0.0: base = 0.55
            elif mode == "discover":
                if same:
                    base = -0.80
                else:
                    if "related_artist" in sigs: base = max(base, 1.25 * max(0.72, 1.0 - item["rel_artist_rank"] * 0.04))
                    if "dz_radio" in sigs: base = max(base, 1.18)
                    if "collab" in sigs: base = max(base, 1.12)
                    if "yt_mix" in sigs: base = max(base, 1.05)
                    if base == 0.0: base = 0.60
            else:
                if same or "same_artist" in sigs: base = 1.45 - min(0.25, item["best_signal_rank"] * 0.02)
                elif "collab" in sigs: base = 1.25
                elif "dz_radio" in sigs: base = 0.72
                elif "related_artist" in sigs: base = 0.65
                else: base = 0.55

            consensus = min(0.55, max(0, len(sigs) - 1) * 0.30)
            pop = min(0.18, item["dz_rank"] / 4_000_000.0) if item["dz_rank"] > 0 else 0.0
            ak = item["artist_key"]
            if ak and ak in artist_scores:
                ra = float(artist_scores[ak])
                taste_b = (0.42 if ra >= 0 else 0.55) * math.tanh(ra / 4.5)
            elif ak and ak in liked_artists:
                taste_b = 0.20
            else:
                taste_b = 0.0
            tid_s = str(item["track"]["id"])
            dis_p = -1.10 if tid_s in disliked_ids else 0.0
            rec_p = -0.45 if tid_s in recent_ids else 0.0
            item["base_score"] = base + consensus + pop + taste_b + dis_p + rec_p + random.uniform(0.0, 0.16)
            item["same"] = same
            scored.append(item)

        max_per = 1 if mode == "discover" else (8 if mode == "artist" else 2)
        max_seed = 0 if mode == "discover" else (10 if mode == "artist" else 2)
        selected: list[dict[str, Any]] = []
        remaining = list(scored)
        counts: dict[str, int] = {}
        recent_aks: list[str] = []

        for pos in range(limit):
            if not remaining:
                break
            best_i = -1
            for strict in (True, False):
                best_i = -1
                best_val = -1e9
                for i, c in enumerate(remaining):
                    ak = c["artist_key"]
                    cnt = counts.get(ak, 0)
                    cap = max_seed if c["same"] else max_per
                    if strict and ak and cnt >= cap:
                        continue
                    eff = c["base_score"]
                    if pos == 0 and mode in ("mix", "discover") and c["same"]:
                        eff -= 0.85
                    if ak and recent_aks and recent_aks[-1] == ak:
                        eff -= 0.20 if mode == "artist" else 1.20
                    elif ak and ak in recent_aks[-2:]:
                        eff -= 0.10 if mode == "artist" else 0.45
                    if ak and cnt > 0 and mode != "artist":
                        eff -= cnt * 0.25
                    if eff > best_val:
                        best_val = eff
                        best_i = i
                if best_i >= 0:
                    break
            if best_i < 0:
                break
            ch = remaining.pop(best_i)
            selected.append(ch["track"])
            ak = ch["artist_key"]
            if ak:
                counts[ak] = counts.get(ak, 0) + 1
                recent_aks.append(ak)

        seed_title = seed.get("title") or "tu selección"
        seed_artist = seed.get("artist") or ""
        reason = f"Basado en {seed_artist} • {seed_title}" if seed_artist else f"Basado en {seed_title}"
        return {"seed": seed, "mode": mode, "reason": reason, "tracks": self.db.enrich(selected)}

    def generate_for_you(
        self,
        limit: int = 12,
        refresh: bool = False,
        exclude_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        now = time.time()
        pid = self.db.active_profile_id
        cached = self.for_you_cache.get(pid)
        if not refresh and cached and now < cached.get("exp", 0):
            return {"tracks": self.db.enrich(cached["tracks"]), "subtitle": cached["subtitle"], "based_on": cached["based_on"]}
        taste = self.db.get_taste_profile()
        top_artists = list(taste.get("top_artists") or [])
        likes_pool = list(self.db.get_likes()[:20])
        recent_pool = list(self.db.get_recent(20))
        if refresh:
            random.shuffle(likes_pool)
            random.shuffle(recent_pool)
            top_win = top_artists[:10]
            random.shuffle(top_win)
            top_artists = top_win + top_artists[10:]

        seed_artists = [a["artist_name"] for a in top_artists[:3]]
        seeds: list[dict[str, Any]] = []
        seen: set[str] = set()
        for tr in likes_pool + recent_pool:
            ak = _norm_artist_key(tr.get("artist") or "")
            if ak and ak not in seen:
                seen.add(ak)
                seeds.append(tr)
                if len(seeds) >= 3:
                    break
        for nm in seed_artists:
            ak = _norm_artist_key(nm)
            if ak and ak not in seen and len(seeds) < 3:
                seen.add(ak)
                seeds.append({"id": f"seed_{ak}", "title": nm, "artist": nm, "source": "online"})
        if not seeds:
            return {"tracks": [], "subtitle": "", "based_on": []}
        excl = list(exclude_ids or set())
        mode = "discover" if refresh and len(seeds) > 1 else "mix"
        res = self.generate_radio(seeds[0], mode=mode, exclude_ids=excl, limit=limit)
        tracks = list(res.get("tracks") or [])
        if refresh and len(tracks) < min(limit, 6) and len(seeds) > 1:
            res2 = self.generate_radio(seeds[1], mode="mix", exclude_ids=excl + [t["id"] for t in tracks], limit=limit - len(tracks))
            tracks.extend(res2.get("tracks") or [])
        if refresh and len(tracks) < min(limit, 4):
            res3 = self.generate_radio(seeds[0], mode="mix", exclude_ids=[t["id"] for t in tracks], limit=limit - len(tracks))
            tracks.extend(res3.get("tracks") or [])
        based = [s.get("artist", "") for s in seeds[:3] if s.get("artist")] or seed_artists[:3]
        sub = f"Porque escuchas {', '.join(based[:3])}" if based else "Selección personalizada según tu historial"
        self.for_you_cache[pid] = {"tracks": tracks, "subtitle": sub, "based_on": based, "exp": now + 600}
        return {"tracks": tracks, "subtitle": sub, "based_on": based}

    def invalidate_stream_cache(self, tid: str) -> None:
        key_base = str(tid or "")
        for k in (key_base, f"{key_base}:0", f"{key_base}:1"):
            self.stream_cache.pop(k, None)

    def resolve_stream(self, track: dict[str, Any]) -> dict[str, Any]:
        tid = str(track["id"])
        censorship_filter = bool(self.db.get_settings().get("censorship_filter", False))
        cache_key = f"{tid}:{int(censorship_filter)}"
        cached = self.stream_cache.get(cache_key)
        if cached and time.time() < cached["exp"]:
            return cached
        with self._resolve_locks_guard:
            lock = self._resolve_locks.get(cache_key)
            if lock is None:
                lock = threading.Lock()
                self._resolve_locks[cache_key] = lock
        with lock:
            cached = self.stream_cache.get(cache_key)
            if cached and time.time() < cached["exp"]:
                return cached
            return self._resolve_stream_locked(track, tid, censorship_filter, cache_key)

    def _resolve_stream_locked(
        self, track: dict[str, Any], tid: str, censorship_filter: bool, cache_key: str
    ) -> dict[str, Any]:
        pinned = self.db.get_pinned_source(tid)
        is_pinned = bool(pinned and pinned.get("youtube_id"))
        ytid = (pinned["youtube_id"] if is_pinned else (track.get("youtube_id") or "")).strip()
        if not ytid and tid.startswith("yt_"):
            ytid = tid[3:]
        if not ytid:
            ytid = _find_best_yt_id(track, censorship_filter=censorship_filter)
        fallback_suffix = "clean official audio" if censorship_filter else "official audio"
        target = f"https://www.youtube.com/watch?v={ytid}" if ytid else f"ytsearch1:{track.get('artist', '')} - {track.get('title', '')} {fallback_suffix}"
        opts = {"format": "bestaudio[ext=m4a]/bestaudio/best", "quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True, "geo_bypass": True}
        try:
            with _get_yt_dlp().YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target, download=False)
                if info and "entries" in info:
                    entries = [e for e in (info.get("entries") or []) if e]
                    info = entries[0] if entries else None
                if not info:
                    raise RuntimeError("Sin fuente de audio")
                if not is_pinned and ytid and _is_yt_mismatched(str(info.get("title") or ""), int(info.get("duration") or 0), track, censorship_filter=censorship_filter):
                    better_id = _find_best_yt_id(track, censorship_filter=censorship_filter)
                    if better_id and better_id != ytid:
                        info2 = ydl.extract_info(f"https://www.youtube.com/watch?v={better_id}", download=False)
                        if info2:
                            info = info2
                url = info.get("url")
                ext = (info.get("ext") or "m4a").lower()
                if not url:
                    fmts = [f for f in (info.get("formats") or []) if f.get("url") and f.get("acodec") != "none"]
                    url = fmts[-1]["url"]
                    ext = (fmts[-1].get("ext") or "m4a").lower()
                mime = {"m4a": "audio/mp4", "mp4": "audio/mp4", "webm": "audio/webm", "mp3": "audio/mpeg"}.get(ext, "audio/mp4")
                if info.get("id"):
                    self.db.set_youtube_id(tid, str(info["id"]), int(info.get("duration") or 0))
                res = {"url": url, "mime": mime, "headers": info.get("http_headers") or {"User-Agent": USER_AGENT}, "exp": time.time() + 5400}
                self.stream_cache[cache_key] = res
                return res
        except Exception as exc:
            if track.get("preview_url") and _is_safe_external_url(track["preview_url"]):
                return {"url": track["preview_url"], "mime": "audio/mpeg", "headers": {"User-Agent": USER_AGENT}, "exp": time.time() + 600}
            raise RuntimeError(str(exc)) from exc

    def get_artist_detail(self, artist_id: str = "", name: str = "") -> dict[str, Any]:
        aid = (artist_id or "").strip()
        if not aid and (name or "").strip():
            sr = self._dz_get("/search/artist", {"q": name.strip(), "limit": 3})
            items = (sr or {}).get("data") or []
            if items:
                aid = str(items[0].get("id") or "")
        if not aid:
            return {"artist": {"id": "", "name": name.strip() or "Artista", "picture_url": "", "fans": 0}, "top_tracks": [], "albums": [], "related_artists": []}
        with ThreadPoolExecutor(max_workers=4) as ex:
            fi = ex.submit(self._dz_get, f"/artist/{aid}")
            ft = ex.submit(self._dz_get, f"/artist/{aid}/top", {"limit": 15})
            fa = ex.submit(self._dz_get, f"/artist/{aid}/albums", {"limit": 12})
            fr = ex.submit(self._dz_get, f"/artist/{aid}/related", {"limit": 8})
            info_d, top_d, alb_d, rel_d = fi.result(), ft.result(), fa.result(), fr.result()
        artist_obj = {
            "id": aid,
            "name": (info_d or {}).get("name") or name or "Artista",
            "picture_url": (info_d or {}).get("picture_xl") or (info_d or {}).get("picture_big") or (info_d or {}).get("picture_medium") or "",
            "fans": int((info_d or {}).get("nb_fan") or 0),
        }
        top_tracks = [self._norm_dz(t) for t in (top_d or {}).get("data") or []]
        albums = [{"id": str(al["id"]), "title": al.get("title") or "Álbum", "cover_url": al.get("cover_xl") or al.get("cover_big") or al.get("cover_medium") or "", "release_date": al.get("release_date") or "", "record_type": al.get("record_type") or "album"} for al in (alb_d or {}).get("data") or [] if al.get("id")]
        rel = [{"id": str(ra["id"]), "name": ra.get("name") or "", "picture_url": ra.get("picture_big") or ra.get("picture_medium") or "", "fans": int(ra.get("nb_fan") or 0)} for ra in (rel_d or {}).get("data") or [] if ra.get("id")]
        return {"artist": artist_obj, "top_tracks": self.db.enrich(top_tracks), "albums": albums, "related_artists": rel}

    def get_album_detail(self, album_id: str) -> dict[str, Any] | None:
        aid = (album_id or "").strip()
        data = self._dz_get(f"/album/{aid}") if aid else None
        if not data or not data.get("id"):
            return None
        title = data.get("title") or "Álbum"
        cover = data.get("cover_xl") or data.get("cover_big") or data.get("cover_medium") or ""
        alb_art = (data.get("artist") or {}).get("name") or "Artista"
        alb_art_id = str((data.get("artist") or {}).get("id") or "")
        tracks = []
        for t in (data.get("tracks") or {}).get("data") or []:
            nt = self._norm_dz(t)
            if not nt.get("cover_url"): nt["cover_url"] = cover
            if not nt.get("album") or nt["album"] == "Single": nt["album"] = title
            tracks.append(nt)
        return {"album": {"id": str(data["id"]), "title": title, "artist": alb_art, "artist_id": alb_art_id, "cover_url": cover, "release_date": data.get("release_date") or "", "nb_tracks": int(data.get("nb_tracks") or len(tracks))}, "tracks": self.db.enrich(tracks)}

    def extract_youtube_playlist(self, url: str, limit: int = 300) -> dict[str, Any]:
        clean = (url or "").strip()
        if not _is_safe_youtube_url(clean):
            raise ValueError("URL inválida. Usa un enlace de YouTube o YouTube Music.")
        opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True, "noplaylist": False, "playlistend": limit}
        with _get_yt_dlp().YoutubeDL(opts) as ydl:
            info = ydl.extract_info(clean, download=False)
            if not info:
                raise RuntimeError("No se pudo leer la playlist.")
            entries = info.get("entries") if "entries" in info else [info]
            tracks = []
            for e in entries or []:
                if not e or not e.get("id"):
                    continue
                vid = str(e["id"])
                raw = (e.get("title") or "Sin título").strip()
                ch = (e.get("channel") or e.get("uploader") or "YouTube").replace(" - Topic", "").strip()
                artist, title = ch, raw
                if " - " in raw and len(raw.split(" - ", 1)[0]) < 45:
                    artist, title = [p.strip() for p in raw.split(" - ", 1)]
                tracks.append({"id": f"yt_{vid}", "title": title, "artist": artist, "album": info.get("title") or "YouTube Playlist", "duration": int(e.get("duration") or 0), "cover_url": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg", "source": "youtube", "youtube_id": vid, "preview_url": ""})
            return {"title": (info.get("title") or "Playlist de YouTube").strip()[:90], "source": "YouTube", "tracks": tracks}

    def extract_playlist_from_url(self, url: str, limit: int = 300) -> dict[str, Any]:
        raw = (url or "").strip()
        limit = max(1, min(int(limit or 300), 300))
        parsed = urlparse(raw)
        host = (parsed.hostname or "").strip().lower()
        if parsed.scheme.lower() != "https":
            raise ValueError("Usa una URL HTTPS válida de YouTube, Spotify o Deezer.")

        if host in {"deezer.com", "www.deezer.com", "deezer.page.link"}:
            resolved_url = raw
            if host == "deezer.page.link":
                try:
                    r = self.session.get(raw, allow_redirects=True, timeout=10)
                    resolved_url = str(r.url)
                except Exception:
                    pass
            m_pl = re.search(r"/playlist/(\d+)", resolved_url)
            m_al = re.search(r"/album/(\d+)", resolved_url)
            if m_pl:
                pl_id = m_pl.group(1)
                d = self._dz_get(f"/playlist/{pl_id}")
                if not d or d.get("error"):
                    raise RuntimeError("No se pudo leer esa playlist pública de Deezer.")
                items: list[dict[str, Any]] = []
                offset = 0
                while len(items) < limit:
                    page = self._dz_get(
                        f"/playlist/{pl_id}/tracks",
                        {"index": offset, "limit": min(100, limit - len(items))},
                    )
                    batch = (page or {}).get("data") or []
                    if not batch:
                        break
                    items.extend(x for x in batch if isinstance(x, dict))
                    offset += len(batch)
                    if len(batch) < 100 or not (page or {}).get("next"):
                        break
                if not items:
                    items = [x for x in ((d.get("tracks") or {}).get("data") or []) if isinstance(x, dict)]
                return {"title": str(d.get("title") or "Playlist de Deezer"), "source": "Deezer", "tracks": [self._norm_dz(x) for x in items[:limit]]}
            if m_al:
                d = self._dz_get(f"/album/{m_al.group(1)}")
                if not d or d.get("error"):
                    raise RuntimeError("No se pudo leer ese álbum de Deezer.")
                items = ((d.get("tracks") or {}).get("data") or [])[:limit]
                cov = d.get("cover_xl") or d.get("cover_big") or ""
                alb_title = str(d.get("title") or "Álbum de Deezer")
                out = []
                for x in items:
                    if not isinstance(x, dict):
                        continue
                    nt = self._norm_dz(x)
                    if not nt.get("cover_url"):
                        nt["cover_url"] = cov
                    if not nt.get("album"):
                        nt["album"] = alb_title
                    out.append(nt)
                return {"title": alb_title, "source": "Deezer", "tracks": out}
            raise RuntimeError("Enlace de Deezer no reconocido.")

        if host in {"open.spotify.com", "play.spotify.com"}:
            m_sp = re.search(r"/(playlist|album)/([A-Za-z0-9]+)", raw)
            if not m_sp:
                raise RuntimeError("Usa un enlace público de playlist o álbum de Spotify.")
            kind, sp_id = m_sp.group(1), m_sp.group(2)
            resp = self.session.get(
                f"https://open.spotify.com/embed/{kind}/{sp_id}",
                headers={"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"},
                timeout=15,
            )
            if resp.status_code != 200:
                raise RuntimeError("Spotify no devolvió la playlist (verifica que sea pública).")
            m_nd = re.search(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
            if not m_nd:
                raise RuntimeError("No se pudieron leer las pistas desde Spotify.")
            payload = json.loads(m_nd.group(1))
            state_obj = ((payload.get("props") or {}).get("pageProps") or {}).get("state") or {}
            entity = ((state_obj.get("data") or {}).get("entity")) or {}
            pl_title = str(entity.get("name") or entity.get("title") or f"Spotify {kind.title()}")
            cover_sources = ((entity.get("coverArt") or {}).get("sources")) or []
            pl_cover = str(cover_sources[0].get("url") or "") if cover_sources and isinstance(cover_sources[0], dict) else ""

            raw_items: list[dict[str, Any]] = []
            for it in (entity.get("trackList") or [])[:limit]:
                if not isinstance(it, dict):
                    continue
                t_name = re.sub(r"\s+", " ", str(it.get("title") or "")).strip()
                t_art = re.sub(r"\s+", " ", str(it.get("subtitle") or "")).strip()
                uri = str(it.get("uri") or "")
                m_tid = re.search(r"track[:/]([A-Za-z0-9]+)", uri)
                sp_tid = m_tid.group(1) if m_tid else ""
                if t_name:
                    raw_items.append({
                        "title": t_name,
                        "artist": t_art,
                        "duration": int((it.get("duration") or 0) // 1000),
                        "cover_url": pl_cover if kind == "album" else "",
                        "spotify_track_id": sp_tid,
                    })

            if kind == "playlist" and len(raw_items) >= 100 and len(raw_items) < limit:
                tok = (((state_obj.get("settings") or {}).get("session")) or {}).get("accessToken")
                if tok:
                    offset = len(raw_items)
                    while len(raw_items) < limit:
                        try:
                            r_more = self.session.get(
                                f"https://api.spotify.com/v1/playlists/{sp_id}/tracks",
                                params={
                                    "offset": offset,
                                    "limit": min(100, limit - len(raw_items)),
                                    "fields": "items(track(id,name,duration_ms,artists(name),album(images)))",
                                },
                                headers={"Authorization": f"Bearer {tok}"},
                                timeout=8,
                            )
                            if r_more.status_code != 200:
                                break
                            batch = (r_more.json() or {}).get("items") or []
                            if not batch:
                                break
                            for row in batch:
                                tr = (row or {}).get("track") or {}
                                tn = re.sub(r"\s+", " ", str(tr.get("name") or "")).strip()
                                if not tn:
                                    continue
                                arts = ", ".join(
                                    str(a.get("name") or "").strip()
                                    for a in (tr.get("artists") or [])
                                    if isinstance(a, dict) and a.get("name")
                                )
                                imgs = ((tr.get("album") or {}).get("images")) or []
                                cov = str(imgs[0].get("url") or "") if imgs and isinstance(imgs[0], dict) else ""
                                raw_items.append({
                                    "title": tn,
                                    "artist": arts,
                                    "duration": int((tr.get("duration_ms") or 0) // 1000),
                                    "cover_url": cov,
                                    "spotify_track_id": str(tr.get("id") or ""),
                                })
                            offset += len(batch)
                            if len(batch) < 100:
                                break
                        except Exception:
                            break

            if not raw_items:
                raise RuntimeError("La playlist de Spotify está vacía o es privada.")

            def _match_one(item: dict[str, Any]) -> dict[str, Any]:
                return self._match_imported_track(
                    title=item["title"],
                    artist=item["artist"],
                    album=pl_title,
                    duration=int(item.get("duration") or 0),
                    fallback_cover=item.get("cover_url") or (pl_cover if kind == "album" else ""),
                    spotify_track_id=item.get("spotify_track_id") or "",
                    id_prefix="sp",
                )

            with ThreadPoolExecutor(max_workers=4) as pool:
                tracks = list(pool.map(_match_one, raw_items[:limit]))
            return {"title": pl_title, "source": "Spotify", "tracks": tracks}

        return self.extract_youtube_playlist(raw, limit=limit)

    def find_track_versions(self, track: dict[str, Any], limit: int = 14) -> dict[str, Any]:
        artist = (track.get("artist") or "").strip()
        title = (track.get("title") or "").strip()
        expected_dur = int(track.get("duration") or 0)
        clean_title = _PAREN_RE.sub("", title).strip() or title
        censorship_filter = bool(self.db.get_settings().get("censorship_filter", False))
        track_id = str(track.get("id") or "")
        pinned = self.db.get_pinned_source(track_id) if track_id else None
        saved_db = self.db.get_track(track_id) if track_id else None
        active_yt = (
            (pinned or {}).get("youtube_id")
            or (saved_db or {}).get("youtube_id")
            or track.get("youtube_id")
            or (track_id[3:] if track_id.startswith("yt_") else "")
        )
        flat_opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}
        seen: set[str] = set()
        items: list[dict[str, Any]] = []
        queries = [
            (f'{artist} "{clean_title}" official audio', 6),
            (f"{artist} - {clean_title}", 6),
            (f"{artist} {clean_title} acoustic OR live OR remix", 5),
        ]
        with _get_yt_dlp().YoutubeDL(flat_opts) as ydl:
            for q, cnt in queries:
                try:
                    info = ydl.extract_info(f"ytsearch{cnt}:{q.strip()}", download=False)
                    for e in (info or {}).get("entries") or []:
                        if not e or not e.get("id"):
                            continue
                        vid = str(e["id"])
                        if vid in seen:
                            continue
                        dur = int(e.get("duration") or 0)
                        if dur > 0 and (dur < 30 or dur > 1200):
                            continue
                        seen.add(vid)
                        ctitle = str(e.get("title") or "Sin título").strip()
                        cchan = str(e.get("channel") or e.get("uploader") or "YouTube").strip()
                        sc = _score_yt_candidate(e, title, artist, expected_dur, censorship_filter=censorship_filter)
                        items.append({
                            "youtube_id": vid,
                            "title": ctitle,
                            "channel": cchan,
                            "duration": dur,
                            "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                            "badge": _classify_yt_version(ctitle, cchan),
                            "score": sc,
                            "is_active": vid == active_yt,
                        })
                except Exception:
                    pass
        items.sort(key=lambda x: (1 if x["is_active"] else 0, x["score"]), reverse=True)
        return {
            "track_id": track_id,
            "active_youtube_id": active_yt,
            "is_pinned": bool(pinned),
            "versions": items[:limit],
        }

    def extract_playlist_from_csv(
        self, content: str, fallback_title: str = "Playlist CSV", limit: int = 300
    ) -> dict[str, Any]:
        text = (content or "").lstrip("\ufeff").strip()
        if not text:
            raise ValueError("El archivo o texto está vacío.")
        limit = max(1, min(int(limit or 300), 300))
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if not lines:
            raise ValueError("No se encontraron canciones en el contenido.")

        raw_items: list[dict[str, Any]] = []
        first_line = lines[0]
        delim = ","
        for cand_d in (",", ";", "\t"):
            if first_line.count(cand_d) > first_line.count(delim):
                delim = cand_d

        def _norm_col(name: str) -> str:
            return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()

        title_keys = {"track name", "title", "titulo", "cancion", "song", "song name", "name", "track"}
        artist_keys = {"artist name s", "artist name", "artists", "artist", "artista", "artistas", "channel"}
        album_keys = {"album name", "album"}
        dur_ms_keys = {"duration ms", "track duration ms"}
        dur_s_keys = {"duration", "duracion", "length"}

        parsed_as_csv = False
        if delim in first_line:
            try:
                reader = csv.DictReader(io.StringIO(text), delimiter=delim)
                fieldnames = reader.fieldnames or []
                col_map = {_norm_col(f): f for f in fieldnames if f}
                t_col = next((col_map[k] for k in title_keys if k in col_map), None)
                a_col = next((col_map[k] for k in artist_keys if k in col_map), None)
                al_col = next((col_map[k] for k in album_keys if k in col_map), None)
                dms_col = next((col_map[k] for k in dur_ms_keys if k in col_map), None)
                ds_col = next((col_map[k] for k in dur_s_keys if k in col_map), None)
                if t_col:
                    parsed_as_csv = True
                    for row in reader:
                        if len(raw_items) >= limit:
                            break
                        tn = re.sub(r"\s+", " ", str(row.get(t_col) or "")).strip()
                        if not tn:
                            continue
                        ta = re.sub(r"\s+", " ", str(row.get(a_col) or "")).strip().replace(";", ", ") if a_col else ""
                        al = re.sub(r"\s+", " ", str(row.get(al_col) or "")).strip() if al_col else ""
                        dur = 0
                        if dms_col and row.get(dms_col):
                            try:
                                dur = int(float(str(row[dms_col]).strip()) // 1000)
                            except Exception:
                                dur = 0
                        elif ds_col and row.get(ds_col):
                            raw_d = str(row[ds_col]).strip()
                            if ":" in raw_d:
                                parts = raw_d.split(":")
                                try:
                                    dur = int(parts[0]) * 60 + int(parts[1])
                                except Exception:
                                    dur = 0
                            else:
                                try:
                                    dv = int(float(raw_d))
                                    dur = dv // 1000 if dv > 3600 else dv
                                except Exception:
                                    dur = 0
                        raw_items.append({"title": tn, "artist": ta, "album": al, "duration": dur})
            except Exception:
                parsed_as_csv = False

        if not parsed_as_csv:
            for ln in lines[:limit]:
                clean = re.sub(r"^\s*\d+[\.\)\-]\s*", "", ln).strip()
                if not clean:
                    continue
                if " - " in clean:
                    art, tit = [p.strip() for p in clean.split(" - ", 1)]
                    raw_items.append({"title": tit, "artist": art, "album": "", "duration": 0})
                elif " — " in clean:
                    art, tit = [p.strip() for p in clean.split(" — ", 1)]
                    raw_items.append({"title": tit, "artist": art, "album": "", "duration": 0})
                else:
                    raw_items.append({"title": clean, "artist": "", "album": "", "duration": 0})

        if not raw_items:
            raise ValueError("No se reconocieron canciones válidas en el CSV/texto.")

        def _match_one(item: dict[str, Any]) -> dict[str, Any]:
            return self._match_imported_track(
                title=item["title"],
                artist=item["artist"],
                album=item.get("album") or fallback_title,
                duration=int(item.get("duration") or 0),
                fallback_cover="",
                spotify_track_id="",
                id_prefix="csv",
            )

        with ThreadPoolExecutor(max_workers=4) as pool:
            tracks = list(pool.map(_match_one, raw_items[:limit]))
        return {"title": fallback_title, "source": "CSV", "tracks": tracks}

    @staticmethod
    def _score_catalog_match(
        cand: dict[str, Any],
        target_title: str,
        target_artist: str,
        target_duration: int = 0,
    ) -> float:
        c_title_raw = str(cand.get("title") or "")
        c_art_raw = str(cand.get("artist") or "")
        t_clean = _PAREN_RE.sub("", target_title or "").strip() or (target_title or "")
        c_clean = _PAREN_RE.sub("", c_title_raw).strip() or c_title_raw
        t_norm = _norm_match_text(t_clean)
        c_norm = _norm_match_text(c_clean)
        if not t_norm or not c_norm:
            return -100.0
        t_toks = _match_tokens(t_clean)
        c_toks = _match_tokens(c_clean)
        t_ov = len(t_toks & c_toks) / max(1, len(t_toks)) if t_toks else (1.0 if t_norm == c_norm else 0.0)
        if t_norm != c_norm and t_norm not in c_norm and t_ov < 0.5:
            return -100.0

        primary_art = re.split(r"\s*(?:,|&|;|/|\bfeat\.?\b|\bft\.?\b)\s*", target_artist or "", flags=re.I)[0].strip()
        a_norm = _norm_match_text(primary_art)
        ca_norm = _norm_match_text(c_art_raw)
        a_toks = _match_tokens(primary_art)
        ca_toks = _match_tokens(c_art_raw)
        a_ov = len(a_toks & ca_toks) / max(1, len(a_toks)) if a_toks else 1.0
        if a_norm and ca_norm:
            if a_norm not in ca_norm and ca_norm not in a_norm and a_ov < 0.5:
                return -100.0

        score = 45.0 if t_norm == c_norm else (32.0 if t_norm in c_norm else t_ov * 32.0)
        score += (35.0 if (a_norm == ca_norm or a_norm in ca_norm) else a_ov * 30.0) if a_norm else 15.0

        t_low = (target_title or "").lower()
        c_low = f"{c_title_raw} {c_art_raw} {cand.get('album') or ''}".lower()
        for bad in ("karaoke", "tribute", "8-bit", "lullaby", "ringtone", "instrumental", "cover version", "made famous", "slowed", "reverb", "sped up"):
            if bad in c_low and bad not in t_low:
                score -= 55.0
        for var in ("remix", "live", "acoustic", "acústico"):
            if var in c_low and var not in t_low:
                score -= 18.0
        if cand.get("cover_url"):
            score += 15.0
        c_dur = int(cand.get("duration") or 0)
        if target_duration > 0 and c_dur > 0:
            diff = abs(c_dur - target_duration)
            if diff <= 8:
                score += 12.0
            elif diff > 45:
                score -= 22.0
        return score

    def _itunes_search_sync(self, query: str, limit: int = 6) -> list[dict[str, Any]]:
        try:
            r = self.session.get(
                "https://itunes.apple.com/search",
                params={"term": query, "media": "music", "entity": "song", "limit": limit},
                timeout=7,
            )
            if r.status_code != 200:
                return []
            out: list[dict[str, Any]] = []
            for item in (r.json() or {}).get("results") or []:
                tid = item.get("trackId")
                if not tid:
                    continue
                art = str(item.get("artworkUrl100") or "").replace("100x100bb", "600x600bb")
                out.append({
                    "id": f"it_{tid}",
                    "title": str(item.get("trackName") or "Sin título"),
                    "artist": str(item.get("artistName") or "Artista"),
                    "album": str(item.get("collectionName") or ""),
                    "duration": int((item.get("trackTimeMillis") or 0) // 1000),
                    "cover_url": art,
                    "source": "itunes",
                    "youtube_id": "",
                    "preview_url": str(item.get("previewUrl") or ""),
                })
            return out
        except Exception:
            return []

    def _fetch_spotify_oembed_cover(self, spotify_track_id: str) -> str:
        if not spotify_track_id:
            return ""
        try:
            r = self.session.get(
                "https://open.spotify.com/oembed",
                params={"url": f"https://open.spotify.com/track/{spotify_track_id}"},
                timeout=6,
            )
            if r.status_code == 200:
                return str((r.json() or {}).get("thumbnail_url") or "")
        except Exception:
            pass
        return ""

    def _match_imported_track(
        self,
        title: str,
        artist: str,
        album: str,
        duration: int,
        fallback_cover: str,
        spotify_track_id: str,
        id_prefix: str = "sp",
    ) -> dict[str, Any]:
        primary_art = re.split(r"\s*(?:,|&|;|/|\bfeat\.?\b|\bft\.?\b)\s*", artist or "", flags=re.I)[0].strip()
        clean_title = _PAREN_RE.sub("", title or "").strip() or title

        def _dz_try(q_str: str) -> list[dict[str, Any]]:
            for attempt in range(2):
                try:
                    dz = self._dz_get("/search/track", {"q": q_str, "limit": 6})
                    if isinstance(dz, dict) and (dz.get("error") or {}).get("code") == 4:
                        if attempt == 0:
                            time.sleep(0.55)
                            continue
                        return []
                    if dz and dz.get("data"):
                        return [self._norm_dz(x) for x in dz["data"]]
                    return []
                except Exception:
                    return []
            return []

        best: dict[str, Any] | None = None
        best_score = -100.0

        def _consider(cands: list[dict[str, Any]]) -> None:
            nonlocal best, best_score
            for c in cands:
                sc = self._score_catalog_match(c, title, artist, duration)
                if sc > best_score:
                    best_score = sc
                    best = c

        if primary_art:
            _consider(_dz_try(f'artist:"{primary_art}" track:"{clean_title}"'))
        if best_score < 65.0:
            _consider(_dz_try(f"{primary_art} {clean_title}".strip()))
        if best_score < 65.0:
            _consider(self._itunes_search_sync(f"{primary_art} {clean_title}".strip(), limit=6))

        if best is not None and best_score >= 45.0:
            if not best.get("cover_url"):
                cov = fallback_cover or self._fetch_spotify_oembed_cover(spotify_track_id)
                if cov:
                    best["cover_url"] = cov
            return best

        cov = fallback_cover or self._fetch_spotify_oembed_cover(spotify_track_id)
        digest = hashlib.sha1(f"{artist}-{title}".encode("utf-8", errors="ignore")).hexdigest()[:12]
        return {
            "id": f"{id_prefix}_{digest}",
            "title": title,
            "artist": artist or "Artista",
            "album": album,
            "duration": int(duration or 0),
            "cover_url": cov,
            "source": "online",
            "youtube_id": "",
            "preview_url": "",
        }

    def get_lyrics(self, track: dict[str, Any]) -> dict[str, Any]:
        tid = str(track["id"])
        cached = self.db.get_lyrics_cache(tid)
        if cached is not None:
            synced = self._parse_lrc(cached.get("synced_lyrics") or "")
            return {"track_id": tid, "synced": synced, "plain": cached.get("plain_lyrics") or "", "found": bool(synced or cached.get("plain_lyrics"))}
        title = re.sub(r"\s*[\(\[].*?[\)\]]", "", track.get("title") or "").strip()
        artist = (track.get("artist") or "").split(",")[0].strip()
        s_raw, p_raw = "", ""
        try:
            r = self.session.get("https://lrclib.net/api/get", params={"artist_name": artist, "track_name": title}, timeout=8)
            if r.status_code == 200:
                d = r.json()
                s_raw, p_raw = d.get("syncedLyrics") or "", d.get("plainLyrics") or ""
        except Exception:
            pass
        if not s_raw and not p_raw:
            try:
                r = self.session.get("https://lrclib.net/api/search", params={"q": f"{artist} {title}"}, timeout=8)
                if r.status_code == 200 and isinstance(r.json(), list) and r.json():
                    best = next((i for i in r.json() if i.get("syncedLyrics")), r.json()[0])
                    s_raw, p_raw = best.get("syncedLyrics") or "", best.get("plainLyrics") or ""
            except Exception:
                pass
        if s_raw or p_raw:
            self.db.save_lyrics_cache(tid, s_raw, p_raw)
        synced = self._parse_lrc(s_raw)
        return {"track_id": tid, "synced": synced, "plain": p_raw, "found": bool(synced or p_raw)}

    @staticmethod
    def _parse_lrc(text: str) -> list[dict[str, Any]]:
        lines = []
        for raw in (text or "").splitlines():
            m = _LRC_RE.match(raw.strip())
            if m and m.group(3).strip():
                lines.append({"time": round(int(m.group(1)) * 60 + float(m.group(2)), 2), "text": m.group(3).strip()})
        return sorted(lines, key=lambda x: x["time"])

    def start_download(self, track: dict[str, Any]) -> dict[str, Any]:
        saved = self.db.upsert_track(track)
        tid = saved["id"]
        if saved.get("is_downloaded") and saved.get("local_path") and Path(saved["local_path"]).is_file():
            job = {
                "track_id": tid, "title": saved["title"], "artist": saved["artist"], "cover_url": saved.get("cover_url", ""),
                "format": saved.get("file_format") or "m4a", "status": "completed", "progress": 100,
                "message": "Guardado en Música/DSoundPro", "file_path": saved["local_path"],
                "file_name": Path(saved["local_path"]).name, "file_size": saved.get("file_size", 0), "started_at": time.time(),
            }
            self.jobs[tid] = job
            return job
        active = self.jobs.get(tid)
        if active and active.get("status") in ("queued", "downloading", "tagging"):
            return active
        job = {
            "track_id": tid, "title": saved["title"], "artist": saved["artist"], "cover_url": saved.get("cover_url", ""),
            "format": "m4a", "status": "queued", "progress": 5, "message": "Preparando descarga...",
            "file_path": "", "file_name": "", "file_size": 0, "started_at": time.time(),
        }
        self.jobs[tid] = job
        threading.Thread(target=self._run_download, args=(saved, job), daemon=True).start()
        def _cache_lyrics_bg(tr: dict[str, Any]) -> None:
            try:
                self.get_lyrics(tr)
            except Exception:
                pass
        threading.Thread(target=_cache_lyrics_bg, args=(saved,), daemon=True).start()
        return job

    def _run_download(self, track: dict[str, Any], job: dict[str, Any]) -> None:
        tid = track["id"]
        try:
            job["status"] = "downloading"
            job["progress"] = 10
            job["message"] = "Descargando audio de alta calidad..."
            censorship_filter = bool(self.db.get_settings().get("censorship_filter", False))
            pinned = self.db.get_pinned_source(tid)
            is_pinned = bool(pinned and pinned.get("youtube_id"))
            ytid = (pinned["youtube_id"] if is_pinned else (track.get("youtube_id") or "")).strip()
            if not ytid and tid.startswith("yt_"):
                ytid = tid[3:]

            cached_audio = self.audio_cache_path(tid, censorship_filter)
            use_cached_audio = cached_audio.is_file() and cached_audio.stat().st_size > 16384

            if not use_cached_audio:
                if not ytid:
                    ytid = _find_best_yt_id(track, censorship_filter=censorship_filter)
                elif not is_pinned and (track.get("source") or "") != "youtube" and not tid.startswith("yt_"):
                    try:
                        with _get_yt_dlp().YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True}) as chk:
                            probe = chk.extract_info(f"https://www.youtube.com/watch?v={ytid}", download=False)
                            if probe and _is_yt_mismatched(str(probe.get("title") or ""), int(probe.get("duration") or 0), track, censorship_filter=censorship_filter):
                                better_id = _find_best_yt_id(track, censorship_filter=censorship_filter)
                                if better_id:
                                    ytid = better_id
                    except Exception:
                        pass
            dl_suffix = "clean official audio" if censorship_filter else "official audio"
            target = f"https://www.youtube.com/watch?v={ytid}" if ytid else f"ytsearch1:{track.get('artist', '')} - {track.get('title', '')} {dl_suffix}"
            safe = sanitize_filename(f"{track.get('artist', 'Artista')} - {track.get('title', 'Cancion')}")

            with tempfile.TemporaryDirectory(prefix="dsp_dl_") as tmp:
                def _hook(d: dict[str, Any]) -> None:
                    if d.get("status") == "downloading":
                        tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                        dl = d.get("downloaded_bytes") or 0
                        if tot > 0:
                            job["progress"] = min(84, max(12, int(12 + (dl / tot) * 72)))
                    elif d.get("status") == "finished":
                        job["progress"] = 86

                opts = {
                    "format": "bestaudio[ext=m4a]/bestaudio[ext=mp3]/bestaudio/best",
                    "outtmpl": str(Path(tmp) / "audio.%(ext)s"),
                    "quiet": True, "no_warnings": True, "noplaylist": True, "geo_bypass": True,
                    "progress_hooks": [_hook],
                }
                if use_cached_audio:
                    job["progress"] = 82
                    job["message"] = "Usando audio en caché..."
                    shutil.copy2(cached_audio, Path(tmp) / "audio.m4a")
                else:
                    with _get_yt_dlp().YoutubeDL(opts) as ydl:
                        info = ydl.extract_info(target, download=True)
                        if info and "entries" in info:
                            info = (info.get("entries") or [None])[0]
                        if info and info.get("id"):
                            self.db.set_youtube_id(tid, str(info["id"]), int(info.get("duration") or 0))

                files = list(Path(tmp).glob("audio.*"))
                if not files:
                    raise RuntimeError("No se obtuvo archivo de audio")
                raw = files[0]
                ext = raw.suffix.lstrip(".").lower() or "m4a"
                final_path = self.downloads_dir / f"{safe}.{ext}"
                shutil.move(str(raw), str(final_path))

                # Embed Cover Art + Metadata (works in Samsung Music, VLC, Poweramp, etc.)
                job["status"] = "tagging"
                job["progress"] = 92
                job["message"] = "Incrustando carátula y metadatos..."
                cover_bytes = None
                if track.get("cover_url") and _is_safe_external_url(track["cover_url"]):
                    try:
                        cr = self.session.get(track["cover_url"], timeout=8)
                        if cr.status_code == 200:
                            cover_bytes = cr.content
                    except Exception:
                        pass
                if cover_bytes:
                    try:
                        safe_cov_id = re.sub(r"[^a-zA-Z0-9._-]", "_", str(tid))
                        (self.covers_dir / f"{safe_cov_id}.jpg").write_bytes(cover_bytes)
                    except Exception:
                        pass
                self._embed_tags(final_path, ext, track, cover_bytes)

                size = final_path.stat().st_size
                self.db.mark_downloaded(tid, str(final_path), ext, size)

                # Export automatically to Android public Music/DSoundPro/ folder!
                if self.bridge is not None:
                    mime = "audio/mp4" if ext == "m4a" else ("audio/mpeg" if ext == "mp3" else "audio/webm")
                    try:
                        self.bridge.exportToPublicMusic(str(final_path), final_path.name, mime)
                    except Exception:
                        pass

                job["format"] = ext
                job["status"] = "completed"
                job["progress"] = 100
                job["message"] = f"Guardado en Música/DSoundPro ({ext.upper()})"
                job["file_path"] = str(final_path)
                job["file_name"] = final_path.name
                job["file_size"] = size
        except Exception as exc:
            job["status"] = "error"
            job["message"] = f"Error: {exc}"

    @staticmethod
    def _embed_tags(path: Path, ext: str, track: dict[str, Any], cover: bytes | None) -> None:
        title = track.get("title") or "Sin título"
        artist = track.get("artist") or "Artista"
        album = track.get("album") or "DSoundPro"
        try:
            if ext in ("m4a", "mp4"):
                audio = MP4(str(path))
                audio["\xa9nam"] = [title]
                audio["\xa9ART"] = [artist]
                audio["\xa9alb"] = [album]
                audio["\xa9cmt"] = ["Descargado con DSoundPro"]
                if cover:
                    audio["covr"] = [MP4Cover(cover, imageformat=MP4Cover.FORMAT_JPEG)]
                audio.save()
            elif ext == "mp3":
                audio = MP3(str(path))
                try:
                    audio.add_tags()
                except ID3Error:
                    pass
                tags: ID3 = audio.tags  # type: ignore[assignment]
                tags.add(TIT2(encoding=3, text=title))
                tags.add(TPE1(encoding=3, text=artist))
                tags.add(TALB(encoding=3, text=album))
                tags.add(COMM(encoding=3, lang="spa", desc="Source", text="Descargado con DSoundPro"))
                if cover:
                    tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=cover))
                audio.save(v2_version=3)
        except Exception:
            pass

    def import_local_file(self, filename: str, data: bytes) -> dict[str, Any] | None:
        ext = Path(filename).suffix.lower()
        if ext not in AUDIO_EXTS:
            return None
        tid = f"imp_{uuid.uuid4().hex[:12]}"
        dest = self.uploads_dir / f"{sanitize_filename(Path(filename).stem)}_{tid[-4:]}{ext}"
        dest.write_bytes(data)
        title, artist, album, duration, cover_url = Path(filename).stem, "Música Local", "Celular", 0, ""
        try:
            af = MutagenFile(str(dest))
            if af and getattr(af, "info", None):
                duration = int(getattr(af.info, "length", 0) or 0)
            tags = getattr(af, "tags", None)
            if tags:
                if "TIT2" in tags: title = str(tags["TIT2"])
                elif "\xa9nam" in tags: title = str(tags["\xa9nam"][0])
                if "TPE1" in tags: artist = str(tags["TPE1"])
                elif "\xa9ART" in tags: artist = str(tags["\xa9ART"][0])
                if "TALB" in tags: album = str(tags["TALB"])
                elif "\xa9alb" in tags: album = str(tags["\xa9alb"][0])
                art = None
                for k in list(tags.keys()):
                    if k.startswith("APIC"):
                        art = tags[k].data
                        break
                if art is None and "covr" in tags and tags["covr"]:
                    art = bytes(tags["covr"][0])
                if art:
                    cf = self.covers_dir / f"{tid}.jpg"
                    cf.write_bytes(art)
                    cover_url = f"/api/covers/{cf.name}"
        except Exception:
            pass
        return self.db.upsert_track({
            "id": tid, "title": title, "artist": artist, "album": album, "duration": duration,
            "cover_url": cover_url, "source": "local", "local_path": str(dest),
            "file_format": ext.lstrip("."), "file_size": dest.stat().st_size,
            "is_downloaded": True, "is_local_import": True,
        })

    def list_device_music_folders(self) -> list[dict[str, Any]]:
        if self.bridge is not None and hasattr(self.bridge, "listDeviceMusicFolders"):
            try:
                raw = json.loads(str(self.bridge.listDeviceMusicFolders() or "[]"))
                if isinstance(raw, list):
                    return raw
            except Exception:
                pass
        return []

    def scan_device_music_filtered(self) -> dict[str, Any]:
        st = self.db.get_settings()
        configured = bool(st.get("local_music_folders_configured", False))
        allowed_folders = (
            [str(f).strip().rstrip("/\\") for f in (st.get("local_music_folders") or []) if str(f).strip()]
            if configured
            else None
        )
        pruned = self.db.prune_unselected_local_tracks(allowed_folders, skip_noise=not configured)
        scanned = 0
        if self.bridge is not None and hasattr(self.bridge, "scanDeviceMusic"):
            try:
                raw_items = json.loads(str(self.bridge.scanDeviceMusic() or "[]"))
            except Exception:
                raw_items = []
            for it in raw_items:
                fpath = str(it.get("path") or "")
                if not fpath:
                    continue
                if not _is_local_path_allowed(fpath, allowed_folders, skip_noise=not configured):
                    continue
                tid = "local:" + hashlib.md5(fpath.encode("utf-8")).hexdigest()[:16]
                if self.db.get_track(tid):
                    continue
                self.db.upsert_track({
                    "id": tid,
                    "title": str(it.get("title") or Path(fpath).stem),
                    "artist": str(it.get("artist") or "Artista desconocido"),
                    "album": str(it.get("album") or "Música local"),
                    "duration": int(it.get("duration") or 0),
                    "source": "local",
                    "local_path": fpath,
                    "file_format": str(it.get("format") or "mp3"),
                    "file_size": int(it.get("size") or 0),
                    "is_downloaded": True,
                    "is_local_import": True,
                })
                scanned += 1
        return {
            "scanned_count": scanned,
            "pruned_count": pruned,
            "total_local": len(self.db.get_downloads()),
        }


def _is_noise_audio_folder(folder_path: str) -> bool:
    low = folder_path.replace("\\", "/").lower()
    noise_tokens = (
        "whatsapp", "telegram", "voice", "record", "/calls", "/call/",
        "ringtone", "alarm", "notification", "messenger", "signal", "android/media/",
    )
    return any(tok in low for tok in noise_tokens)


def _is_local_path_allowed(file_path: str, allowed_folders: list[str] | None, skip_noise: bool = True) -> bool:
    if not file_path:
        return False
    norm = file_path.replace("\\", "/")
    parent = norm.rsplit("/", 1)[0] if "/" in norm else ""
    if allowed_folders is not None:
        if not allowed_folders:
            return False
        parent_low = parent.rstrip("/").lower()
        for folder in allowed_folders:
            f_low = folder.replace("\\", "/").rstrip("/").lower()
            if not f_low:
                continue
            if parent_low == f_low or parent_low.startswith(f_low + "/"):
                return True
        return False
    if skip_noise and _is_noise_audio_folder(parent):
        return False
    return True


APP: MobileAppState | None = None


class DSoundHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        pass

    @staticmethod
    def _ensure_local_track_cover(track: dict[str, Any] | None) -> Path | None:
        if not track or not track.get("id") or APP is None:
            return None
        safe_id = re.sub(r"[^a-zA-Z0-9._-]", "_", str(track["id"]))
        cover_file = APP.covers_dir / f"{safe_id}.jpg"
        if _is_path_within(cover_file, (APP.covers_dir,)) and cover_file.is_file() and cover_file.stat().st_size > 100:
            return cover_file
        raw_cov = str(track.get("cover_url") or "")
        if raw_cov.startswith("/api/covers/"):
            legacy = APP.covers_dir / Path(raw_cov[len("/api/covers/"):]).name
            if _is_path_within(legacy, (APP.covers_dir,)) and legacy.is_file() and legacy.stat().st_size > 100:
                return legacy
        local_path_str = track.get("local_path") or ""
        if local_path_str:
            lp = Path(local_path_str)
            allowed_dirs = (
                APP.downloads_dir,
                APP.uploads_dir,
                Path("/storage/emulated/0"),
                Path("/sdcard"),
                Path("/storage"),
            )
            if _is_path_within(lp, allowed_dirs) and lp.suffix.lower() in AUDIO_EXTS and lp.is_file():
                art: bytes | None = None
                try:
                    af = MutagenFile(str(lp))
                    tags = getattr(af, "tags", None) if af is not None else None
                    if tags:
                        for k in list(tags.keys()):
                            if str(k).startswith("APIC"):
                                data = getattr(tags[k], "data", None)
                                if data:
                                    art = bytes(data)
                                    break
                        if art is None and "covr" in tags and tags["covr"]:
                            art = bytes(tags["covr"][0])
                        if art is None and "metadata_block_picture" in tags and tags["metadata_block_picture"]:
                            import base64
                            from mutagen.flac import Picture

                            raw_pic = base64.b64decode(tags["metadata_block_picture"][0])
                            art = bytes(Picture(raw_pic).data)
                    if art is None and af is not None and hasattr(af, "pictures") and af.pictures:
                        data = getattr(af.pictures[0], "data", None)
                        if data:
                            art = bytes(data)
                except Exception:
                    pass
                if art is None:
                    try:
                        id3 = ID3(str(lp))
                        for k in list(id3.keys()):
                            if str(k).startswith("APIC"):
                                data = getattr(id3[k], "data", None)
                                if data:
                                    art = bytes(data)
                                    break
                    except Exception:
                        pass
                if art and len(art) > 100:
                    try:
                        cover_file.write_bytes(art)
                        return cover_file
                    except Exception:
                        return None
        return None

    def _send_security_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", _ALLOWED_ORIGIN)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")

    def _send_json(self, obj: Any, status: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(raw)

    def _send_bytes(self, data: bytes, mime: str, status: int = 200, extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self._send_security_headers()
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self, max_bytes: int = MAX_PROFILE_IMPORT_BYTES) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length > max_bytes:
            raise ValueError("Payload demasiado grande.")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def _serve_file_with_range(self, path: Path, as_attachment: bool = False) -> None:
        if not path.is_file():
            self._send_json({"detail": "Archivo no encontrado"}, 404)
            return
        size = path.stat().st_size
        mime = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        start, end = 0, size - 1
        status = 200
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            parts = rng.replace("bytes=", "").split("-", 1)
            if parts[0].strip():
                start = int(parts[0])
            if len(parts) > 1 and parts[1].strip():
                end = min(size - 1, int(parts[1]))
            status = 206

        length = max(0, end - start + 1)
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self._send_security_headers()
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if as_attachment:
            safe_ascii = sanitize_filename(path.stem).encode("ascii", "ignore").decode("ascii") or "track"
            self.send_header("Content-Disposition", f'attachment; filename="{safe_ascii}{path.suffix}"; filename*=UTF-8\'\'{quote(path.name)}')
        self.end_headers()
        with path.open("rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except BrokenPipeError:
                    break
                remaining -= len(chunk)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_security_headers()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Range")
        self.end_headers()

    def do_GET(self) -> None:
        assert APP is not None
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/health":
            return self._send_json({"status": "ok", "app": "DSoundPro Android", "version": APP_VERSION})
        if path == "/api/home":
            return self._send_json(APP.get_home())
        if path == "/api/for-you":
            lim = int((qs.get("limit") or ["12"])[0])
            ref = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
            excl_raw = (qs.get("exclude") or [""])[0]
            excl_ids = {x.strip() for x in excl_raw.split(",") if x.strip()}
            return self._send_json(APP.generate_for_you(limit=max(4, min(24, lim)), refresh=ref, exclude_ids=excl_ids))
        if path == "/api/taste":
            tp = APP.db.get_taste_profile()
            return self._send_json({"top_artists": tp["top_artists"], "stats": tp["stats"]})
        if path == "/api/profiles":
            return self._send_json(APP.db.list_profiles())
        if path == "/api/profiles/export":
            snap = APP.db.export_profile_snapshot()
            snap["device_id"] = APP.device_id
            pname = sanitize_filename(snap.get("profile", {}).get("name") or "perfil", max_len=40)
            raw = json.dumps(snap, ensure_ascii=False, indent=2).encode("utf-8")
            return self._send_bytes(raw, "application/json; charset=utf-8", 200, {"Content-Disposition": f'attachment; filename="dsoundpro_perfil_{pname}.json"'})
        if path == "/api/search":
            q = (qs.get("q") or [""])[0]
            mode = (qs.get("mode") or ["all"])[0]
            return self._send_json(APP.search(q, mode))
        if path == "/api/artist":
            aid = (qs.get("id") or [""])[0]
            nm = (qs.get("name") or [""])[0]
            return self._send_json(APP.get_artist_detail(artist_id=aid, name=nm))
        if path.startswith("/api/album/"):
            aid = unquote(path[len("/api/album/"):])
            res = APP.get_album_detail(aid)
            return self._send_json(res) if res else self._send_json({"detail": "Álbum no encontrado"}, 404)
        if path == "/api/local/folders":
            folders = APP.list_device_music_folders()
            st = APP.db.get_settings()
            configured = bool(st.get("local_music_folders_configured", False))
            saved_folders = [str(f) for f in (st.get("local_music_folders") or []) if str(f).strip()]
            if not configured:
                # Default: prefer Music folders and exclude WhatsApp / voice notes / system audio
                non_noise = [f["path"] for f in folders if not f.get("is_noise")]
                music_only = [p for p in non_noise if "/music" in p.lower() or "dsoundpro" in p.lower()]
                selected = music_only if music_only else non_noise
            else:
                selected = saved_folders
            return self._send_json({
                "folders": folders,
                "selected_folders": selected,
                "configured": configured,
            })
        if path == "/api/likes":
            return self._send_json({"tracks": APP.db.get_likes()})
        if path == "/api/history":
            return self._send_json({"recently_played": APP.db.get_recent(30), "most_played": APP.db.get_most_played(16)})
        if path == "/api/playlists":
            return self._send_json({"playlists": APP.db.list_playlists()})
        if path == "/api/smart-playlists":
            return self._send_json({"smart_playlists": APP.db.get_smart_playlists()})
        if path.startswith("/api/playlists/"):
            pid = unquote(path[len("/api/playlists/"):])
            pl = APP.db.get_playlist(pid)
            return self._send_json({"playlist": pl}) if pl else self._send_json({"detail": "No encontrada"}, 404)
        if path == "/api/downloads":
            return self._send_json({"tracks": APP.db.get_downloads(), "jobs": sorted(APP.jobs.values(), key=lambda j: j.get("started_at", 0), reverse=True), "downloads_dir": "Música/DSoundPro (en tu teléfono)", "device_id": APP.device_id})
        if path.startswith("/api/downloads/status/"):
            tid = unquote(path[len("/api/downloads/status/"):])
            return self._send_json({"job": APP.jobs.get(tid), "track": APP.db.get_track(tid)})
        if path.startswith("/api/downloads/") and path.endswith("/file"):
            tid = unquote(path[len("/api/downloads/"):-len("/file")])
            t = APP.db.get_track(tid)
            if not t or not t.get("local_path"):
                return self._send_json({"detail": "No descargado"}, 404)
            lp_obj = Path(t["local_path"])
            allowed_audio_exts = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac", ".webm"}
            allowed_dirs = (APP.downloads_dir, APP.uploads_dir, Path("/storage/emulated/0"))
            if not (_is_path_within(lp_obj, allowed_dirs) and lp_obj.suffix.lower() in allowed_audio_exts):
                return self._send_json({"detail": "Ruta no permitida"}, 403)
            return self._serve_file_with_range(lp_obj, as_attachment=True)
        if path.startswith("/api/lyrics/"):
            tid = unquote(path[len("/api/lyrics/"):])
            t = APP.db.get_track(tid) or {"id": tid, "title": (qs.get("title") or [""])[0], "artist": (qs.get("artist") or [""])[0]}
            return self._send_json(APP.get_lyrics(t))
        if path.startswith("/api/stream/"):
            tid = unquote(path[len("/api/stream/"):])
            retry = (qs.get("retry") or ["0"])[0] == "1"
            return self._handle_stream(tid, retry=retry)
        if path == "/api/system/check-ytdlp":
            yt_mod = _get_yt_dlp()
            current = str(getattr(getattr(yt_mod, "version", None), "__version__", "desconocida"))
            latest, update_avail, err = current, False, ""
            try:
                info = _fetch_pypi_ytdlp_wheel(APP.session, timeout=6.0)
                latest = info["latest"] or current
                update_avail = _is_newer_ytdlp(latest, current) and bool(info["wheel_url"])
            except Exception as exc:
                err = str(exc)[:140]
            return self._send_json({
                "current": current,
                "latest": latest,
                "update_available": update_avail,
                "override_active": _is_ytdlp_override_present(APP.ytdlp_override_dir),
                "auto_update_ytdlp": bool(APP.db.get_settings().get("auto_update_ytdlp", True)),
                "error": err,
            })
        if path == "/api/diagnostics":
            yt_mod = _get_yt_dlp()
            yt_ver = getattr(getattr(yt_mod, "version", None), "__version__", "desconocida")
            probe = None
            if (qs.get("test") or ["0"])[0] == "1":
                try:
                    r = APP.session.get("https://api.deezer.com/chart/0/tracks", params={"limit": 1}, timeout=6)
                    probe = {"catalog_ok": r.status_code == 200, "status_code": r.status_code}
                except Exception as exc:
                    probe = {"catalog_ok": False, "error": str(exc)[:120]}
            cache_st = APP.audio_cache_stats()
            return self._send_json({
                "platform": "Android",
                "version": APP_VERSION,
                "yt_dlp_version": yt_ver,
                "ffmpeg_available": False,
                "downloads_count": len(APP.db.get_downloads()),
                "lyrics_cached_count": APP.db.get_lyrics_cache_count(),
                "audio_cache_mb_used": cache_st["mb"],
                "audio_cache_count": cache_st["count"],
                "telemetry": get_mobile_telemetry_status(),
                "probe": probe,
            })
        if path == "/api/stats":
            return self._send_json(APP.db.get_listening_stats())
        if path == "/api/settings":
            return self._send_json({"settings": APP.db.get_settings()})
        if path == "/api/network/info":
            ip = get_local_ip()
            return self._send_json({"local_url": "http://127.0.0.1:8765", "mobile_url": f"http://{ip}:8765", "ip": ip, "port": 8765, "device_id": APP.device_id, "downloads_dir": "Música/DSoundPro"})
        if path == "/api/network/qr":
            svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><rect width="200" height="200" fill="#121212"/><text x="100" y="95" fill="#1ed760" font-size="16" font-weight="bold" text-anchor="middle" font-family="sans-serif">DSoundPro Móvil</text><text x="100" y="120" fill="#ffffff" font-size="12" text-anchor="middle" font-family="sans-serif">Ya estás en la App Android</text></svg>'
            return self._send_bytes(svg.encode("utf-8"), "image/svg+xml")
        if path.startswith("/api/tracks/") and path.endswith("/cover"):
            tid = unquote(path[len("/api/tracks/"):-len("/cover")]).strip("/")
            track = APP.db.get_track(tid) if tid else None
            cov_path = self._ensure_local_track_cover(track)
            if cov_path is None:
                return self._send_json({"detail": "Portada local no encontrada"}, 404)
            return self._serve_file_with_range(cov_path)
        if path.startswith("/api/covers/"):
            fname = Path(unquote(path[len("/api/covers/"):])).name
            cov_path = APP.covers_dir / fname
            if not _is_path_within(cov_path, (APP.covers_dir,)):
                return self._send_json({"detail": "Forbidden"}, 403)
            return self._serve_file_with_range(cov_path)

        # Static SPA & PWA (with strict path traversal protection)
        if path == "/":
            return self._serve_file_with_range(APP.static_dir / "index.html")
        if path == "/manifest.json":
            return self._serve_file_with_range(APP.static_dir / "manifest.json")
        if path == "/sw.js":
            return self._serve_file_with_range(APP.static_dir / "sw.js")
        if path.startswith("/static/"):
            rel = unquote(path[len("/static/"):]).lstrip("/")
            target_static = APP.static_dir / rel
            if not _is_path_within(target_static, (APP.static_dir,)):
                return self._send_json({"detail": "Forbidden"}, 403)
            return self._serve_file_with_range(target_static)

        self._send_json({"detail": "Not found"}, 404)

    def _handle_stream(self, tid: str, retry: bool = False) -> None:
        assert APP is not None
        track = APP.db.get_track(tid)
        if not track:
            return self._send_json({"detail": "Canción no encontrada"}, 404)
        lp = track.get("local_path") or ""
        if lp:
            lp_obj = Path(lp)
            allowed_audio_exts = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac", ".webm"}
            allowed_dirs = (APP.downloads_dir, APP.uploads_dir, Path("/storage/emulated/0"))
            if _is_path_within(lp_obj, allowed_dirs) and lp_obj.suffix.lower() in allowed_audio_exts and lp_obj.is_file():
                return self._serve_file_with_range(lp_obj)
        if retry:
            APP.invalidate_stream_cache(tid)
        st_now = APP.db.get_settings()
        cens_flag = bool(st_now.get("censorship_filter", False))
        cache_limit_mb = int(st_now.get("audio_cache_mb", 300) or 0)
        cache_file = APP.audio_cache_path(tid, cens_flag)
        if not retry and cache_limit_mb > 0 and cache_file.is_file() and cache_file.stat().st_size > 16384:
            try:
                os.utime(cache_file, None)
            except OSError:
                pass
            return self._serve_file_with_range(cache_file)
        try:
            resolved = APP.resolve_stream(track)
        except Exception as exc:
            return self._send_json({"detail": str(exc)}, 502)

        hdrs = dict(resolved.get("headers") or {})
        if self.headers.get("Range"):
            hdrs["Range"] = self.headers["Range"]

        try:
            up = APP.session.get(resolved["url"], headers=hdrs, stream=True, timeout=25)
            if up.status_code in (403, 410):
                up.close()
                APP.invalidate_stream_cache(tid)
                resolved = APP.resolve_stream(track)
                hdrs = dict(resolved.get("headers") or {})
                if self.headers.get("Range"):
                    hdrs["Range"] = self.headers["Range"]
                up = APP.session.get(resolved["url"], headers=hdrs, stream=True, timeout=25)

            self.send_response(up.status_code)
            self.send_header("Content-Type", up.headers.get("Content-Type") or resolved.get("mime") or "audio/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self._send_security_headers()
            for h in ("Content-Length", "Content-Range"):
                if up.headers.get(h):
                    self.send_header(h, up.headers[h])
            self.end_headers()

            should_cache = False
            expected_total = 0
            if cache_limit_mb > 0 and not cache_file.is_file():
                if up.status_code == 200:
                    should_cache = True
                    expected_total = int(up.headers.get("Content-Length") or 0)
                elif up.status_code == 206:
                    cr = up.headers.get("Content-Range") or ""
                    m_cr = re.match(r"bytes\s+0-(\d+)/(\d+)", cr)
                    if m_cr and int(m_cr.group(1)) + 1 == int(m_cr.group(2)):
                        should_cache = True
                        expected_total = int(m_cr.group(2))

            if not should_cache and cache_limit_mb > 0 and not cache_file.is_file():
                APP.schedule_audio_cache_warm(tid, resolved, cens_flag, cache_limit_mb)

            part_path = cache_file.with_suffix(".part") if should_cache else None
            fh = None
            written = 0
            completed = False
            if part_path is not None:
                try:
                    APP.audio_cache_dir.mkdir(parents=True, exist_ok=True)
                    fh = open(part_path, "wb")
                except OSError:
                    fh = None
            try:
                for chunk in up.iter_content(chunk_size=65536):
                    if chunk:
                        if fh is not None:
                            try:
                                fh.write(chunk)
                                written += len(chunk)
                            except OSError:
                                try:
                                    fh.close()
                                except Exception:
                                    pass
                                fh = None
                        self.wfile.write(chunk)
                completed = True
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                up.close()
                if fh is not None:
                    try:
                        fh.close()
                    except Exception:
                        pass
                if part_path is not None:
                    if completed and written > 16384 and (expected_total == 0 or written >= expected_total):
                        try:
                            part_path.replace(cache_file)
                            APP.enforce_audio_cache_lru(cache_limit_mb)
                        except OSError:
                            part_path.unlink(missing_ok=True)
                    else:
                        part_path.unlink(missing_ok=True)
        except Exception as exc:
            try:
                self._send_json({"detail": str(exc)}, 502)
            except Exception:
                pass

    def do_POST(self) -> None:
        assert APP is not None
        path = urlparse(self.path).path

        if path == "/api/local/upload":
            return self._handle_upload()

        try:
            body = self._read_json()
        except ValueError as exc:
            return self._send_json({"detail": str(exc)}, 413)
        except Exception:
            return self._send_json({"detail": "JSON inválido"}, 400)

        if path == "/api/radio":
            return self._send_json(
                APP.generate_radio(
                    body.get("seed") or {},
                    exclude_ids=body.get("exclude_ids") or [],
                    exclude_keys=body.get("exclude_keys") or [],
                    mode=body.get("mode") or "mix",
                    limit=body.get("limit") or 18,
                )
            )
        if path == "/api/tracks/prefetch":
            saved = APP.db.upsert_track(body)
            lp = saved.get("local_path") or ""
            if not (lp and Path(lp).is_file()):
                def _bg_pf(tr: dict[str, Any]) -> None:
                    try:
                        res_pf = APP.resolve_stream(tr)
                        st_now = APP.db.get_settings()
                        APP.schedule_audio_cache_warm(
                            tr["id"],
                            res_pf,
                            bool(st_now.get("censorship_filter", False)),
                            int(st_now.get("audio_cache_mb", 300) or 0),
                        )
                    except Exception:
                        pass
                threading.Thread(target=_bg_pf, args=(saved,), daemon=True).start()
            return self._send_json({"prefetching": True, "track_id": saved["id"]})
        if path == "/api/cache/audio/clear":
            return self._send_json(APP.clear_audio_cache())
        if path == "/api/system/update-ytdlp":
            try:
                res = APP.update_ytdlp_now()
                return self._send_json(res)
            except Exception as exc:
                return self._send_json({"detail": str(exc)}, 500)
        if path == "/api/system/rollback-ytdlp":
            try:
                res = APP.rollback_ytdlp_override()
                return self._send_json(res)
            except Exception as exc:
                return self._send_json({"detail": str(exc)}, 500)
        if path == "/api/playlists/import-url":
            try:
                ext = APP.extract_playlist_from_url(body.get("url") or "", limit=300)
            except Exception as exc:
                return self._send_json({"detail": str(exc)}, 400)
            tracks = ext.get("tracks") or []
            if not tracks:
                return self._send_json({"detail": "Sin canciones en el enlace"}, 404)
            src_label = ext.get("source") or "Enlace"
            pl_name = (body.get("name") or "").strip() or ext.get("title") or "Playlist Importada"
            pl = APP.db.create_playlist(pl_name, f"Importada desde {src_label} ({len(tracks)} canciones)")
            full = APP.db.add_playlist_tracks_batch(pl["id"], tracks) or pl
            return self._send_json({"playlist": full, "imported_count": len(tracks), "source": src_label})
        if path == "/api/playlists/import-csv":
            content = str(body.get("content") or "")
            if not content.strip() or len(content) > 2_000_000:
                return self._send_json({"detail": "Contenido CSV/texto inválido o demasiado grande (>2 MB)."}, 400)
            raw_name = str(body.get("name") or "").strip()
            fname = str(body.get("filename") or "").strip()
            if not raw_name and fname:
                raw_name = Path(fname).stem.replace("_", " ").strip()[:80]
            fallback_title = raw_name or "Playlist Importada (CSV)"
            try:
                ext = APP.extract_playlist_from_csv(content, fallback_title=fallback_title, limit=300)
            except Exception as exc:
                return self._send_json({"detail": str(exc)}, 400)
            tracks = ext.get("tracks") or []
            if not tracks:
                return self._send_json({"detail": "No se encontraron canciones en el archivo"}, 404)
            pl_name = raw_name or ext.get("title") or "Playlist CSV"
            pl = APP.db.create_playlist(pl_name, f"Importada desde CSV/Texto ({len(tracks)} canciones)")
            full = APP.db.add_playlist_tracks_batch(pl["id"], tracks) or pl
            return self._send_json({"playlist": full, "imported_count": len(tracks), "source": "CSV"})
        if path == "/api/tracks/versions":
            tr = body.get("track") or {}
            if not tr.get("title"):
                return self._send_json({"detail": "Faltan datos de la canción"}, 400)
            try:
                return self._send_json(APP.find_track_versions(tr, limit=14))
            except Exception as exc:
                return self._send_json({"detail": f"No se pudieron buscar versiones: {exc}"}, 502)
        if path == "/api/tracks/source":
            yt_id = str(body.get("youtube_id") or "").strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", yt_id):
                return self._send_json({"detail": "ID de fuente de audio inválido"}, 400)
            tr = dict(body.get("track") or {})
            tr["youtube_id"] = yt_id
            saved = APP.db.upsert_track(tr)
            resolved_title = str(body.get("resolved_title") or "").strip()[:160]
            APP.db.set_pinned_source(saved["id"], yt_id, resolved_title)
            APP.invalidate_stream_cache(saved["id"])
            APP.evict_audio_cache_for_track(saved["id"])
            return self._send_json({"ok": True, "track_id": saved["id"], "youtube_id": yt_id, "resolved_title": resolved_title})
        if path == "/api/local/scan-device":
            return self._send_json(APP.scan_device_music_filtered())
        if path == "/api/sync/pull-downloads":
            raw_srv = (body.get("server_url") or "").strip()
            parsed = urlparse(raw_srv)
            base_srv = f"{parsed.scheme}://{parsed.netloc}".rstrip("/") if parsed.scheme and parsed.netloc else raw_srv.rstrip("/")
            tok = (body.get("token") or "").strip() or (parse_qs(parsed.query).get("token") or [""])[0].strip()
            if not _is_private_lan_url(base_srv):
                return self._send_json({"detail": "Solo se permiten direcciones de red local (Wi-Fi)."}, 400)
            if APP.is_self_sync_url(base_srv):
                return self._send_json({"detail": "No puedes sincronizar este dispositivo consigo mismo."}, 400)
            hdrs = {"X-DSound-Token": tok} if tok else {}
            existing_ids = {t["id"] for t in APP.db.get_downloads()}
            synced, skipped, failed = 0, 0, 0
            try:
                r_list = APP.session.get(f"{base_srv}/api/downloads", headers=hdrs, timeout=15)
                if r_list.status_code == 401:
                    return self._send_json({"detail": "Token de sincronización inválido."}, 401)
                if r_list.status_code >= 400:
                    return self._send_json({"detail": f"Error {r_list.status_code} del otro dispositivo"}, 502)
                list_json = r_list.json() or {}
                if str(list_json.get("device_id") or "").strip() == APP.device_id:
                    return self._send_json({"detail": "No puedes sincronizar este dispositivo consigo mismo."}, 400)
                for tr in (list_json.get("tracks") or [])[:40]:
                    tid = str(tr.get("id") or "")
                    if not tid:
                        continue
                    if tid in existing_ids:
                        skipped += 1
                        continue
                    ext = str(tr.get("file_format") or "mp3").lower().lstrip(".")
                    if ext not in {"mp3", "m4a", "wav", "flac", "ogg", "opus", "aac", "webm"}:
                        ext = "mp3"
                    fname = sanitize_filename(f"{tr.get('artist', 'Artista')} - {tr.get('title', tid)}") + f".{ext}"
                    dest = APP.downloads_dir / fname
                    try:
                        total = 0
                        with APP.session.get(f"{base_srv}/api/downloads/{quote(tid, safe='')}/file", headers=hdrs, stream=True, timeout=30) as rf:
                            if rf.status_code != 200:
                                failed += 1
                                continue
                            with dest.open("wb") as out:
                                for chunk in rf.iter_content(65536):
                                    if not chunk:
                                        continue
                                    total += len(chunk)
                                    if total > MAX_AUDIO_UPLOAD_BYTES:
                                        raise ValueError("Archivo supera 50 MB")
                                    out.write(chunk)
                        if APP.bridge is not None:
                            mime = mimetypes.guess_type(fname)[0] or "audio/mpeg"
                            APP.bridge.exportToPublicMusic(str(dest), fname, mime)
                        saved = APP.db.upsert_track({**tr, "local_path": str(dest), "file_format": ext, "file_size": total, "is_downloaded": True})
                        APP.db.mark_downloaded(saved["id"], str(dest), ext, total)
                        existing_ids.add(saved["id"])
                        synced += 1
                    except Exception:
                        dest.unlink(missing_ok=True)
                        failed += 1
                return self._send_json({"synced_count": synced, "skipped_count": skipped, "failed_count": failed})
            except Exception as exc:
                return self._send_json({"detail": f"No se pudo sincronizar descargas: {exc}"}, 502)
        if path == "/api/sync/pull":
            raw_srv = (body.get("server_url") or "").strip()
            parsed = urlparse(raw_srv)
            base_srv = f"{parsed.scheme}://{parsed.netloc}".rstrip("/") if parsed.scheme and parsed.netloc else raw_srv.rstrip("/")
            tok = (body.get("token") or "").strip() or (parse_qs(parsed.query).get("token") or [""])[0].strip()
            if not _is_private_lan_url(base_srv):
                return self._send_json({"detail": "Solo se permiten direcciones de red local (Wi-Fi)."}, 400)
            if APP.is_self_sync_url(base_srv):
                return self._send_json({"detail": "No puedes sincronizar este dispositivo consigo mismo."}, 400)
            try:
                r = APP.session.get(f"{base_srv}/api/profiles/export", headers={"X-DSound-Token": tok} if tok else {}, timeout=12)
                if r.status_code == 401:
                    return self._send_json({"detail": "Token de sincronización inválido."}, 401)
                if r.status_code >= 400:
                    return self._send_json({"detail": f"Error {r.status_code} del otro dispositivo"}, 502)
                if len(r.content) > MAX_PROFILE_IMPORT_BYTES:
                    return self._send_json({"detail": "Respaldo demasiado grande (>5 MB)."}, 413)
                snap_json = r.json() or {}
                if str(snap_json.get("device_id") or "").strip() == APP.device_id:
                    return self._send_json({"detail": "No puedes sincronizar este dispositivo consigo mismo."}, 400)
                summary = APP.db.import_profile_snapshot(snap_json)
                APP.invalidate_radio_caches()
                return self._send_json({**summary, "settings": APP.db.get_settings()})
            except Exception as exc:
                return self._send_json({"detail": f"No se pudo sincronizar: {exc}"}, 502)
        if path == "/api/tracks/prepare":
            return self._send_json({"track": APP.db.upsert_track(body)})
        if path == "/api/tracks/play":
            return self._send_json({"track": APP.db.record_play(body)})
        if path == "/api/tracks/feedback":
            res = APP.db.record_feedback(body.get("track") or {}, str(body.get("event") or ""))
            if body.get("event") in ("complete", "dismiss"):
                APP.for_you_cache.pop(APP.db.active_profile_id, None)
            return self._send_json(res)
        if path == "/api/taste/reset":
            APP.db.reset_taste_profile()
            APP.invalidate_radio_caches()
            return self._send_json({"reset": True})
        if path == "/api/profiles":
            created = APP.db.create_profile(body.get("name", "Nuevo Perfil"), body.get("avatar_color", "#1e4fa3"))
            if body.get("switch", True):
                APP.db.switch_profile(created["id"])
                APP.invalidate_radio_caches()
            return self._send_json({"profile": created, "profiles": APP.db.list_profiles(), "settings": APP.db.get_settings()})
        if path == "/api/profiles/import":
            try:
                summary = APP.db.import_profile_snapshot(body)
                APP.invalidate_radio_caches()
                return self._send_json({**summary, "settings": APP.db.get_settings()})
            except Exception as exc:
                return self._send_json({"detail": str(exc)}, 400)
        if path.startswith("/api/profiles/") and path.endswith("/switch"):
            pid = unquote(path[len("/api/profiles/"):-len("/switch")])
            act = APP.db.switch_profile(pid)
            if not act:
                return self._send_json({"detail": "Perfil no encontrado"}, 404)
            APP.invalidate_radio_caches()
            return self._send_json({"active_profile": act, "profiles": APP.db.list_profiles(), "settings": APP.db.get_settings()})
        if path == "/api/likes/toggle":
            return self._send_json({"track_id": body.get("id"), "is_liked": APP.db.toggle_like(body)})
        if path == "/api/playlists":
            return self._send_json({"playlist": APP.db.create_playlist(body.get("name", "Playlist"), body.get("description", ""))})
        if path.startswith("/api/playlists/") and path.endswith("/tracks/batch"):
            pid = unquote(path[len("/api/playlists/"):-len("/tracks/batch")])
            raw_tracks = body.get("tracks") or []
            if not raw_tracks:
                return self._send_json({"detail": "Lista vacía"}, 400)
            pl = APP.db.add_playlist_tracks_batch(pid, raw_tracks[:300])
            if not pl:
                return self._send_json({"detail": "No encontrada"}, 404)
            return self._send_json({"playlist": pl, "added_count": len(raw_tracks[:300])})
        if path.startswith("/api/playlists/") and path.endswith("/tracks"):
            pid = unquote(path[len("/api/playlists/"):-len("/tracks")])
            pl = APP.db.add_playlist_track(pid, body)
            if not pl:
                return self._send_json({"detail": "No encontrada"}, 404)
            auto_q = False
            if pl.get("auto_offline"):
                stored = APP.db.get_track(str(body.get("id") or "")) or body
                if not stored.get("is_downloaded") and not stored.get("local_path"):
                    APP.start_download(stored)
                    auto_q = True
            return self._send_json({"playlist": pl, "auto_download_queued": auto_q})
        if path.startswith("/api/playlists/") and path.endswith("/offline"):
            pid = unquote(path[len("/api/playlists/"):-len("/offline")])
            enabled = bool(body.get("enabled", True))
            pl = APP.db.set_playlist_auto_offline(pid, enabled)
            if not pl:
                return self._send_json({"detail": "No encontrada"}, 404)
            queued = 0
            if enabled:
                for tr in pl.get("tracks") or []:
                    if not tr.get("is_downloaded") and not tr.get("local_path"):
                        APP.start_download(tr)
                        queued += 1
            return self._send_json({"playlist": pl, "queued_downloads": queued})
        if path == "/api/downloads/start":
            job = APP.start_download(body.get("track") or {})
            return self._send_json({"job": job})
        if path.startswith("/api/downloads/retry/"):
            tid = unquote(path[len("/api/downloads/retry/"):])
            tr = APP.db.get_track(tid)
            if not tr:
                return self._send_json({"detail": "Canción no encontrada"}, 404)
            APP.jobs.pop(tid, None)
            return self._send_json({"job": APP.start_download(tr)})
        if path == "/api/downloads/open-folder":
            if APP.bridge is not None:
                APP.bridge.showToast("Tus descargas están en Música/DSoundPro")
            return self._send_json({"opened": False, "path": "Música/DSoundPro (almacenamiento del teléfono)"})
        if path == "/api/settings":
            saved = APP.db.save_settings(body)
            if any(k in body for k in ("telemetry_enabled", "telemetry_dsn")):
                configure_mobile_telemetry(
                    enabled=bool(saved.get("telemetry_enabled", False)),
                    dsn=str(saved.get("telemetry_dsn") or ""),
                    install_id=str(saved.get("telemetry_install_id") or ""),
                )
            return self._send_json({"settings": saved, "telemetry_status": get_mobile_telemetry_status()})
        if path == "/api/telemetry/event":
            eid = capture_mobile_frontend_event(body or {})
            return self._send_json({"accepted": True, "forwarded": bool(eid), "event_id": eid, "category": (body or {}).get("category", "js_runtime")})
        if path == "/api/telemetry/report":
            yt_ver = getattr(getattr(yt_dlp, "version", None), "__version__", "desconocida")
            cache_st = APP.audio_cache_stats()
            diag = {
                "platform": "Android",
                "version": APP_VERSION,
                "yt_dlp_version": yt_ver,
                "ffmpeg_available": False,
                "downloads_count": len(APP.db.get_downloads()),
                "audio_cache_mb_used": cache_st["mb"],
            }
            eid = capture_mobile_bug_report(
                category=str((body or {}).get("category") or "other"),
                description=str((body or {}).get("description") or ""),
                diagnostics=diag,
                breadcrumbs=(body or {}).get("breadcrumbs") or [],
                client_meta=(body or {}).get("client_meta") or {},
            )
            return self._send_json({"accepted": True, "forwarded": bool(eid), "event_id": eid, "diagnostics_attached": True})
        if path == "/api/telemetry/test":
            st = APP.db.get_settings()
            configure_mobile_telemetry(
                enabled=bool(st.get("telemetry_enabled", False)),
                dsn=str(st.get("telemetry_dsn") or ""),
                install_id=str(st.get("telemetry_install_id") or ""),
            )
            return self._send_json(send_mobile_test_event())

        self._send_json({"detail": "Not found"}, 404)

    def _handle_upload(self) -> None:
        assert APP is not None
        ctype = self.headers.get("Content-Type") or ""
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_AUDIO_UPLOAD_BYTES + 1024 * 1024:
            return self._send_json({"detail": "Archivo supera el límite de 50 MB."}, 413)
        raw = self.rfile.read(length) if length > 0 else b""
        msg = BytesParser(policy=email_default_policy).parsebytes(
            f"Content-Type: {ctype}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + raw
        )
        imported = []
        if msg.is_multipart():
            for part in msg.iter_parts():
                fname = part.get_filename()
                if fname:
                    payload = part.get_payload(decode=True) or b""
                    saved = APP.import_local_file(fname, payload)
                    if saved:
                        imported.append(saved)
        self._send_json({"imported": imported, "count": len(imported)})

    def do_PUT(self) -> None:
        assert APP is not None
        path = urlparse(self.path).path
        body = self._read_json()
        if path == "/api/local/folders":
            raw_folders = body.get("folders")
            if not isinstance(raw_folders, list):
                return self._send_json({"detail": "Lista de carpetas inválida"}, 400)
            cleaned = [str(f).strip().rstrip("/\\") for f in raw_folders if str(f).strip()]
            APP.db.save_settings({
                "local_music_folders": cleaned,
                "local_music_folders_configured": True,
            })
            scan_res = APP.scan_device_music_filtered()
            return self._send_json({
                "selected_folders": cleaned,
                **scan_res,
            })
        if path.startswith("/api/playlists/") and path.endswith("/reorder"):
            pid = unquote(path[len("/api/playlists/"):-len("/reorder")])
            pl = APP.db.reorder_playlist_tracks(pid, body.get("track_ids") or [])
            return self._send_json({"playlist": pl}) if pl else self._send_json({"detail": "No encontrada"}, 404)
        if path.startswith("/api/playlists/"):
            pid = unquote(path[len("/api/playlists/"):])
            pl = APP.db.update_playlist(pid, body.get("name", ""), body.get("description", ""))
            return self._send_json({"playlist": pl}) if pl else self._send_json({"detail": "No encontrada"}, 404)
        if path.startswith("/api/profiles/"):
            pid = unquote(path[len("/api/profiles/"):])
            up = APP.db.update_profile(pid, body.get("name", ""), body.get("avatar_color", ""))
            return self._send_json({"profile": up, "profiles": APP.db.list_profiles()}) if up else self._send_json({"detail": "No encontrado"}, 404)
        if path.startswith("/api/tracks/") and path.endswith("/metadata"):
            tid = unquote(path[len("/api/tracks/"):-len("/metadata")])
            up = APP.db.update_track_metadata(tid, body.get("title", ""), body.get("artist", ""), body.get("album", ""))
            return self._send_json({"track": up}) if up else self._send_json({"detail": "No encontrada"}, 404)
        self._send_json({"detail": "Not found"}, 404)

    def do_DELETE(self) -> None:
        assert APP is not None
        path = urlparse(self.path).path
        if path.startswith("/api/playlists/") and "/tracks/" in path:
            rest = path[len("/api/playlists/"):]
            pid, tid = rest.split("/tracks/", 1)
            pl = APP.db.remove_playlist_track(unquote(pid), unquote(tid))
            return self._send_json({"playlist": pl})
        if path.startswith("/api/playlists/"):
            pid = unquote(path[len("/api/playlists/"):])
            APP.db.delete_playlist(pid)
            return self._send_json({"deleted": True})
        if path.startswith("/api/profiles/"):
            pid = unquote(path[len("/api/profiles/"):])
            if pid == "default":
                return self._send_json({"detail": "No se puede eliminar Principal"}, 400)
            ok = APP.db.delete_profile(pid)
            if not ok:
                return self._send_json({"detail": "No encontrado"}, 404)
            APP.invalidate_radio_caches()
            return self._send_json({"deleted": True, "profiles": APP.db.list_profiles(), "settings": APP.db.get_settings()})
        if path.startswith("/api/downloads/job/"):
            tid = unquote(path[len("/api/downloads/job/"):])
            job = APP.jobs.get(tid)
            if job and job.get("status") in ("queued", "downloading", "converting", "tagging"):
                return self._send_json({"dismissed": False, "jobs": sorted(APP.jobs.values(), key=lambda j: j.get("started_at", 0), reverse=True)})
            removed = APP.jobs.pop(tid, None) is not None
            return self._send_json({"dismissed": removed, "jobs": sorted(APP.jobs.values(), key=lambda j: j.get("started_at", 0), reverse=True)})
        if path.startswith("/api/downloads/"):
            tid = unquote(path[len("/api/downloads/"):])
            t = APP.db.get_track(tid)
            if t and t.get("local_path"):
                lp_obj = Path(t["local_path"])
                if _is_path_within(lp_obj, (APP.downloads_dir, APP.uploads_dir)):
                    try:
                        lp_obj.unlink(missing_ok=True)
                    except Exception:
                        pass
            if t and t.get("is_local_import"):
                APP.db.delete_local_track(tid)
            else:
                APP.db.remove_download(tid)
            APP.jobs.pop(tid, None)
            return self._send_json({"deleted": True})
        self._send_json({"detail": "Not found"}, 404)


def start_server(files_dir: str, static_dir: str, port: int = 8765, bridge: Any = None) -> None:
    global APP, _SERVER_STARTED
    if _SERVER_STARTED:
        return
    _SERVER_STARTED = True
    APP = MobileAppState(Path(files_dir), Path(static_dir), bridge)
    st = APP.db.get_settings()
    configure_mobile_telemetry(
        enabled=bool(st.get("telemetry_enabled", False)),
        dsn=str(st.get("telemetry_dsn") or ""),
        install_id=str(st.get("telemetry_install_id") or ""),
    )
    server = ThreadingHTTPServer(("127.0.0.1", int(port)), DSoundHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=_get_yt_dlp, daemon=True).start()
    threading.Thread(target=APP.maybe_auto_update_ytdlp, daemon=True).start()
