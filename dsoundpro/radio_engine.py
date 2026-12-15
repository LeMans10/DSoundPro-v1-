"""Algorithmic 'Up Next' / Auto-Radio Engine (YouTube Music-style) for DSoundPro.

Combines multiple music-graph signals without requiring external API keys:
- Deezer Artist Radio (/artist/{id}/radio)
- Deezer Related Artists graph (/artist/{id}/related -> /top in parallel)
- Track collaborators / featured artists (/track/{id} contributors -> /top)
- Seed Artist top tracks (familiar anchors, diversity-capped)
- YouTube Native Mix playlists (list=RD{youtube_id}) via yt-dlp
- Local SQLite taste profile (likes boost, recent play recency penalty)

Applies canonical deduplication, multi-source consensus scoring, and greedy
artist-diversity sequencing to build fresh, endless "A continuación" queues.
"""

from __future__ import annotations

import asyncio
import math
import random
import re
import time
import unicodedata
from typing import Any

import yt_dlp

from .database import Database
from .music_engine import MusicEngine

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


def normalize_artist_key(artist: str) -> str:
    raw = _strip_accents(artist or "").lower().strip()
    raw = raw.replace(" - topic", "").strip()
    primary = _ARTIST_SPLIT_RE.split(raw)[0] if raw else ""
    primary = re.sub(r"^(?:official\s+)|(?:\s*(?:official|vevo))$", "", primary).strip()
    return _NON_ALNUM_RE.sub("", primary)


def normalize_title_key(title: str) -> str:
    raw = _strip_accents(title or "").lower()
    raw = _PAREN_RE.sub(" ", raw)
    raw = _FEAT_RE.sub(" ", raw)
    raw = _NOISE_RE.sub(" ", raw)
    raw = raw.split(" - ")[-1] if " - " in raw and len(raw.split(" - ")[0]) < 2 else raw
    return _NON_ALNUM_RE.sub("", raw)


def canonical_track_key(artist: str, title: str) -> str:
    return f"{normalize_artist_key(artist)}::{normalize_title_key(title)}"


class RadioEngine:
    """Generates YouTube Music-style algorithmic 'Up Next' radio queues."""

    CACHE_TTL_SEC = 900  # 15 minutes
    CACHE_MAX_ENTRIES = 40

    def __init__(self, engine: MusicEngine, db: Database) -> None:
        self.engine = engine
        self.db = db
        self._pool_cache: dict[str, dict[str, Any]] = {}
        self._for_you_cache: dict[str, Any] = {}

    def invalidate_caches(self) -> None:
        """Clear cached pools and 'For You' recommendations (e.g., on profile switch or taste reset)."""
        self._pool_cache.clear()
        self._for_you_cache.clear()

    def _evict_cache_if_needed(self) -> None:
        now = time.time()
        expired = [k for k, v in self._pool_cache.items() if now > v.get("expires_at", 0)]
        for k in expired:
            self._pool_cache.pop(k, None)
        if len(self._pool_cache) > self.CACHE_MAX_ENTRIES:
            oldest = sorted(self._pool_cache.items(), key=lambda kv: kv[1].get("expires_at", 0))
            for k, _ in oldest[: len(self._pool_cache) - self.CACHE_MAX_ENTRIES]:
                self._pool_cache.pop(k, None)

    async def _resolve_deezer_seed(self, seed: dict[str, Any]) -> dict[str, Any] | None:
        """Resolve Deezer track detail (artist_id, contributors, bpm, rank) for any seed track."""
        tid = str(seed.get("id") or "")
        dz_track_id = tid[3:] if tid.startswith("dz_") else ""

        if not dz_track_id:
            artist = (seed.get("artist") or "").strip()
            title = _PAREN_RE.sub("", seed.get("title") or "").strip()
            query = f"{artist} {title}".strip() if artist and artist.lower() not in ("youtube", "música local", "artista desconocido") else title
            if not query:
                return None
            search_res = await self.engine._deezer_get("/search/track", {"q": query, "limit": 5})
            items = (search_res or {}).get("data") or []
            if not items:
                return None
            seed_ak = normalize_artist_key(artist)
            seed_tk = normalize_title_key(title)
            chosen = items[0]
            for it in items:
                it_ak = normalize_artist_key((it.get("artist") or {}).get("name") or "")
                it_tk = normalize_title_key(it.get("title_short") or it.get("title") or "")
                if seed_ak and it_ak == seed_ak and seed_tk and (seed_tk in it_tk or it_tk in seed_tk):
                    chosen = it
                    break
                if seed_ak and it_ak == seed_ak:
                    chosen = it
                    break
            dz_track_id = str(chosen.get("id") or "")

        if not dz_track_id:
            return None

        detail = await self.engine._deezer_get(f"/track/{dz_track_id}")
        if not detail or not (detail.get("artist") or {}).get("id"):
            return None

        artist_obj = detail.get("artist") or {}
        artist_id = str(artist_obj.get("id"))
        contributors: list[str] = []
        for c in detail.get("contributors") or []:
            cid = str(c.get("id") or "")
            if cid and cid != artist_id and cid not in contributors:
                contributors.append(cid)

        return {
            "deezer_track_id": dz_track_id,
            "artist_id": artist_id,
            "artist_name": artist_obj.get("name") or seed.get("artist") or "",
            "album_id": str((detail.get("album") or {}).get("id") or ""),
            "contributors": contributors[:2],
            "bpm": float(detail.get("bpm") or 0.0),
            "rank": int(detail.get("rank") or 0),
        }

    async def _fetch_youtube_mix(self, youtube_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """Extract YouTube's native Mix/Radio (list=RD{youtube_id}) via yt-dlp extract_flat."""
        if not youtube_id:
            return []

        url = f"https://www.youtube.com/watch?v={youtube_id}&list=RD{youtube_id}"

        def _run() -> list[dict[str, Any]]:
            opts = {
                "quiet": True,
                "no_warnings": True,
                "extract_flat": True,
                "skip_download": True,
                "playlistend": limit,
            }
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    return []
                entries = info.get("entries") or []
                out: list[dict[str, Any]] = []
                for e in entries:
                    if not e or not e.get("id"):
                        continue
                    vid = str(e["id"])
                    if vid == youtube_id:
                        continue
                    dur = int(e.get("duration") or 0)
                    # Skip non-music shorts or hour-long full-album compilations
                    if dur > 0 and (dur < 45 or dur > 720):
                        continue
                    raw_title = (e.get("title") or "Sin título").strip()
                    channel = (e.get("channel") or e.get("uploader") or "YouTube").replace(" - Topic", "").strip()
                    artist, title = channel, raw_title
                    if " - " in raw_title and len(raw_title.split(" - ", 1)[0]) < 45:
                        parts = raw_title.split(" - ", 1)
                        artist, title = parts[0].strip(), parts[1].strip()
                    thumbs = e.get("thumbnails") or []
                    cover = thumbs[-1].get("url") if thumbs else ""
                    if not cover:
                        cover = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
                    out.append(
                        {
                            "id": f"yt_{vid}",
                            "title": title,
                            "artist": artist,
                            "album": "YouTube Mix",
                            "duration": dur,
                            "cover_url": cover,
                            "source": "youtube",
                            "youtube_id": vid,
                            "preview_url": "",
                        }
                    )
                return out

        try:
            return await asyncio.to_thread(_run)
        except Exception:
            return []

    async def _gather_candidate_pool(self, seed: dict[str, Any]) -> list[dict[str, Any]]:
        """Collect raw candidate items with provenance signals from Deezer + YouTube Mix."""
        seed_id = str(seed.get("id") or "")
        cache_key = seed_id or canonical_track_key(seed.get("artist", ""), seed.get("title", ""))
        now = time.time()
        cached = self._pool_cache.get(cache_key)
        if cached and now < cached.get("expires_at", 0):
            return cached["candidates"]

        yt_id = (seed.get("youtube_id") or "").strip()
        if not yt_id and seed_id.startswith("yt_"):
            yt_id = seed_id[3:]
        if not yt_id:
            saved = self.db.get_track(seed_id)
            if saved and saved.get("youtube_id"):
                yt_id = str(saved["youtube_id"]).strip()

        # Run Deezer seed lookup and (if known yt_id or YouTube source) YT Mix in parallel
        want_yt_mix = bool(yt_id) and (seed.get("source") == "youtube" or seed_id.startswith("yt_") or seed.get("source") == "local")
        if want_yt_mix:
            dz_seed, yt_mix_tracks = await asyncio.gather(
                self._resolve_deezer_seed(seed),
                self._fetch_youtube_mix(yt_id, limit=20),
            )
        else:
            dz_seed = await self._resolve_deezer_seed(seed)
            yt_mix_tracks = []

        candidates: list[dict[str, Any]] = []

        # Add YouTube Mix candidates first (with rank order)
        for idx, tr in enumerate(yt_mix_tracks):
            candidates.append(
                {
                    "track": tr,
                    "signal": "yt_mix",
                    "signal_rank": idx,
                    "dz_rank": 0,
                }
            )

        # Expand Deezer graph in parallel if we have an artist_id
        if dz_seed and dz_seed.get("artist_id"):
            aid = dz_seed["artist_id"]
            collabs = dz_seed.get("contributors") or []

            tasks: list[Any] = [
                self.engine._deezer_get(f"/artist/{aid}/radio", {"limit": 25}),
                self.engine._deezer_get(f"/artist/{aid}/related", {"limit": 10}),
                self.engine._deezer_get(f"/artist/{aid}/top", {"limit": 10}),
            ]
            for cid in collabs:
                tasks.append(self.engine._deezer_get(f"/artist/{cid}/top", {"limit": 6}))

            results = await asyncio.gather(*tasks)
            radio_data = results[0]
            related_data = results[1]
            same_top_data = results[2]
            collab_datas = results[3:]

            for idx, item in enumerate((radio_data or {}).get("data") or []):
                candidates.append(
                    {
                        "track": self.engine._normalize_deezer_track(item),
                        "signal": "dz_radio",
                        "signal_rank": idx,
                        "dz_rank": int(item.get("rank") or 0),
                    }
                )

            for idx, item in enumerate((same_top_data or {}).get("data") or []):
                candidates.append(
                    {
                        "track": self.engine._normalize_deezer_track(item),
                        "signal": "same_artist",
                        "signal_rank": idx,
                        "dz_rank": int(item.get("rank") or 0),
                    }
                )

            for cdata in collab_datas:
                for idx, item in enumerate((cdata or {}).get("data") or []):
                    candidates.append(
                        {
                            "track": self.engine._normalize_deezer_track(item),
                            "signal": "collab",
                            "signal_rank": idx,
                            "dz_rank": int(item.get("rank") or 0),
                        }
                    )

            related_artists = ((related_data or {}).get("data") or [])[:7]
            if related_artists:
                rel_tasks = [
                    self.engine._deezer_get(f"/artist/{ra['id']}/top", {"limit": 5})
                    for ra in related_artists
                    if ra.get("id")
                ]
                rel_results = await asyncio.gather(*rel_tasks)
                for rel_idx, rdata in enumerate(rel_results):
                    for tr_idx, item in enumerate((rdata or {}).get("data") or []):
                        candidates.append(
                            {
                                "track": self.engine._normalize_deezer_track(item),
                                "signal": "related_artist",
                                "signal_rank": rel_idx * 5 + tr_idx,
                                "rel_artist_rank": rel_idx,
                                "dz_rank": int(item.get("rank") or 0),
                            }
                        )

        # If candidate pool is still small, pull YouTube Mix (even for non-YT seeds)
        if len(candidates) < 12:
            if not yt_id:
                q = f"{seed.get('artist', '')} {seed.get('title', '')}".strip()
                if q:
                    found = await self.engine._ytdlp_search(q, limit=1)
                    if found and found[0].get("youtube_id"):
                        yt_id = found[0]["youtube_id"]
            if yt_id and not yt_mix_tracks:
                extra_yt = await self._fetch_youtube_mix(yt_id, limit=20)
                for idx, tr in enumerate(extra_yt):
                    candidates.append(
                        {
                            "track": tr,
                            "signal": "yt_mix",
                            "signal_rank": idx,
                            "dz_rank": 0,
                        }
                    )

        # Fallback: search by artist / iTunes / offline local downloads
        if len(candidates) < 8:
            artist = (seed.get("artist") or "").strip()
            if artist and artist.lower() not in ("youtube", "música local", "artista desconocido"):
                it_tracks = await self.engine._itunes_search(artist, limit=15)
                for idx, tr in enumerate(it_tracks):
                    candidates.append(
                        {"track": tr, "signal": "fallback_search", "signal_rank": idx, "dz_rank": 0}
                    )

        if len(candidates) < 5:
            # Offline-safe fallback: use user's downloaded tracks or home trending
            for idx, tr in enumerate(self.db.get_downloaded_tracks()[:20]):
                candidates.append(
                    {"track": tr, "signal": "local_library", "signal_rank": idx, "dz_rank": 0}
                )

        self._pool_cache[cache_key] = {
            "candidates": candidates,
            "expires_at": now + self.CACHE_TTL_SEC,
        }
        self._evict_cache_if_needed()
        return candidates

    def score_and_sequence(
        self,
        raw_candidates: list[dict[str, Any]],
        seed: dict[str, Any],
        *,
        exclude_ids: set[str],
        exclude_keys: set[str],
        mode: str = "mix",
        limit: int = 18,
        taste_profile: dict[str, Any] | None = None,
        rng: random.Random | None = None,
    ) -> list[dict[str, Any]]:
        """Deduplicate, score multi-signal candidates, and sequence with artist diversity."""
        mode = mode if mode in ("mix", "discover", "artist") else "mix"
        rand = rng or random

        seed_id = str(seed.get("id") or "")
        seed_artist_key = normalize_artist_key(seed.get("artist") or "")
        seed_track_key = canonical_track_key(seed.get("artist") or "", seed.get("title") or "")

        taste = taste_profile if taste_profile is not None else self.db.get_taste_profile()
        liked_artists: set[str] = set(taste.get("liked_artists") or ())
        artist_scores: dict[str, float] = dict(taste.get("artist_scores") or {})
        disliked_ids: set[str] = set(taste.get("disliked_track_ids") or ())
        recent_ids: set[str] = set(taste.get("recent_track_ids") or ())

        # 1. Deduplicate and merge provenance across channels
        merged: dict[str, dict[str, Any]] = {}
        for entry in raw_candidates:
            tr = entry["track"]
            tid = str(tr.get("id") or "")
            if not tid or tid == seed_id or tid in exclude_ids:
                continue
            ckey = canonical_track_key(tr.get("artist") or "", tr.get("title") or "")
            if not ckey or ckey == "::" or ckey == seed_track_key or ckey in exclude_keys:
                continue

            existing = merged.get(ckey)
            if existing is None:
                merged[ckey] = {
                    "track": dict(tr),
                    "key": ckey,
                    "artist_key": normalize_artist_key(tr.get("artist") or ""),
                    "signals": {entry["signal"]},
                    "best_signal_rank": int(entry.get("signal_rank", 10)),
                    "rel_artist_rank": int(entry.get("rel_artist_rank", 5)),
                    "dz_rank": int(entry.get("dz_rank", 0)),
                }
            else:
                existing["signals"].add(entry["signal"])
                existing["best_signal_rank"] = min(existing["best_signal_rank"], int(entry.get("signal_rank", 10)))
                if "rel_artist_rank" in entry:
                    existing["rel_artist_rank"] = min(existing["rel_artist_rank"], int(entry["rel_artist_rank"]))
                existing["dz_rank"] = max(existing["dz_rank"], int(entry.get("dz_rank", 0)))
                # Prefer Deezer/iTunes rich metadata over raw YouTube title, but keep youtube_id
                cur_src = existing["track"].get("source")
                new_src = tr.get("source")
                if cur_src == "youtube" and new_src in ("deezer", "itunes"):
                    yt_id = existing["track"].get("youtube_id") or ""
                    existing["track"] = dict(tr)
                    if yt_id and not existing["track"].get("youtube_id"):
                        existing["track"]["youtube_id"] = yt_id
                elif tr.get("youtube_id") and not existing["track"].get("youtube_id"):
                    existing["track"]["youtube_id"] = tr["youtube_id"]

        if not merged:
            return []

        # 2. Multi-signal scoring
        scored_pool: list[dict[str, Any]] = []
        for item in merged.values():
            sigs = item["signals"]
            is_same_artist = bool(seed_artist_key and item["artist_key"] == seed_artist_key)

            # Base affinity per mode
            base = 0.0
            if mode == "mix":
                if "yt_mix" in sigs:
                    base = max(base, 1.15 - min(0.25, item["best_signal_rank"] * 0.012))
                if "collab" in sigs:
                    base = max(base, 1.12)
                if "dz_radio" in sigs:
                    base = max(base, 1.05 - min(0.20, item["best_signal_rank"] * 0.008))
                if "related_artist" in sigs:
                    rel_w = max(0.68, 1.0 - item["rel_artist_rank"] * 0.05)
                    base = max(base, 0.98 * rel_w)
                if "same_artist" in sigs:
                    base = max(base, 0.84)
                if base == 0.0:
                    base = 0.55
            elif mode == "discover":
                if is_same_artist:
                    base = -0.80
                else:
                    if "related_artist" in sigs:
                        rel_w = max(0.72, 1.0 - item["rel_artist_rank"] * 0.04)
                        base = max(base, 1.25 * rel_w)
                    if "dz_radio" in sigs:
                        base = max(base, 1.18)
                    if "collab" in sigs:
                        base = max(base, 1.12)
                    if "yt_mix" in sigs:
                        base = max(base, 1.05)
                    if base == 0.0:
                        base = 0.60
            else:  # mode == "artist"
                if is_same_artist or "same_artist" in sigs:
                    base = 1.45 - min(0.25, item["best_signal_rank"] * 0.02)
                elif "collab" in sigs:
                    base = 1.25
                elif "dz_radio" in sigs:
                    base = 0.72
                elif "related_artist" in sigs:
                    base = 0.65
                elif "yt_mix" in sigs:
                    base = 0.78
                else:
                    base = 0.40

            # Multi-source consensus bonus (appeared in 2+ independent sources)
            consensus = min(0.55, max(0, len(sigs) - 1) * 0.30)

            # Subtle popularity boost (studio tracks rank higher than filler)
            pop_boost = min(0.18, item["dz_rank"] / 4_000_000.0) if item["dz_rank"] > 0 else 0.0

            # User local taste affinity (implicit + explicit), disliked suppression & recency penalty
            ak = item["artist_key"]
            if ak and ak in artist_scores:
                raw_aff = float(artist_scores[ak])
                # Smoothly map affinity score into [-0.55, +0.42]
                taste_boost = (0.42 if raw_aff >= 0 else 0.55) * math.tanh(raw_aff / 4.5)
            elif ak and ak in liked_artists:
                taste_boost = 0.20
            else:
                taste_boost = 0.0

            tid_str = str(item["track"]["id"])
            dislike_penalty = -1.10 if tid_str in disliked_ids else 0.0
            recency_penalty = -0.45 if tid_str in recent_ids else 0.0

            # Controlled jitter for fresh radio sessions
            jitter = rand.uniform(0.0, 0.16)

            item["base_score"] = (
                base + consensus + pop_boost + taste_boost + dislike_penalty + recency_penalty + jitter
            )
            item["is_same_artist"] = is_same_artist
            scored_pool.append(item)

        # 3. Diversity-aware greedy sequencing
        if mode == "discover":
            max_per_artist = 1
            max_seed_artist = 0
        elif mode == "artist":
            max_per_artist = 8
            max_seed_artist = 10
        else:
            max_per_artist = 2
            max_seed_artist = 2

        selected: list[dict[str, Any]] = []
        remaining = list(scored_pool)
        artist_counts: dict[str, int] = {}
        recent_artists: list[str] = []

        for pos in range(limit):
            if not remaining:
                break

            best_idx = -1
            best_effective = -1e9

            # Primary pass respecting artist caps; fallback pass relaxes caps if pool is small
            for strict in (True, False):
                best_idx = -1
                best_effective = -1e9
                for i, cand in enumerate(remaining):
                    ak = cand["artist_key"]
                    cnt = artist_counts.get(ak, 0)
                    cap = max_seed_artist if cand["is_same_artist"] else max_per_artist
                    if strict and ak and cnt >= cap:
                        continue

                    eff = cand["base_score"]
                    # Smooth transition at position 0 in mix/discover: prefer related artist first
                    if pos == 0 and mode in ("mix", "discover") and cand["is_same_artist"]:
                        eff -= 0.85
                    # Avoid back-to-back same artist
                    if ak and recent_artists and recent_artists[-1] == ak:
                        eff -= 0.20 if mode == "artist" else 1.20
                    elif ak and ak in recent_artists[-2:]:
                        eff -= 0.10 if mode == "artist" else 0.45
                    # Mild diminishing return per artist occurrence
                    if ak and cnt > 0 and mode != "artist":
                        eff -= cnt * 0.25

                    if eff > best_effective:
                        best_effective = eff
                        best_idx = i
                if best_idx >= 0:
                    break

            if best_idx < 0:
                break

            chosen = remaining.pop(best_idx)
            selected.append(chosen["track"])
            ak = chosen["artist_key"]
            if ak:
                artist_counts[ak] = artist_counts.get(ak, 0) + 1
                recent_artists.append(ak)

        return selected

    async def generate_up_next(
        self,
        seed_track: dict[str, Any],
        exclude_ids: list[str] | None = None,
        exclude_keys: list[str] | None = None,
        mode: str = "mix",
        limit: int = 18,
    ) -> dict[str, Any]:
        """Generate an enriched algorithmic 'A continuación' track list from a seed track."""
        raw_candidates = await self._gather_candidate_pool(seed_track)
        ex_ids = {str(x) for x in (exclude_ids or []) if x}
        ex_keys = {str(x) for x in (exclude_keys or []) if x}

        selected = self.score_and_sequence(
            raw_candidates,
            seed_track,
            exclude_ids=ex_ids,
            exclude_keys=ex_keys,
            mode=mode,
            limit=limit,
        )
        enriched = self.db.enrich_tracks_with_flags(selected)

        seed_title = seed_track.get("title") or "tu selección"
        seed_artist = seed_track.get("artist") or ""
        reason = f"Basado en {seed_artist} • {seed_title}" if seed_artist else f"Basado en {seed_title}"
        return {
            "seed": seed_track,
            "mode": mode if mode in ("mix", "discover", "artist") else "mix",
            "reason": reason,
            "tracks": enriched,
        }

    async def generate_for_you(
        self,
        limit: int = 12,
        refresh: bool = False,
        exclude_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        """Build a personalized 'Recomendado para ti' Home section from the active profile's tastes."""
        now = time.time()
        active_pid = getattr(self.db, "active_profile_id", "default")
        cached = self._for_you_cache.get(active_pid)
        if not refresh and cached and now < cached.get("expires_at", 0):
            return {
                "tracks": self.db.enrich_tracks_with_flags(cached["tracks"]),
                "subtitle": cached["subtitle"],
                "based_on": cached["based_on"],
            }

        taste = self.db.get_taste_profile()
        top_artists = list(taste.get("top_artists") or [])
        liked_tracks = list(self.db.get_liked_tracks()[:20])
        recent_tracks = list(self.db.get_recently_played(20))

        # On manual refresh, shuffle across a wider taste window so the user gets genuinely fresh mixes
        if refresh:
            random.shuffle(liked_tracks)
            random.shuffle(recent_tracks)
            top_window = top_artists[:10]
            random.shuffle(top_window)
            top_artists = top_window + top_artists[10:]

        # Pick up to 3 seed tracks/artists reflecting the user's tastes
        seed_artists: list[str] = [a["artist_name"] for a in top_artists[:3]]
        seed_tracks: list[dict[str, Any]] = []
        seen_aks: set[str] = set()

        for tr in liked_tracks + recent_tracks:
            ak = normalize_artist_key(tr.get("artist") or "")
            if not ak or ak in seen_aks:
                continue
            seen_aks.add(ak)
            seed_tracks.append(tr)
            if len(seed_tracks) >= 3:
                break

        # If we have affinity artists that weren't in likes/recent tracks, synthesize search seeds
        for name in seed_artists:
            ak = normalize_artist_key(name)
            if ak and ak not in seen_aks and len(seed_tracks) < 3:
                seen_aks.add(ak)
                seed_tracks.append({"id": f"seed_{ak}", "title": name, "artist": name, "source": "online"})

        if not seed_tracks:
            return {"tracks": [], "subtitle": "", "based_on": []}

        pools = await asyncio.gather(*(self._gather_candidate_pool(s) for s in seed_tracks))
        combined: list[dict[str, Any]] = []
        for p in pools:
            combined.extend(p)

        if not combined:
            return {"tracks": [], "subtitle": "", "based_on": []}

        if refresh:
            random.shuffle(combined)

        excl = set(exclude_ids or set())
        mode = "discover" if refresh and len(combined) >= limit * 2 else "mix"
        selected = self.score_and_sequence(
            combined,
            seed_tracks[0],
            exclude_ids=excl,
            exclude_keys=set(),
            mode=mode,
            limit=limit,
            taste_profile=taste,
        )
        # If exclusions left too few results on a small taste pool, backfill cleanly
        if len(selected) < min(limit, 6) and excl:
            extra = self.score_and_sequence(
                combined,
                seed_tracks[0],
                exclude_ids={t["id"] for t in selected},
                exclude_keys=set(),
                mode="mix",
                limit=limit - len(selected),
                taste_profile=taste,
            )
            selected.extend(extra)

        based_on = [t.get("artist", "") for t in seed_tracks[:3] if t.get("artist")] or seed_artists[:3]
        subtitle = (
            f"Porque escuchas {', '.join(based_on[:3])}"
            if based_on
            else "Selección personalizada según tu historial"
        )

        self._for_you_cache[active_pid] = {
            "tracks": selected,
            "subtitle": subtitle,
            "based_on": based_on,
            "expires_at": now + 600,  # 10 min cache
        }
        return {
            "tracks": self.db.enrich_tracks_with_flags(selected),
            "subtitle": subtitle,
            "based_on": based_on,
        }
