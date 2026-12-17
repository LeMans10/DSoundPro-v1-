"""SQLite persistence layer for DSoundPro."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import unicodedata
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .config import DB_PATH, ensure_directories
from .security import sanitize_gradient, sanitize_hex_color

_DB_LOCK = threading.RLock()

_ARTIST_SPLIT_RE = re.compile(
    r"\s*(?:,|&|;|/|\bfeat\.?\b|\bft\.?\b|\bfeaturing\b|\bwith\b|\bx\b)\s*",
    re.IGNORECASE,
)


def _normalize_artist_key(artist: str) -> str:
    raw = unicodedata.normalize("NFKD", (artist or "").lower())
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    raw = raw.replace(" - topic", "").strip()
    primary = _ARTIST_SPLIT_RE.split(raw)[0] if raw else ""
    primary = re.sub(r"^(?:official\s+)|(?:\s*(?:official|vevo))$", "", primary).strip()
    return re.sub(r"[^a-z0-9]+", "", primary)


class Database:
    """Thread-safe SQLite database with multi-profile isolation, taste learning, and backup."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        ensure_directories()
        self.default_db_path = Path(db_path)
        self.base_dir = self.default_db_path.parent
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.profiles_dir = self.base_dir / "profiles"
        self.profiles_file = self.base_dir / "profiles.json"
        self.db_path = self.default_db_path
        self._load_or_init_profiles()
        self._init_schema()

    # --- Multi-Profile Registry (isolated SQLite file per profile) ---

    def _read_profiles_registry(self) -> dict[str, Any]:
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
                profiles = data.get("profiles") or []
                if isinstance(profiles, list) and profiles:
                    if not any(p.get("id") == "default" for p in profiles):
                        profiles.insert(0, default_entry)
                    active_id = str(data.get("active_id") or "default")
                    if not any(p.get("id") == active_id for p in profiles):
                        active_id = "default"
                    return {"active_id": active_id, "profiles": profiles}
            except Exception:
                pass
        return {"active_id": "default", "profiles": [default_entry]}

    def _write_profiles_registry(self, registry: dict[str, Any]) -> None:
        self.profiles_file.write_text(
            json.dumps(registry, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _profile_db_path(self, profile: dict[str, Any]) -> Path:
        if profile.get("id") == "default":
            return self.default_db_path
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        fname = profile.get("db_file") or f"{profile['id']}.db"
        return self.profiles_dir / Path(fname).name

    def _load_or_init_profiles(self) -> None:
        with _DB_LOCK:
            reg = self._read_profiles_registry()
            if not self.profiles_file.is_file():
                self._write_profiles_registry(reg)
            active = next(
                (p for p in reg["profiles"] if p["id"] == reg["active_id"]),
                reg["profiles"][0],
            )
            self.active_profile_id = active["id"]
            self.db_path = self._profile_db_path(active)

    def list_profiles(self) -> dict[str, Any]:
        with _DB_LOCK:
            reg = self._read_profiles_registry()
            return {
                "active_id": self.active_profile_id,
                "profiles": reg["profiles"],
            }

    def get_active_profile(self) -> dict[str, Any]:
        with _DB_LOCK:
            reg = self._read_profiles_registry()
            return next(
                (p for p in reg["profiles"] if p["id"] == self.active_profile_id),
                reg["profiles"][0],
            )

    def create_profile(self, name: str, avatar_color: str = "#1e4fa3") -> dict[str, Any]:
        clean_name = (name or "").strip()[:40] or "Nuevo Perfil"
        pid = f"prof_{uuid.uuid4().hex[:8]}"
        entry = {
            "id": pid,
            "name": clean_name,
            "avatar_color": sanitize_hex_color(avatar_color, "#1e4fa3"),
            "db_file": f"{pid}.db",
            "created_at": time.time(),
        }
        with _DB_LOCK:
            reg = self._read_profiles_registry()
            reg["profiles"].append(entry)
            self._write_profiles_registry(reg)
        return entry

    def update_profile(
        self, profile_id: str, name: str, avatar_color: str = ""
    ) -> dict[str, Any] | None:
        with _DB_LOCK:
            reg = self._read_profiles_registry()
            for p in reg["profiles"]:
                if p["id"] == profile_id:
                    if (name or "").strip():
                        p["name"] = name.strip()[:40]
                    if (avatar_color or "").strip():
                        p["avatar_color"] = sanitize_hex_color(avatar_color, p.get("avatar_color", "#1e4fa3"))
                    self._write_profiles_registry(reg)
                    return p
        return None

    def switch_profile(self, profile_id: str) -> dict[str, Any] | None:
        with _DB_LOCK:
            reg = self._read_profiles_registry()
            target = next((p for p in reg["profiles"] if p["id"] == profile_id), None)
            if not target:
                return None
            reg["active_id"] = target["id"]
            self._write_profiles_registry(reg)
            self.active_profile_id = target["id"]
            self.db_path = self._profile_db_path(target)
            self.close()
            self._init_schema()
            return target

    def delete_profile(self, profile_id: str) -> bool:
        if profile_id == "default":
            return False
        with _DB_LOCK:
            reg = self._read_profiles_registry()
            target = next((p for p in reg["profiles"] if p["id"] == profile_id), None)
            if not target:
                return False
            reg["profiles"] = [p for p in reg["profiles"] if p["id"] != profile_id]
            if self.active_profile_id == profile_id:
                reg["active_id"] = "default"
                self.active_profile_id = "default"
                self.db_path = self.default_db_path
                self.close()
                self._init_schema()
            self._write_profiles_registry(reg)
            db_file = self._profile_db_path(target)
            for suffix in ("", "-wal", "-shm"):
                p = Path(str(db_file) + suffix)
                try:
                    if p.exists():
                        p.unlink()
                except OSError:
                    pass
            return True

    def close(self) -> None:
        with _DB_LOCK:
            conn = getattr(self, "_shared_conn", None)
            if conn is not None:
                try:
                    conn.close()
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
        conn = getattr(self, "_shared_conn", None)
        conn_path = getattr(self, "_shared_conn_path", None)
        if conn is not None and conn_path == self.db_path:
            return conn
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA temp_store=MEMORY;")
        self._shared_conn = conn
        self._shared_conn_path = self.db_path
        return conn

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with _DB_LOCK:
            conn = self._get_shared_conn()
            with conn:
                yield conn

    def _init_schema(self) -> None:
        with _DB_LOCK, self._connect() as conn:
            conn.executescript(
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

                CREATE INDEX IF NOT EXISTS idx_history_played_at ON play_history(played_at DESC);
                CREATE INDEX IF NOT EXISTS idx_tracks_downloaded ON tracks(is_downloaded);
                CREATE INDEX IF NOT EXISTS idx_playlist_pos ON playlist_tracks(playlist_id, position);
                CREATE INDEX IF NOT EXISTS idx_affinity_score ON artist_affinity(score DESC);
                """
            )
            try:
                conn.execute("ALTER TABLE playlists ADD COLUMN auto_offline INTEGER DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            # Default starter playlists if none exist
            count = conn.execute("SELECT COUNT(*) FROM playlists").fetchone()[0]
            if count == 0:
                now = time.time()
                starter_playlists = [
                    (
                        "pl-favorites-mix",
                        "Mi Mix Diario",
                        "Tus canciones guardadas para cualquier momento del día.",
                        "linear-gradient(135deg, #1ed760 0%, #0e7a57 55%, #121212 100%)",
                        now,
                        now,
                    ),
                    (
                        "pl-focus-mode",
                        "Modo Enfoque & Chill",
                        "Beats suaves y música ideal para estudiar o programar.",
                        "linear-gradient(135deg, #6366f1 0%, #3b0764 100%)",
                        now,
                        now,
                    ),
                ]
                conn.executemany(
                    """
                    INSERT OR IGNORE INTO playlists (id, name, description, cover_gradient, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    starter_playlists,
                )

    def _row_to_track(self, row: sqlite3.Row, liked_ids: set[str] | None = None) -> dict[str, Any]:
        d = dict(row)
        local_path = d.get("local_path") or ""
        file_exists = bool(local_path and Path(local_path).is_file())
        d["is_downloaded"] = bool(d.get("is_downloaded") and file_exists)
        d["is_local_import"] = bool(d.get("is_local_import") and file_exists)
        d["has_local_file"] = file_exists
        if liked_ids is not None:
            d["is_liked"] = d["id"] in liked_ids
        return d

    def get_liked_ids(self) -> set[str]:
        with _DB_LOCK, self._connect() as conn:
            rows = conn.execute("SELECT track_id FROM likes").fetchall()
            return {r["track_id"] for r in rows}

    def upsert_track(self, track: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        track_id = str(track["id"])
        with _DB_LOCK, self._connect() as conn:
            existing = conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
            if existing:
                conn.execute(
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
                        track.get("title", ""),
                        track.get("artist", ""),
                        track.get("album", ""),
                        int(track.get("duration") or 0),
                        int(track.get("duration") or 0),
                        track.get("cover_url", ""),
                        track.get("youtube_id", ""),
                        track.get("preview_url", ""),
                        now,
                        track_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO tracks (
                        id, title, artist, album, duration, cover_url, source,
                        youtube_id, preview_url, local_path, file_format, file_size,
                        is_downloaded, is_local_import, play_count, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        track_id,
                        track.get("title") or "Sin título",
                        track.get("artist") or "Artista desconocido",
                        track.get("album") or "",
                        int(track.get("duration") or 0),
                        track.get("cover_url") or "",
                        track.get("source") or "online",
                        track.get("youtube_id") or "",
                        track.get("preview_url") or "",
                        track.get("local_path") or "",
                        track.get("file_format") or "",
                        int(track.get("file_size") or 0),
                        1 if track.get("is_downloaded") else 0,
                        1 if track.get("is_local_import") else 0,
                        now,
                        now,
                    ),
                )
            row = conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
            liked_ids = self.get_liked_ids()
            return self._row_to_track(row, liked_ids)

    def get_track(self, track_id: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._connect() as conn:
            row = conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
            if not row:
                return None
            return self._row_to_track(row, self.get_liked_ids())

    def set_track_youtube_id(self, track_id: str, youtube_id: str, duration: int = 0) -> None:
        now = time.time()
        with _DB_LOCK, self._connect() as conn:
            conn.execute(
                """
                UPDATE tracks
                SET youtube_id = ?,
                    duration = CASE WHEN ? > 0 AND duration = 0 THEN ? ELSE duration END,
                    updated_at = ?
                WHERE id = ?
                """,
                (youtube_id, duration, duration, now, track_id),
            )

    def get_pinned_source(self, track_id: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._connect() as conn:
            row = conn.execute(
                "SELECT track_id, youtube_id, resolved_title, updated_at FROM pinned_sources WHERE track_id = ?",
                (track_id,),
            ).fetchone()
            return dict(row) if row else None

    def set_pinned_source(self, track_id: str, youtube_id: str, resolved_title: str = "") -> None:
        now = time.time()
        with _DB_LOCK, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO pinned_sources (track_id, youtube_id, resolved_title, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (track_id, youtube_id, resolved_title, now),
            )
            conn.execute(
                "UPDATE tracks SET youtube_id = ?, updated_at = ? WHERE id = ?",
                (youtube_id, now, track_id),
            )

    def update_track_metadata(
        self, track_id: str, title: str, artist: str, album: str = ""
    ) -> dict[str, Any] | None:
        now = time.time()
        clean_title = (title or "").strip()[:160]
        clean_artist = (artist or "").strip()[:160]
        clean_album = (album or "").strip()[:160]
        with _DB_LOCK, self._connect() as conn:
            row = conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
            if not row:
                return None
            conn.execute(
                """
                UPDATE tracks SET
                    title = CASE WHEN ? != '' THEN ? ELSE title END,
                    artist = CASE WHEN ? != '' THEN ? ELSE artist END,
                    album = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (clean_title, clean_title, clean_artist, clean_artist, clean_album, now, track_id),
            )
            updated = conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
            return self._row_to_track(updated, self.get_liked_ids()) if updated else None

    def mark_track_downloaded(
        self, track_id: str, local_path: str, file_format: str, file_size: int
    ) -> dict[str, Any] | None:
        now = time.time()
        with _DB_LOCK, self._connect() as conn:
            conn.execute(
                """
                UPDATE tracks
                SET local_path = ?, file_format = ?, file_size = ?,
                    is_downloaded = 1, updated_at = ?
                WHERE id = ?
                """,
                (local_path, file_format, file_size, now, track_id),
            )
            row = conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
            track_dict = self._row_to_track(row, self.get_liked_ids()) if row else None
        if track_dict:
            self.record_feedback(track_dict, "download")
        return track_dict

    def remove_download_flag(self, track_id: str) -> None:
        now = time.time()
        with _DB_LOCK, self._connect() as conn:
            conn.execute(
                """
                UPDATE tracks
                SET local_path = '', file_format = '', file_size = 0,
                    is_downloaded = 0, updated_at = ?
                WHERE id = ?
                """,
                (now, track_id),
            )

    def delete_local_track(self, track_id: str) -> None:
        with _DB_LOCK, self._connect() as conn:
            conn.execute("DELETE FROM tracks WHERE id = ? AND is_local_import = 1", (track_id,))

    def prune_unselected_local_tracks(self, allowed_folders: list[str] | None) -> int:
        """Remove scanned external Music tracks (id LIKE 'local:%') outside selected folders."""
        if allowed_folders is None:
            return 0
        norm_folders = [f.replace("\\", "/").rstrip("/").lower() for f in allowed_folders if f.strip()]
        removed = 0
        with _DB_LOCK, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, local_path FROM tracks WHERE id LIKE 'local:%' AND is_local_import = 1"
            ).fetchall()
            for r in rows:
                lp = str(r["local_path"] or "").replace("\\", "/")
                parent_low = (lp.rsplit("/", 1)[0] if "/" in lp else "").rstrip("/").lower()
                keep = any(parent_low == f or parent_low.startswith(f + "/") for f in norm_folders)
                if not keep:
                    conn.execute("DELETE FROM tracks WHERE id = ?", (r["id"],))
                    removed += 1
        return removed

    def get_downloaded_tracks(self) -> list[dict[str, Any]]:
        with _DB_LOCK, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM tracks
                WHERE is_downloaded = 1 OR is_local_import = 1
                ORDER BY updated_at DESC
                """
            ).fetchall()
            liked_ids = self.get_liked_ids()
            tracks = []
            for r in rows:
                t = self._row_to_track(r, liked_ids)
                if t["has_local_file"]:
                    tracks.append(t)
            return tracks

    def toggle_like(self, track: dict[str, Any]) -> bool:
        saved = self.upsert_track(track)
        track_id = saved["id"]
        with _DB_LOCK, self._connect() as conn:
            existing = conn.execute("SELECT 1 FROM likes WHERE track_id = ?", (track_id,)).fetchone()
            if existing:
                conn.execute("DELETE FROM likes WHERE track_id = ?", (track_id,))
                liked = False
            else:
                conn.execute(
                    "INSERT INTO likes (track_id, liked_at) VALUES (?, ?)",
                    (track_id, time.time()),
                )
                liked = True
        self.record_feedback(saved, "like" if liked else "unlike")
        return liked

    def get_liked_tracks(self) -> list[dict[str, Any]]:
        with _DB_LOCK, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT t.* FROM tracks t
                INNER JOIN likes l ON l.track_id = t.id
                ORDER BY l.liked_at DESC
                """
            ).fetchall()
            liked_ids = self.get_liked_ids()
            return [self._row_to_track(r, liked_ids) for r in rows]

    def record_play(self, track: dict[str, Any]) -> dict[str, Any]:
        saved = self.upsert_track(track)
        track_id = saved["id"]
        now = time.time()
        with _DB_LOCK, self._connect() as conn:
            conn.execute(
                "INSERT INTO play_history (track_id, played_at) VALUES (?, ?)",
                (track_id, now),
            )
            conn.execute(
                "UPDATE tracks SET play_count = play_count + 1, updated_at = ? WHERE id = ?",
                (now, track_id),
            )
            # Keep history tidy (latest 200 entries)
            conn.execute(
                """
                DELETE FROM play_history WHERE id NOT IN (
                    SELECT id FROM play_history ORDER BY played_at DESC LIMIT 200
                )
                """
            )
        return self.get_track(track_id) or saved

    def get_recently_played(self, limit: int = 16) -> list[dict[str, Any]]:
        with _DB_LOCK, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT t.*, MAX(h.played_at) AS last_played
                FROM play_history h
                INNER JOIN tracks t ON t.id = h.track_id
                GROUP BY t.id
                ORDER BY last_played DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            liked_ids = self.get_liked_ids()
            return [self._row_to_track(r, liked_ids) for r in rows]

    def get_most_played(self, limit: int = 12) -> list[dict[str, Any]]:
        with _DB_LOCK, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM tracks
                WHERE play_count > 0
                ORDER BY play_count DESC, updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            liked_ids = self.get_liked_ids()
            return [self._row_to_track(r, liked_ids) for r in rows]

    # --- Playlists ---

    def list_playlists(self) -> list[dict[str, Any]]:
        with _DB_LOCK, self._connect() as conn:
            rows = conn.execute("SELECT * FROM playlists ORDER BY created_at DESC").fetchall()
            result = []
            for r in rows:
                pl = dict(r)
                stats = conn.execute(
                    """
                    SELECT COUNT(*) AS cnt,
                           (SELECT t.cover_url FROM playlist_tracks pt2
                            JOIN tracks t ON t.id = pt2.track_id
                            WHERE pt2.playlist_id = ? AND t.cover_url != ''
                            ORDER BY pt2.position ASC LIMIT 1) AS first_cover
                    FROM playlist_tracks WHERE playlist_id = ?
                    """,
                    (pl["id"], pl["id"]),
                ).fetchone()
                pl["track_count"] = stats["cnt"] if stats else 0
                pl["cover_url"] = (stats["first_cover"] or "") if stats else ""
                pl["auto_offline"] = bool(pl.get("auto_offline"))
                tid_rows = conn.execute(
                    "SELECT track_id FROM playlist_tracks WHERE playlist_id = ? ORDER BY position ASC",
                    (pl["id"],),
                ).fetchall()
                pl["track_ids"] = [tr["track_id"] for tr in tid_rows]
                result.append(pl)
            return result

    def create_playlist(
        self, name: str, description: str = "", cover_gradient: str = ""
    ) -> dict[str, Any]:
        pl_id = f"pl-{uuid.uuid4().hex[:10]}"
        now = time.time()
        gradients = [
            "linear-gradient(135deg, #1ed760 0%, #0d5c2e 100%)",
            "linear-gradient(135deg, #ec4899 0%, #6d28d9 100%)",
            "linear-gradient(135deg, #06b6d4 0%, #1d4ed8 100%)",
            "linear-gradient(135deg, #f97316 0%, #b91c1c 100%)",
            "linear-gradient(135deg, #a855f7 0%, #3b0764 100%)",
        ]
        grad = sanitize_gradient(cover_gradient, gradients[int(now) % len(gradients)]) if cover_gradient else gradients[int(now) % len(gradients)]
        with _DB_LOCK, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO playlists (id, name, description, cover_gradient, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (pl_id, name.strip() or "Nueva Playlist", description.strip(), grad, now, now),
            )
        return self.get_playlist(pl_id)  # type: ignore[return-value]

    def get_playlist(self, playlist_id: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._connect() as conn:
            row = conn.execute("SELECT * FROM playlists WHERE id = ?", (playlist_id,)).fetchone()
            if not row:
                return None
            pl = dict(row)
            track_rows = conn.execute(
                """
                SELECT t.*, pt.added_at FROM playlist_tracks pt
                INNER JOIN tracks t ON t.id = pt.track_id
                WHERE pt.playlist_id = ?
                ORDER BY pt.position ASC, pt.added_at ASC
                """,
                (playlist_id,),
            ).fetchall()
            liked_ids = self.get_liked_ids()
            tracks = [self._row_to_track(r, liked_ids) for r in track_rows]
            pl["tracks"] = tracks
            pl["track_count"] = len(tracks)
            pl["auto_offline"] = bool(pl.get("auto_offline"))
            pl["cover_url"] = next((t["cover_url"] for t in tracks if t.get("cover_url")), "")
            return pl

    def set_playlist_auto_offline(self, playlist_id: str, enabled: bool) -> dict[str, Any] | None:
        now = time.time()
        with _DB_LOCK, self._connect() as conn:
            cur = conn.execute(
                "UPDATE playlists SET auto_offline = ?, updated_at = ? WHERE id = ?",
                (1 if enabled else 0, now, playlist_id),
            )
            if cur.rowcount == 0:
                return None
        return self.get_playlist(playlist_id)

    def get_listening_stats(self) -> dict[str, Any]:
        """Compute local private listening summary (hours, streak, top artists & tracks)."""
        with _DB_LOCK, self._connect() as conn:
            total_row = conn.execute(
                """
                SELECT COUNT(*) AS plays,
                       COALESCE(SUM(CASE WHEN t.duration > 0 THEN t.duration ELSE 195 END), 0) AS total_sec
                FROM play_history ph
                LEFT JOIN tracks t ON t.id = ph.track_id
                """
            ).fetchone()
            likes_cnt = int(conn.execute("SELECT COUNT(*) FROM likes").fetchone()[0])
            dl_cnt = int(
                conn.execute("SELECT COUNT(*) FROM tracks WHERE is_downloaded = 1 AND local_path != ''").fetchone()[0]
            )
            day_rows = conn.execute(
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

            top_artist_rows = conn.execute(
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

            top_track_rows = conn.execute(
                """
                SELECT t.*, COUNT(*) AS plays
                FROM play_history ph
                INNER JOIN tracks t ON t.id = ph.track_id
                GROUP BY ph.track_id
                ORDER BY plays DESC, MAX(ph.played_at) DESC
                LIMIT 5
                """
            ).fetchall()
            liked_ids = {r["track_id"] for r in conn.execute("SELECT track_id FROM likes").fetchall()}

        total_plays = int(total_row["plays"] or 0) if total_row else 0
        total_sec = int(total_row["total_sec"] or 0) if total_row else 0
        top_tracks = []
        for r in top_track_rows:
            d = self._row_to_track(r, liked_ids)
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
            "top_artists": [
                {"artist": r["artist"], "plays": int(r["plays"] or 0), "cover_url": r["cover_url"] or ""}
                for r in top_artist_rows
            ],
            "top_tracks": top_tracks,
        }

    def get_smart_playlists(self) -> list[dict[str, Any]]:
        """Generate dynamic local smart playlists (Top of the Month, Forgotten Favorites, Offline, Discoveries)."""
        now = time.time()
        month_ago = now - 30 * 86400
        two_weeks_ago = now - 14 * 86400
        with _DB_LOCK, self._connect() as conn:
            liked_ids = {r["track_id"] for r in conn.execute("SELECT track_id FROM likes").fetchall()}

            top_month_rows = conn.execute(
                """
                SELECT t.*, COUNT(*) AS recent_plays
                FROM play_history ph
                INNER JOIN tracks t ON t.id = ph.track_id
                WHERE ph.played_at >= ?
                GROUP BY ph.track_id
                ORDER BY recent_plays DESC, MAX(ph.played_at) DESC
                LIMIT 30
                """,
                (month_ago,),
            ).fetchall()

            forgotten_rows = conn.execute(
                """
                SELECT t.*, MAX(ph.played_at) AS last_played
                FROM likes l
                INNER JOIN tracks t ON t.id = l.track_id
                LEFT JOIN play_history ph ON ph.track_id = t.id
                GROUP BY t.id
                HAVING last_played IS NULL OR last_played < ?
                ORDER BY l.liked_at DESC
                LIMIT 30
                """,
                (two_weeks_ago,),
            ).fetchall()

            offline_rows = conn.execute(
                """
                SELECT * FROM tracks
                WHERE is_downloaded = 1 OR is_local_import = 1
                ORDER BY updated_at DESC
                LIMIT 100
                """
            ).fetchall()

            disc_rows = conn.execute(
                """
                SELECT * FROM tracks
                WHERE play_count BETWEEN 1 AND 2
                ORDER BY created_at DESC
                LIMIT 25
                """
            ).fetchall()

        top_month = [self._row_to_track(r, liked_ids) for r in top_month_rows]
        forgotten = [self._row_to_track(r, liked_ids) for r in forgotten_rows]
        offline = [
            t for t in (self._row_to_track(r, liked_ids) for r in offline_rows)
            if t.get("has_local_file") or t.get("is_downloaded")
        ]
        discoveries = [self._row_to_track(r, liked_ids) for r in disc_rows]

        return [
            {
                "id": "smart-top-month",
                "name": "Favoritas del Mes",
                "subtitle": "Tus más escuchadas de los últimos 30 días",
                "icon": "fa-fire",
                "gradient": "linear-gradient(135deg, #f97316 0%, #9a3412 100%)",
                "tracks": top_month,
            },
            {
                "id": "smart-forgotten",
                "name": "Olvidadas que te encantaban",
                "subtitle": "Me Gusta que no suenan hace semanas",
                "icon": "fa-clock-rotate-left",
                "gradient": "linear-gradient(135deg, #8b5cf6 0%, #3b0764 100%)",
                "tracks": forgotten,
            },
            {
                "id": "smart-offline",
                "name": "Listo para Viaje (Offline)",
                "subtitle": "Descargas e importaciones sin internet",
                "icon": "fa-plane-departure",
                "gradient": "linear-gradient(135deg, #10b981 0%, #064e3b 100%)",
                "tracks": offline,
            },
            {
                "id": "smart-discoveries",
                "name": "Descubrimientos Recientes",
                "subtitle": "Joyas nuevas en tu historial",
                "icon": "fa-compass",
                "gradient": "linear-gradient(135deg, #2b59ff 0%, #172554 100%)",
                "tracks": discoveries,
            },
        ]

    def update_playlist(self, playlist_id: str, name: str, description: str) -> dict[str, Any] | None:
        now = time.time()
        with _DB_LOCK, self._connect() as conn:
            conn.execute(
                "UPDATE playlists SET name = ?, description = ?, updated_at = ? WHERE id = ?",
                (name.strip(), description.strip(), now, playlist_id),
            )
        return self.get_playlist(playlist_id)

    def delete_playlist(self, playlist_id: str) -> bool:
        with _DB_LOCK, self._connect() as conn:
            cur = conn.execute("DELETE FROM playlists WHERE id = ?", (playlist_id,))
            return cur.rowcount > 0

    def add_track_to_playlist(self, playlist_id: str, track: dict[str, Any]) -> dict[str, Any] | None:
        saved = self.upsert_track(track)
        now = time.time()
        with _DB_LOCK, self._connect() as conn:
            pos_row = conn.execute(
                "SELECT COALESCE(MAX(position), 0) + 1 FROM playlist_tracks WHERE playlist_id = ?",
                (playlist_id,),
            ).fetchone()
            pos = int(pos_row[0]) if pos_row else 1
            conn.execute(
                """
                INSERT OR IGNORE INTO playlist_tracks (playlist_id, track_id, position, added_at)
                VALUES (?, ?, ?, ?)
                """,
                (playlist_id, saved["id"], pos, now),
            )
            conn.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (now, playlist_id))
        self.record_feedback(saved, "add_playlist")
        return self.get_playlist(playlist_id)

    def add_tracks_to_playlist_batch(
        self, playlist_id: str, tracks: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        """Upsert tracks and append them to a playlist in one atomic SQLite transaction."""
        if not tracks:
            return self.get_playlist(playlist_id)
        now = time.time()
        with _DB_LOCK, self._connect() as conn:
            exists = conn.execute("SELECT 1 FROM playlists WHERE id = ?", (playlist_id,)).fetchone()
            if not exists:
                return None
            pos_row = conn.execute(
                "SELECT COALESCE(MAX(position), 0) FROM playlist_tracks WHERE playlist_id = ?",
                (playlist_id,),
            ).fetchone()
            pos = int(pos_row[0]) if pos_row else 0
            for track in tracks:
                if not isinstance(track, dict) or not track.get("id"):
                    continue
                tid = str(track["id"])
                ex = conn.execute("SELECT 1 FROM tracks WHERE id = ?", (tid,)).fetchone()
                if ex:
                    conn.execute(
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
                            track.get("title") or "",
                            track.get("artist") or "",
                            track.get("album") or "",
                            int(track.get("duration") or 0),
                            int(track.get("duration") or 0),
                            track.get("cover_url") or "",
                            track.get("source") or "",
                            track.get("youtube_id") or "",
                            track.get("preview_url") or "",
                            now,
                            tid,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO tracks (
                            id, title, artist, album, duration, cover_url, source,
                            youtube_id, preview_url, local_path, file_format, file_size,
                            is_downloaded, is_local_import, play_count, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                        """,
                        (
                            tid,
                            track.get("title") or "Sin título",
                            track.get("artist") or "Artista desconocido",
                            track.get("album") or "",
                            int(track.get("duration") or 0),
                            track.get("cover_url") or "",
                            track.get("source") or "online",
                            track.get("youtube_id") or "",
                            track.get("preview_url") or "",
                            track.get("local_path") or "",
                            track.get("file_format") or "",
                            int(track.get("file_size") or 0),
                            1 if track.get("is_downloaded") else 0,
                            1 if track.get("is_local_import") else 0,
                            now,
                            now,
                        ),
                    )
                pos += 1
                conn.execute(
                    """
                    INSERT OR IGNORE INTO playlist_tracks (playlist_id, track_id, position, added_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (playlist_id, tid, pos, now),
                )
            conn.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (now, playlist_id))
        return self.get_playlist(playlist_id)

    def remove_track_from_playlist(self, playlist_id: str, track_id: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._connect() as conn:
            conn.execute(
                "DELETE FROM playlist_tracks WHERE playlist_id = ? AND track_id = ?",
                (playlist_id, track_id),
            )
            conn.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (time.time(), playlist_id))
        return self.get_playlist(playlist_id)

    def reorder_playlist_tracks(
        self, playlist_id: str, track_ids: list[str]
    ) -> dict[str, Any] | None:
        """Persist a new track ordering for the given playlist."""
        with _DB_LOCK, self._connect() as conn:
            exists = conn.execute("SELECT 1 FROM playlists WHERE id = ?", (playlist_id,)).fetchone()
            if not exists:
                return None
            existing_rows = conn.execute(
                "SELECT track_id FROM playlist_tracks WHERE playlist_id = ? ORDER BY position ASC, added_at ASC",
                (playlist_id,),
            ).fetchall()
            existing_ids = [str(r["track_id"]) for r in existing_rows]
            existing_set = set(existing_ids)
            ordered = [str(tid) for tid in track_ids if str(tid) in existing_set]
            seen = set(ordered)
            for tid in existing_ids:
                if tid not in seen:
                    ordered.append(tid)
            for pos, tid in enumerate(ordered, start=1):
                conn.execute(
                    "UPDATE playlist_tracks SET position = ? WHERE playlist_id = ? AND track_id = ?",
                    (pos, playlist_id, tid),
                )
            conn.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (time.time(), playlist_id))
        return self.get_playlist(playlist_id)

    # --- Lyrics cache ---

    def get_cached_lyrics(self, track_id: str) -> dict[str, Any] | None:
        with _DB_LOCK, self._connect() as conn:
            row = conn.execute(
                "SELECT synced_lyrics, plain_lyrics FROM lyrics_cache WHERE track_id = ?",
                (track_id,),
            ).fetchone()
            return dict(row) if row else None

    def save_cached_lyrics(self, track_id: str, synced: str, plain: str) -> None:
        with _DB_LOCK, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO lyrics_cache (track_id, synced_lyrics, plain_lyrics, fetched_at)
                VALUES (?, ?, ?, ?)
                """,
                (track_id, synced, plain, time.time()),
            )

    # --- Implicit & Explicit Taste Learning + Profile Backup ---

    def record_feedback(self, track: dict[str, Any], event: str) -> dict[str, Any]:
        """Update per-artist affinity and per-track feedback from implicit/explicit user signals."""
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
        artist_name = (track.get("artist") or "").strip()
        artist_key = _normalize_artist_key(artist_name)

        with _DB_LOCK, self._connect() as conn:
            if artist_key and artist_name.lower() not in (
                "youtube",
                "música local",
                "artista desconocido",
                "artista",
            ):
                row = conn.execute(
                    "SELECT score, plays, completes, skips FROM artist_affinity WHERE artist_key = ?",
                    (artist_key,),
                ).fetchone()
                if row:
                    new_score = max(-8.0, min(25.0, float(row["score"]) + delta))
                    completes = int(row["completes"]) + (1 if event == "complete" else 0)
                    skips = int(row["skips"]) + (1 if event == "skip" else 0)
                    plays = int(row["plays"]) + (1 if event in ("complete", "skip") else 0)
                    conn.execute(
                        """
                        UPDATE artist_affinity
                        SET artist_name = ?, score = ?, plays = ?, completes = ?, skips = ?, updated_at = ?
                        WHERE artist_key = ?
                        """,
                        (artist_name, new_score, plays, completes, skips, now, artist_key),
                    )
                else:
                    init_score = max(-8.0, min(25.0, delta))
                    conn.execute(
                        """
                        INSERT INTO artist_affinity (artist_key, artist_name, score, plays, completes, skips, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            artist_key,
                            artist_name,
                            init_score,
                            1 if event in ("complete", "skip") else 0,
                            1 if event == "complete" else 0,
                            1 if event == "skip" else 0,
                            now,
                        ),
                    )

            if tid and event in ("complete", "skip", "dismiss"):
                frow = conn.execute(
                    "SELECT completes, skips, dismissed FROM track_feedback WHERE track_id = ?",
                    (tid,),
                ).fetchone()
                c_inc = 1 if event == "complete" else 0
                s_inc = 1 if event == "skip" else 0
                d_inc = 1 if event == "dismiss" else 0
                if frow:
                    conn.execute(
                        """
                        UPDATE track_feedback
                        SET completes = ?, skips = ?, dismissed = ?, last_event_at = ?
                        WHERE track_id = ?
                        """,
                        (
                            int(frow["completes"]) + c_inc,
                            int(frow["skips"]) + s_inc,
                            int(frow["dismissed"]) + d_inc,
                            now,
                            tid,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO track_feedback (track_id, completes, skips, dismissed, last_event_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (tid, c_inc, s_inc, d_inc, now),
                    )

        return {"recorded": True, "event": event, "artist_key": artist_key}

    def reset_taste_profile(self) -> None:
        """Clear learned affinity and track feedback while keeping playlists, likes, and downloads."""
        with _DB_LOCK, self._connect() as conn:
            conn.execute("DELETE FROM artist_affinity")
            conn.execute("DELETE FROM track_feedback")

    def get_taste_profile(self) -> dict[str, Any]:
        """Return rich local taste profile: artist affinity scores, disliked tracks, recent plays, and summary stats."""
        with _DB_LOCK, self._connect() as conn:
            aff_rows = conn.execute(
                "SELECT artist_key, artist_name, score, completes, skips FROM artist_affinity ORDER BY score DESC"
            ).fetchall()
            like_artist_rows = conn.execute(
                """
                SELECT DISTINCT t.artist FROM tracks t
                INNER JOIN likes l ON l.track_id = t.id
                UNION
                SELECT artist FROM (
                    SELECT artist FROM tracks WHERE play_count >= 2 ORDER BY play_count DESC LIMIT 30
                )
                """
            ).fetchall()
            recent_rows = conn.execute(
                "SELECT track_id FROM play_history ORDER BY played_at DESC LIMIT 30"
            ).fetchall()
            fb_rows = conn.execute(
                "SELECT track_id, completes, skips, dismissed FROM track_feedback"
            ).fetchall()
            likes_cnt = conn.execute("SELECT COUNT(*) FROM likes").fetchone()[0]
            plays_cnt = conn.execute("SELECT COUNT(*) FROM play_history").fetchone()[0]

        artist_scores: dict[str, float] = {}
        artist_names: dict[str, str] = {}
        total_completes = 0
        total_skips = 0
        for r in aff_rows:
            ak = str(r["artist_key"])
            artist_scores[ak] = float(r["score"])
            artist_names[ak] = str(r["artist_name"])
            total_completes += int(r["completes"] or 0)
            total_skips += int(r["skips"] or 0)

        liked_artists: set[str] = set()
        for r in like_artist_rows:
            name = (r["artist"] or "").strip()
            ak = _normalize_artist_key(name)
            if ak:
                liked_artists.add(ak)
                if ak not in artist_scores:
                    artist_scores[ak] = 2.0
                    artist_names[ak] = name

        for ak, sc in artist_scores.items():
            if sc >= 1.5:
                liked_artists.add(ak)

        disliked_track_ids: set[str] = set()
        for r in fb_rows:
            if int(r["dismissed"] or 0) >= 1 or (
                int(r["skips"] or 0) >= 2 and int(r["completes"] or 0) == 0
            ):
                disliked_track_ids.add(str(r["track_id"]))

        top_artists = [
            {"artist_key": ak, "artist_name": artist_names.get(ak, ak), "score": round(sc, 2)}
            for ak, sc in sorted(artist_scores.items(), key=lambda kv: kv[1], reverse=True)
            if sc > 0.4
        ][:10]

        return {
            "liked_artists": liked_artists,
            "artist_scores": artist_scores,
            "disliked_track_ids": disliked_track_ids,
            "recent_track_ids": {str(r["track_id"]) for r in recent_rows},
            "top_artists": top_artists,
            "stats": {
                "likes_count": int(likes_cnt),
                "total_plays": int(plays_cnt),
                "learned_artists": len(top_artists),
                "completes": total_completes,
                "skips": total_skips,
            },
        }

    def export_profile_snapshot(self) -> dict[str, Any]:
        """Export active profile's likes, playlists, tastes, history, and settings as portable JSON."""
        profile = self.get_active_profile()
        playlists_full = []
        for pl in self.list_playlists():
            full = self.get_playlist(pl["id"])
            if full:
                playlists_full.append(full)

        with _DB_LOCK, self._connect() as conn:
            aff = [dict(r) for r in conn.execute("SELECT * FROM artist_affinity").fetchall()]
            fb = [dict(r) for r in conn.execute("SELECT * FROM track_feedback").fetchall()]
            pinned = [dict(r) for r in conn.execute("SELECT track_id, youtube_id, resolved_title FROM pinned_sources").fetchall()]
            liked_rows = conn.execute(
                """
                SELECT t.*, l.liked_at AS _liked_at FROM tracks t
                INNER JOIN likes l ON l.track_id = t.id
                ORDER BY l.liked_at DESC
                """
            ).fetchall()

        def _strip_local(tr: dict[str, Any]) -> dict[str, Any]:
            item = {
                "id": tr.get("id", ""),
                "title": tr.get("title", ""),
                "artist": tr.get("artist", ""),
                "album": tr.get("album", ""),
                "duration": int(tr.get("duration") or 0),
                "cover_url": tr.get("cover_url", ""),
                "source": tr.get("source", "online"),
                "youtube_id": tr.get("youtube_id", ""),
                "preview_url": tr.get("preview_url", ""),
            }
            if tr.get("_liked_at") is not None:
                item["liked_at"] = float(tr["_liked_at"])
            return item

        liked_export = [_strip_local(dict(r)) for r in liked_rows]
        return {
            "app": "DSoundPro",
            "schema_version": 2,
            "exported_at": time.time(),
            "profile": {
                "name": profile.get("name", "Principal"),
                "avatar_color": sanitize_hex_color(profile.get("avatar_color", "#1e4fa3")),
            },
            "settings": self.get_settings(),
            "likes": liked_export,
            "liked_track_ids": [t["id"] for t in liked_export if t.get("id")],
            "playlists": [
                {
                    "name": pl.get("name", "Playlist"),
                    "description": pl.get("description", ""),
                    "cover_gradient": pl.get("cover_gradient", ""),
                    "auto_offline": bool(pl.get("auto_offline")),
                    "tracks": [_strip_local(t) for t in (pl.get("tracks") or [])],
                }
                for pl in playlists_full
            ],
            "history": [_strip_local(t) for t in self.get_recently_played(50)],
            "artist_affinity": aff,
            "track_feedback": fb,
            "pinned_sources": pinned,
        }

    def import_profile_snapshot(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Merge a portable DSoundPro profile snapshot JSON into the currently active profile."""
        if not isinstance(payload, dict):
            raise ValueError("Archivo de perfil inválido.")

        settings = payload.get("settings")
        if isinstance(settings, dict) and settings:
            allowed_keys = {
                "download_format",
                "download_bitrate",
                "eq_preset",
                "eq_gains",
                "custom_eq_presets",
                "audio_effects",
                "crossfade",
                "normalize_volume",
                "censorship_filter",
                "audio_cache_mb",
                "audio_output_id",
                "audio_output_label",
                "autoplay_radio",
                "theme_color",
                "dynamic_ambient",
            }
            filtered = {k: v for k, v in settings.items() if k in allowed_keys}
            if filtered:
                self.save_settings(filtered)

        likes_imported = 0
        raw_likes = payload.get("likes") or []
        base_ts = time.time()
        imported_like_ids: set[str] = set()
        for idx, tr in enumerate(raw_likes):
            if isinstance(tr, dict) and tr.get("id"):
                saved = self.upsert_track(tr)
                liked_ts = float(tr.get("liked_at") or (base_ts - idx * 0.001))
                with _DB_LOCK, self._connect() as conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO likes (track_id, liked_at) VALUES (?, ?)",
                        (saved["id"], liked_ts),
                    )
                imported_like_ids.add(saved["id"])
                likes_imported += 1

        existing_pl_by_name = {p["name"].strip().lower(): p["id"] for p in self.list_playlists()}
        playlists_imported = 0
        for pl in payload.get("playlists") or []:
            if not isinstance(pl, dict) or not pl.get("name"):
                continue
            pname = str(pl["name"]).strip()
            pid = existing_pl_by_name.get(pname.lower())
            if not pid:
                created = self.create_playlist(
                    pname,
                    str(pl.get("description") or ""),
                    sanitize_gradient(str(pl.get("cover_gradient") or "")),
                )
                pid = created["id"]
                existing_pl_by_name[pname.lower()] = pid
                if pl.get("auto_offline"):
                    self.set_playlist_auto_offline(pid, True)
            pl_tracks = [tr for tr in (pl.get("tracks") or []) if isinstance(tr, dict) and tr.get("id")]
            if pl_tracks:
                self.add_tracks_to_playlist_batch(pid, pl_tracks)
            playlists_imported += 1

        # Also honor liked_track_ids if any track came via playlists/history or already existed
        for idx, tid in enumerate(payload.get("liked_track_ids") or []):
            tid_s = str(tid or "").strip()
            if not tid_s or tid_s in imported_like_ids:
                continue
            with _DB_LOCK, self._connect() as conn:
                if conn.execute("SELECT 1 FROM tracks WHERE id = ?", (tid_s,)).fetchone():
                    conn.execute(
                        "INSERT OR IGNORE INTO likes (track_id, liked_at) VALUES (?, ?)",
                        (tid_s, base_ts - (len(raw_likes) + idx) * 0.001),
                    )
                    imported_like_ids.add(tid_s)
                    likes_imported += 1

        artists_imported = 0
        now = time.time()
        with _DB_LOCK, self._connect() as conn:
            for a in payload.get("artist_affinity") or []:
                ak = str(a.get("artist_key") or "").strip()
                aname = str(a.get("artist_name") or "").strip()
                if not ak or not aname:
                    continue
                sc = max(-8.0, min(25.0, float(a.get("score") or 0.0)))
                conn.execute(
                    """
                    INSERT INTO artist_affinity (artist_key, artist_name, score, plays, completes, skips, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(artist_key) DO UPDATE SET
                        score = MAX(-8.0, MIN(25.0, (artist_affinity.score + excluded.score) / 2.0)),
                        plays = artist_affinity.plays + excluded.plays,
                        completes = artist_affinity.completes + excluded.completes,
                        skips = artist_affinity.skips + excluded.skips,
                        updated_at = excluded.updated_at
                    """,
                    (
                        ak,
                        aname,
                        sc,
                        int(a.get("plays") or 0),
                        int(a.get("completes") or 0),
                        int(a.get("skips") or 0),
                        now,
                    ),
                )
                artists_imported += 1

            for fb in payload.get("track_feedback") or []:
                tid = str(fb.get("track_id") or "").strip()
                if not tid:
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO track_feedback (track_id, completes, skips, dismissed, last_event_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        tid,
                        int(fb.get("completes") or 0),
                        int(fb.get("skips") or 0),
                        int(fb.get("dismissed") or 0),
                        now,
                    ),
                )

            for ps in payload.get("pinned_sources") or []:
                if not isinstance(ps, dict):
                    continue
                tid = str(ps.get("track_id") or "").strip()
                yt_id = str(ps.get("youtube_id") or "").strip()
                if not tid or not yt_id:
                    continue
                r_title = str(ps.get("resolved_title") or "")[:160]
                conn.execute(
                    """
                    INSERT OR REPLACE INTO pinned_sources (track_id, youtube_id, resolved_title, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (tid, yt_id, r_title, now),
                )
                conn.execute(
                    "UPDATE tracks SET youtube_id = ?, updated_at = ? WHERE id = ?",
                    (yt_id, now, tid),
                )

        return {
            "imported": True,
            "likes_imported": likes_imported,
            "playlists_imported": playlists_imported,
            "artists_imported": artists_imported,
        }

    # --- Settings ---

    def get_lyrics_cache_count(self) -> int:
        with _DB_LOCK, self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM lyrics_cache").fetchone()
            return int(row["cnt"]) if row else 0

    def get_settings(self) -> dict[str, Any]:
        from .telemetry import (
            DEFAULT_TELEMETRY_DSN,
            TELEMETRY_DEFAULT_ENABLED,
            TELEMETRY_RELEASE_CHANNEL,
        )

        defaults: dict[str, Any] = {
            "download_format": "mp3",
            "download_bitrate": "320",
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
            "theme_color": "indigo",
            "dynamic_ambient": False,
            "telemetry_enabled": TELEMETRY_DEFAULT_ENABLED,
            "telemetry_notice_seen": False,
            "telemetry_dsn": DEFAULT_TELEMETRY_DSN,
            "telemetry_install_id": "",
            "telemetry_channel": TELEMETRY_RELEASE_CHANNEL,
        }
        with _DB_LOCK, self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
            for r in rows:
                try:
                    defaults[r["key"]] = json.loads(r["value"])
                except Exception:
                    defaults[r["key"]] = r["value"]
            if not defaults.get("telemetry_install_id"):
                new_id = str(uuid.uuid4())
                defaults["telemetry_install_id"] = new_id
                conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    ("telemetry_install_id", json.dumps(new_id)),
                )
        defaults["telemetry_channel"] = TELEMETRY_RELEASE_CHANNEL
        return defaults

    def save_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        with _DB_LOCK, self._connect() as conn:
            for k, v in updates.items():
                conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    (k, json.dumps(v)),
                )
        return self.get_settings()

    def enrich_tracks_with_flags(self, tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Attach is_liked and is_downloaded status from local DB onto catalog/search results."""
        if not tracks:
            return []
        liked_ids = self.get_liked_ids()
        ids = [str(t["id"]) for t in tracks]
        placeholders = ",".join("?" for _ in ids)
        local_map: dict[str, dict[str, Any]] = {}
        with _DB_LOCK, self._connect() as conn:
            rows = conn.execute(
                f"SELECT id, local_path, file_format, file_size, is_downloaded, youtube_id FROM tracks WHERE id IN ({placeholders})",
                ids,
            ).fetchall()
            for r in rows:
                local_map[r["id"]] = dict(r)

        enriched = []
        for t in tracks:
            item = dict(t)
            tid = str(item["id"])
            item["is_liked"] = tid in liked_ids
            saved = local_map.get(tid)
            if saved:
                lp = saved.get("local_path") or ""
                exists = bool(lp and Path(lp).is_file())
                item["is_downloaded"] = bool(saved.get("is_downloaded") and exists)
                item["has_local_file"] = exists
                item["file_format"] = saved.get("file_format") or ""
                item["file_size"] = saved.get("file_size") or 0
                if not item.get("youtube_id") and saved.get("youtube_id"):
                    item["youtube_id"] = saved["youtube_id"]
            else:
                item.setdefault("is_downloaded", False)
                item.setdefault("has_local_file", False)
            enriched.append(item)
        return enriched
