"""DSoundPro Embedded Android Python Backend (100% Pure Python for Chaquopy).

Runs a lightweight multithreaded HTTP server on 127.0.0.1:8765 powering the full
Spotify-style DSoundPro UI, full-length streaming with HTTP Range 206, synced lyrics,
SQLite library/playlists, and universal M4A/MP3 downloads exported directly to
Android's public Music/DSoundPro/ folder with embedded cover art & metadata.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import random
import re
import shutil
import socket
import sqlite3
import tempfile
import threading
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from email.parser import BytesParser
from email.policy import default as email_default_policy
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

import requests
import yt_dlp
from mutagen import File as MutagenFile
from mutagen.id3 import APIC, COMM, ID3, TALB, TIT2, TPE1, error as ID3Error
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover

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

_SERVER_STARTED = False
_DB_LOCK = threading.RLock()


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
        self.db_path = db_path
        self._init_schema()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.db_path), check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL;")
        c.execute("PRAGMA foreign_keys=ON;")
        return c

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
                """
            )
            cnt = c.execute("SELECT COUNT(*) FROM playlists").fetchone()[0]
            if cnt == 0:
                now = time.time()
                c.executemany(
                    "INSERT OR IGNORE INTO playlists VALUES (?, ?, ?, ?, ?, ?)",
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

    def mark_downloaded(self, tid: str, path: str, fmt: str, size: int) -> None:
        with _DB_LOCK, self._conn() as c:
            c.execute(
                "UPDATE tracks SET local_path=?, file_format=?, file_size=?, is_downloaded=1, updated_at=? WHERE id=?",
                (path, fmt, size, time.time(), tid),
            )

    def remove_download(self, tid: str) -> None:
        with _DB_LOCK, self._conn() as c:
            c.execute("UPDATE tracks SET local_path='', file_format='', file_size=0, is_downloaded=0, updated_at=? WHERE id=?", (time.time(), tid))

    def delete_local_track(self, tid: str) -> None:
        with _DB_LOCK, self._conn() as c:
            c.execute("DELETE FROM tracks WHERE id=? AND is_local_import=1", (tid,))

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
                return False
            c.execute("INSERT INTO likes VALUES (?, ?)", (tid, time.time()))
            return True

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
            pl["cover_url"] = next((t["cover_url"] for t in tracks if t.get("cover_url")), "")
            return pl

    def create_playlist(self, name: str, desc: str = "") -> dict[str, Any]:
        pid = f"pl-{uuid.uuid4().hex[:10]}"
        now = time.time()
        grads = [
            "linear-gradient(135deg, #1ed760 0%, #0d5c2e 100%)",
            "linear-gradient(135deg, #ec4899 0%, #6d28d9 100%)",
            "linear-gradient(135deg, #06b6d4 0%, #1d4ed8 100%)",
        ]
        with _DB_LOCK, self._conn() as c:
            c.execute("INSERT INTO playlists VALUES (?, ?, ?, ?, ?, ?)", (pid, name.strip() or "Playlist", desc.strip(), grads[int(now) % len(grads)], now, now))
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
        return self.get_playlist(pid)

    def remove_playlist_track(self, pid: str, tid: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._conn() as c:
            c.execute("DELETE FROM playlist_tracks WHERE playlist_id=? AND track_id=?", (pid, tid))
        return self.get_playlist(pid)

    def get_lyrics_cache(self, tid: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._conn() as c:
            r = c.execute("SELECT synced_lyrics, plain_lyrics FROM lyrics_cache WHERE track_id=?", (tid,)).fetchone()
            return dict(r) if r else None

    def save_lyrics_cache(self, tid: str, synced: str, plain: str) -> None:
        with _DB_LOCK, self._conn() as c:
            c.execute("INSERT OR REPLACE INTO lyrics_cache VALUES (?, ?, ?, ?)", (tid, synced, plain, time.time()))

    def get_taste_profile(self) -> dict[str, Any]:
        with _DB_LOCK, self._conn() as c:
            artist_rows = c.execute(
                """
                SELECT DISTINCT t.artist FROM tracks t JOIN likes l ON l.track_id = t.id
                UNION
                SELECT artist FROM (
                    SELECT artist FROM tracks WHERE play_count >= 2 ORDER BY play_count DESC LIMIT 30
                )
                """
            ).fetchall()
            recent_rows = c.execute(
                "SELECT track_id FROM play_history ORDER BY played_at DESC LIMIT 30"
            ).fetchall()
        liked_artists = {k for r in artist_rows if (k := _norm_artist_key(r["artist"] or ""))}
        return {
            "liked_artists": liked_artists,
            "recent_track_ids": {str(r["track_id"]) for r in recent_rows},
        }

    def get_settings(self) -> dict[str, Any]:
        defaults: dict[str, Any] = {
            "download_format": "m4a",
            "download_bitrate": "256",
            "eq_preset": "Flat",
            "eq_gains": [0, 0, 0, 0, 0],
            "autoplay_radio": True,
            "theme_color": "indigo",
            "dynamic_ambient": False,
        }
        with _DB_LOCK, self._conn() as c:
            for r in c.execute("SELECT key, value FROM settings").fetchall():
                try:
                    defaults[r["key"]] = json.loads(r["value"])
                except Exception:
                    defaults[r["key"]] = r["value"]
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
        for d in (self.downloads_dir, self.uploads_dir, self.covers_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.db = MobileDB(files_dir / "dsoundpro.db")
        self.bridge = bridge
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.home_cache: dict[str, Any] = {}
        self.stream_cache: dict[str, dict[str, Any]] = {}
        self.radio_cache: dict[str, dict[str, Any]] = {}
        self.jobs: dict[str, dict[str, Any]] = {}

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
        target = q if is_url else f"ytsearch{limit}:{q}"
        opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True, "noplaylist": not is_url}
        out = []
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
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
            with yt_dlp.YoutubeDL(opts) as ydl:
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
            taste_b = 0.18 if (item["artist_key"] and item["artist_key"] in liked_artists) else 0.0
            rec_p = -0.45 if str(item["track"]["id"]) in recent_ids else 0.0
            item["base_score"] = base + consensus + pop + taste_b + rec_p + random.uniform(0.0, 0.16)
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

    def resolve_stream(self, track: dict[str, Any]) -> dict[str, Any]:
        tid = str(track["id"])
        cached = self.stream_cache.get(tid)
        if cached and time.time() < cached["exp"]:
            return cached
        ytid = (track.get("youtube_id") or "").strip()
        if not ytid and tid.startswith("yt_"):
            ytid = tid[3:]
        target = f"https://www.youtube.com/watch?v={ytid}" if ytid else f"ytsearch1:{track.get('artist', '')} - {track.get('title', '')} official audio"
        opts = {"format": "bestaudio[ext=m4a]/bestaudio/best", "quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True, "geo_bypass": True}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target, download=False)
                if info and "entries" in info:
                    entries = [e for e in (info.get("entries") or []) if e]
                    info = entries[0] if entries else None
                if not info:
                    raise RuntimeError("Sin fuente de audio")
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
                self.stream_cache[tid] = res
                return res
        except Exception as exc:
            if track.get("preview_url"):
                return {"url": track["preview_url"], "mime": "audio/mpeg", "headers": {"User-Agent": USER_AGENT}, "exp": time.time() + 600}
            raise RuntimeError(str(exc)) from exc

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
        return job

    def _run_download(self, track: dict[str, Any], job: dict[str, Any]) -> None:
        tid = track["id"]
        try:
            job["status"] = "downloading"
            job["progress"] = 10
            job["message"] = "Descargando audio de alta calidad..."
            ytid = (track.get("youtube_id") or "").strip()
            if not ytid and tid.startswith("yt_"):
                ytid = tid[3:]
            target = f"https://www.youtube.com/watch?v={ytid}" if ytid else f"ytsearch1:{track.get('artist', '')} - {track.get('title', '')} official audio"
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
                with yt_dlp.YoutubeDL(opts) as ydl:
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
                if track.get("cover_url") and track["cover_url"].startswith("http"):
                    try:
                        cr = self.session.get(track["cover_url"], timeout=8)
                        if cr.status_code == 200:
                            cover_bytes = cr.content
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


APP: MobileAppState | None = None


class DSoundHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send_json(self, obj: Any, status: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(raw)

    def _send_bytes(self, data: bytes, mime: str, status: int = 200, extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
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
        self.send_header("Access-Control-Allow-Origin", "*")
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
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Range")
        self.end_headers()

    def do_GET(self) -> None:
        assert APP is not None
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/health":
            return self._send_json({"status": "ok", "app": "DSoundPro Android"})
        if path == "/api/home":
            return self._send_json(APP.get_home())
        if path == "/api/search":
            q = (qs.get("q") or [""])[0]
            mode = (qs.get("mode") or ["all"])[0]
            return self._send_json(APP.search(q, mode))
        if path == "/api/likes":
            return self._send_json({"tracks": APP.db.get_likes()})
        if path == "/api/history":
            return self._send_json({"recently_played": APP.db.get_recent(30), "most_played": APP.db.get_most_played(16)})
        if path == "/api/playlists":
            return self._send_json({"playlists": APP.db.list_playlists()})
        if path.startswith("/api/playlists/"):
            pid = unquote(path[len("/api/playlists/"):])
            pl = APP.db.get_playlist(pid)
            return self._send_json({"playlist": pl}) if pl else self._send_json({"detail": "No encontrada"}, 404)
        if path == "/api/downloads":
            return self._send_json({"tracks": APP.db.get_downloads(), "jobs": sorted(APP.jobs.values(), key=lambda j: j.get("started_at", 0), reverse=True), "downloads_dir": "Música/DSoundPro (en tu teléfono)"})
        if path.startswith("/api/downloads/status/"):
            tid = unquote(path[len("/api/downloads/status/"):])
            return self._send_json({"job": APP.jobs.get(tid), "track": APP.db.get_track(tid)})
        if path.startswith("/api/downloads/") and path.endswith("/file"):
            tid = unquote(path[len("/api/downloads/"):-len("/file")])
            t = APP.db.get_track(tid)
            if not t or not t.get("local_path"):
                return self._send_json({"detail": "No descargado"}, 404)
            return self._serve_file_with_range(Path(t["local_path"]), as_attachment=True)
        if path.startswith("/api/lyrics/"):
            tid = unquote(path[len("/api/lyrics/"):])
            t = APP.db.get_track(tid) or {"id": tid, "title": (qs.get("title") or [""])[0], "artist": (qs.get("artist") or [""])[0]}
            return self._send_json(APP.get_lyrics(t))
        if path.startswith("/api/stream/"):
            tid = unquote(path[len("/api/stream/"):])
            return self._handle_stream(tid)
        if path == "/api/settings":
            return self._send_json({"settings": APP.db.get_settings()})
        if path == "/api/network/info":
            ip = get_local_ip()
            return self._send_json({"local_url": "http://127.0.0.1:8765", "mobile_url": f"http://{ip}:8765", "ip": ip, "port": 8765, "downloads_dir": "Música/DSoundPro"})
        if path == "/api/network/qr":
            svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><rect width="200" height="200" fill="#121212"/><text x="100" y="95" fill="#1ed760" font-size="16" font-weight="bold" text-anchor="middle" font-family="sans-serif">DSoundPro Móvil</text><text x="100" y="120" fill="#ffffff" font-size="12" text-anchor="middle" font-family="sans-serif">Ya estás en la App Android</text></svg>'
            return self._send_bytes(svg.encode("utf-8"), "image/svg+xml")
        if path.startswith("/api/covers/"):
            fname = Path(unquote(path[len("/api/covers/"):])).name
            return self._serve_file_with_range(APP.covers_dir / fname)

        # Static SPA & PWA
        if path == "/":
            return self._serve_file_with_range(APP.static_dir / "index.html")
        if path == "/manifest.json":
            return self._serve_file_with_range(APP.static_dir / "manifest.json")
        if path == "/sw.js":
            return self._serve_file_with_range(APP.static_dir / "sw.js")
        if path.startswith("/static/"):
            rel = unquote(path[len("/static/"):]).lstrip("/")
            return self._serve_file_with_range(APP.static_dir / rel)

        self._send_json({"detail": "Not found"}, 404)

    def _handle_stream(self, tid: str) -> None:
        assert APP is not None
        track = APP.db.get_track(tid)
        if not track:
            return self._send_json({"detail": "Canción no encontrada"}, 404)
        lp = track.get("local_path") or ""
        if lp and Path(lp).is_file():
            return self._serve_file_with_range(Path(lp))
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
                APP.stream_cache.pop(tid, None)
                resolved = APP.resolve_stream(track)
                hdrs = dict(resolved.get("headers") or {})
                if self.headers.get("Range"):
                    hdrs["Range"] = self.headers["Range"]
                up = APP.session.get(resolved["url"], headers=hdrs, stream=True, timeout=25)

            self.send_response(up.status_code)
            self.send_header("Content-Type", up.headers.get("Content-Type") or resolved.get("mime") or "audio/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Access-Control-Allow-Origin", "*")
            for h in ("Content-Length", "Content-Range"):
                if up.headers.get(h):
                    self.send_header(h, up.headers[h])
            self.end_headers()
            try:
                for chunk in up.iter_content(chunk_size=65536):
                    if chunk:
                        self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                up.close()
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

        body = self._read_json()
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
        if path == "/api/tracks/prepare":
            return self._send_json({"track": APP.db.upsert_track(body)})
        if path == "/api/tracks/play":
            return self._send_json({"track": APP.db.record_play(body)})
        if path == "/api/likes/toggle":
            return self._send_json({"track_id": body.get("id"), "is_liked": APP.db.toggle_like(body)})
        if path == "/api/playlists":
            return self._send_json({"playlist": APP.db.create_playlist(body.get("name", "Playlist"), body.get("description", ""))})
        if path.startswith("/api/playlists/") and path.endswith("/tracks"):
            pid = unquote(path[len("/api/playlists/"):-len("/tracks")])
            pl = APP.db.add_playlist_track(pid, body)
            return self._send_json({"playlist": pl}) if pl else self._send_json({"detail": "No encontrada"}, 404)
        if path == "/api/downloads/start":
            job = APP.start_download(body.get("track") or {})
            return self._send_json({"job": job})
        if path == "/api/downloads/open-folder":
            if APP.bridge is not None:
                APP.bridge.showToast("Tus descargas están en Música/DSoundPro")
            return self._send_json({"opened": False, "path": "Música/DSoundPro (almacenamiento del teléfono)"})
        if path == "/api/settings":
            return self._send_json({"settings": APP.db.save_settings(body)})

        self._send_json({"detail": "Not found"}, 404)

    def _handle_upload(self) -> None:
        assert APP is not None
        ctype = self.headers.get("Content-Type") or ""
        length = int(self.headers.get("Content-Length") or 0)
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
        if path.startswith("/api/playlists/"):
            pid = unquote(path[len("/api/playlists/"):])
            pl = APP.db.update_playlist(pid, body.get("name", ""), body.get("description", ""))
            return self._send_json({"playlist": pl}) if pl else self._send_json({"detail": "No encontrada"}, 404)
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
        if path.startswith("/api/downloads/"):
            tid = unquote(path[len("/api/downloads/"):])
            t = APP.db.get_track(tid)
            if t and t.get("local_path"):
                try:
                    Path(t["local_path"]).unlink(missing_ok=True)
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
    server = ThreadingHTTPServer(("127.0.0.1", int(port)), DSoundHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
