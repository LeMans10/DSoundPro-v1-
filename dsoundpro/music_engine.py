"""Music Discovery, Full-Audio Stream Resolution, and Synced Lyrics Engine."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import re
import time
import unicodedata
from typing import Any
from urllib.parse import quote

import httpx

from .ytdlp_updater import activate_ytdlp_override

activate_ytdlp_override()
import yt_dlp

from .database import Database
from .security import is_safe_external_url, is_safe_youtube_url

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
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
    {
        "id": "mix-top-global",
        "title": "Top Éxitos Mundiales",
        "subtitle": "Las canciones más escuchadas hoy en todo el planeta",
        "query": "top hits 2025",
        "gradient": "linear-gradient(135deg, #1ed760 0%, #0f5132 100%)",
    },
    {
        "id": "mix-latino",
        "title": "Vibras Latinas",
        "subtitle": "Reggaetón, pop latino y ritmos que prenden el día",
        "query": "bad bunny karol g feid rauw alejandro",
        "gradient": "linear-gradient(135deg, #f43f5e 0%, #881337 100%)",
    },
    {
        "id": "mix-focus",
        "title": "Deep Focus & Coding",
        "subtitle": "Instrumentales, synthwave y lo-fi para concentrarte al 100%",
        "query": "lofi synthwave chill instrumental",
        "gradient": "linear-gradient(135deg, #6366f1 0%, #1e1b4b 100%)",
    },
    {
        "id": "mix-rock",
        "title": "Leyendas del Rock",
        "subtitle": "Guitarras inolvidables de todas las décadas",
        "query": "queen arctic monkeys coldplay linkin park",
        "gradient": "linear-gradient(135deg, #f97316 0%, #7c2d12 100%)",
    },
]

_LRC_LINE_RE = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)")

_YT_PAREN_RE = re.compile(r"[\(\[\{].*?[\)\]\}]")
_YT_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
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
    """Whole-word/phrase check on normalized lowercase text so e.g. 'live' never matches 'alive'."""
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
    s = unicodedata.normalize("NFKD", (text or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return _YT_NON_ALNUM_RE.sub(" ", s).strip()


def _clean_title_for_match(title: str) -> str:
    s = _YT_PAREN_RE.sub(" ", title or "")
    s = re.sub(r"\s*[-–—]\s*(?:remaster(?:ed)?|radio edit|single version|album version|explicit|clean|deluxe).*$", "", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()


def _match_tokens(text: str) -> set[str]:
    return {t for t in _norm_match_text(text).split() if len(t) >= 2}


def _extract_version_qualifiers(title: str, artist: str = "") -> tuple[list[str], list[str]]:
    """Extract mandatory collaborator and version/remix tokens from title & artist."""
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

    # 1. Parentheticals in title: (with JENNIE), (feat. X), (JENNIE Remix), (Acoustic), etc.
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

    # 2. Inline feat./ft. or " - Remix/Acoustic" suffix outside parentheses
    no_paren = _YT_PAREN_RE.sub(" ", title or "").strip()
    inline_feat = re.search(r"\b(?:feat\.?|ft\.?|featuring)\s+(.+)$", no_paren, flags=re.IGNORECASE)
    if inline_feat:
        _add_tokens(inline_feat.group(1), collab_tokens, keep_version_words=False)
    if " - " in no_paren:
        suffix = no_paren.split(" - ", 1)[1].strip()
        if any(tok in _YT_VERSION_KEYWORDS for tok in _norm_match_text(suffix).split()):
            _add_tokens(suffix, version_tokens, keep_version_words=True)

    # 3. Secondary artists in artist string: "Tame Impala, JENNIE" or "Tame Impala & JENNIE"
    artist_parts = [
        p.strip()
        for p in re.split(r"\s*(?:,|&|;|/|\bfeat\.?\b|\bft\.?\b|\bwith\b)\s*", artist or "", flags=re.IGNORECASE)
        if p.strip()
    ]
    for sec_artist in artist_parts[1:]:
        _add_tokens(sec_artist, collab_tokens, keep_version_words=False)

    return collab_tokens, version_tokens


def _strip_title_noise(title: str) -> str:
    s = _YT_PAREN_RE.sub(" ", title or "")
    s = re.sub(
        r"\b(?:official\s+(?:music\s+)?video|official\s+audio|lyric\s+video|lyrics|letra|"
        r"visualizer|audio|video\s+oficial|remastered(?:\s+\d{4})?|hd|4k|hq)\b",
        " ",
        s,
        flags=re.IGNORECASE,
    )
    return _norm_match_text(s)


def score_youtube_candidate(
    entry: dict[str, Any],
    target_title: str,
    target_artist: str,
    expected_duration: int = 0,
    censorship_filter: bool = False,
) -> float:
    """Score a YouTube search entry against catalog metadata (title, artist, audio-only priority, censorship, duration)."""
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

    # 1. Title similarity & distinctive token verification
    t_tokens = [w for w in t_title_clean.split() if w]
    c_tokens = set(c_full_norm.split())
    if t_title_clean:
        if c_title_clean == t_title_clean or c_after_dash == t_title_clean:
            score += 6.0
        elif t_title_clean in c_full_norm:
            score += 4.0
        elif t_tokens:
            overlap = sum(1 for w in t_tokens if w in c_tokens)
            score += 3.0 * (overlap / len(t_tokens))

        distinctive = [w for w in t_tokens if w not in _YT_STOPWORDS and len(w) >= 2] or t_tokens
        missing = [w for w in distinctive if w not in c_tokens]
        if missing:
            score -= 6.0 * (len(missing) / max(1, len(distinctive)))

    # 2. Artist / Channel authority (Topic art-tracks are pure studio audio masters)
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

    # 3. Duration accuracy against catalog duration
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

    # 4. Collaborator & version/remix qualifier verification (e.g. "(with JENNIE)", "(Remix)", "(Acoustic)")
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

    # 5. Penalize unwanted covers / demos / acoustic / orchestral / loops unless explicitly requested
    requested_context = f"{_norm_match_text(target_title)} {_norm_match_text(target_artist)}"
    candidate_context = f"{c_full_norm} {c_chan_norm}"
    collab_matched = bool(collab_tokens and any(w in cand_ctx_tokens for w in collab_tokens))
    for kw in _YT_UNWANTED_VARIANTS:
        if kw == "remix" and collab_matched:
            continue
        if _has_variant_term(candidate_context, kw) and not _has_variant_term(requested_context, kw):
            score -= 5.8 if kw in _YT_STRONG_ALT_VARIANTS else 3.8

    # 6. Prioritize pure Official Audio / Topic masters over Official Music Videos (which often contain SFX/skits)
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

    # 7. Censorship preference: Uncensored (Explicit) by default; Clean/Radio Edit when censorship_filter=True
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


def is_resolved_audio_mismatched(
    resolved_title: str,
    resolved_duration: int,
    track: dict[str, Any],
    censorship_filter: bool = False,
) -> bool:
    """Detect if a previously cached youtube_id points to a wrong song, music video, or wrong censorship version."""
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
        # Auto-upgrade cached Official Music Video to pure studio audio if available
        if _YT_MUSIC_VIDEO_RE.search(resolved_title) and not _YT_MUSIC_VIDEO_RE.search(target_title):
            return True
        # Auto-heal cached clean/explicit version when censorship preference disagrees
        if not censorship_filter and _YT_CLEAN_RE.search(resolved_title) and not _YT_CLEAN_RE.search(target_title):
            return True
        if censorship_filter and _YT_EXPLICIT_RE.search(resolved_title):
            return True
        # Auto-heal cached unwanted alternate versions (Demo, Synthesis, Acoustic, Live, Cover, etc.)
        req_norm = f"{_norm_match_text(target_title)} {_norm_match_text(track.get('artist') or '')}"
        res_norm = _norm_match_text(resolved_title)
        for kw in _YT_STRONG_ALT_VARIANTS:
            if _has_variant_term(res_norm, kw) and not _has_variant_term(req_norm, kw):
                return True
    return False


def classify_youtube_version(title: str, channel: str = "") -> str:
    """Return a clean human-readable Spanish version badge for a YouTube audio candidate."""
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


def find_best_youtube_id_sync(track: dict[str, Any], censorship_filter: bool = False) -> str:
    """Find the most accurate audio-only YouTube video ID matching a catalog track."""
    artist = (track.get("artist") or "").strip()
    title = (track.get("title") or "").strip()
    expected_dur = int(track.get("duration") or 0)
    clean_title = _YT_PAREN_RE.sub("", title).strip() or title
    collab_tokens, version_tokens = _extract_version_qualifiers(title, artist)
    qualifier_str = " ".join(dict.fromkeys(collab_tokens + version_tokens))

    flat_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
    }

    candidates: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def _run_flat(query: str, count: int) -> None:
        try:
            with yt_dlp.YoutubeDL(flat_opts) as ydl:
                info = ydl.extract_info(f"ytsearch{count}:{query}", download=False)
                for e in (info or {}).get("entries") or []:
                    if not e or not e.get("id"):
                        continue
                    vid = str(e["id"])
                    if vid not in seen_ids:
                        seen_ids.add(vid)
                        candidates.append(e)
        except Exception:
            pass

    if censorship_filter:
        q_first = f"{artist} - {title} clean version official audio".strip()
    elif qualifier_str:
        q_first = f'{artist} "{clean_title}" {qualifier_str} "Provided to YouTube"'.strip()
    else:
        q_first = f'{artist} "{clean_title}" "Provided to YouTube"'.strip()
    _run_flat(q_first, 6)

    best_id = ""
    best_score = -1e9
    for e in candidates:
        sc = score_youtube_candidate(e, title, artist, expected_dur, censorship_filter=censorship_filter)
        if sc > best_score:
            best_score = sc
            best_id = str(e["id"])

    early_threshold = 13.0 if (qualifier_str or censorship_filter) else 11.5
    if best_id and best_score >= early_threshold:
        return best_id

    if censorship_filter:
        q_general = f"{artist} - {clean_title} radio edit clean audio".strip()
    elif qualifier_str:
        q_general = f'{artist} - {title} "official audio"'.strip()
    else:
        q_general = f'{artist} - {clean_title} "official audio"'.strip()
    _run_flat(q_general, 8)

    for e in candidates:
        sc = score_youtube_candidate(e, title, artist, expected_dur, censorship_filter=censorship_filter)
        if sc > best_score:
            best_score = sc
            best_id = str(e["id"])

    return best_id


def _make_track_id(prefix: str, raw_key: str) -> str:
    digest = hashlib.sha1(raw_key.encode("utf-8")).hexdigest()[:14]
    return f"{prefix}_{digest}"


class MusicEngine:
    """Handles catalog discovery, YouTube full-stream resolution, and synced lyrics."""

    def __init__(self, db: Database) -> None:
        self.db = db
        # Cache of resolved direct stream URLs: track_id -> {url, mime, expires_at, youtube_id, headers}
        self._stream_cache: dict[str, dict[str, Any]] = {}
        self._resolve_locks: dict[str, asyncio.Lock] = {}
        # Cache of home charts: {data, expires_at}
        self._home_cache: dict[str, Any] = {}
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(12.0, connect=6.0),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )

    async def close(self) -> None:
        await self._http.aclose()

    # ------------------------------------------------------------------
    # Catalog & Charts (Deezer + iTunes + yt-dlp fallback)
    # ------------------------------------------------------------------

    def _normalize_deezer_track(self, item: dict[str, Any]) -> dict[str, Any]:
        album = item.get("album") or {}
        artist = item.get("artist") or {}
        cover = (
            album.get("cover_xl")
            or album.get("cover_big")
            or album.get("cover_medium")
            or artist.get("picture_big")
            or ""
        )
        return {
            "id": f"dz_{item['id']}",
            "title": item.get("title_short") or item.get("title") or "Sin título",
            "artist": artist.get("name") or "Artista desconocido",
            "album": album.get("title") or "Single",
            "duration": int(item.get("duration") or 0),
            "cover_url": cover,
            "source": "deezer",
            "youtube_id": "",
            "preview_url": item.get("preview") or "",
        }

    def _normalize_itunes_track(self, item: dict[str, Any]) -> dict[str, Any]:
        art = (item.get("artworkUrl100") or "").replace("100x100bb", "600x600bb")
        tid = str(item.get("trackId") or _make_track_id("it", f"{item.get('artistName')}-{item.get('trackName')}"))
        return {
            "id": f"it_{tid}",
            "title": item.get("trackName") or "Sin título",
            "artist": item.get("artistName") or "Artista desconocido",
            "album": item.get("collectionName") or "Single",
            "duration": int((item.get("trackTimeMillis") or 0) // 1000),
            "cover_url": art,
            "source": "itunes",
            "youtube_id": "",
            "preview_url": item.get("previewUrl") or "",
        }

    async def _deezer_get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        try:
            resp = await self._http.get(f"https://api.deezer.com{path}", params=params)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict) and "error" not in data:
                    return data
        except Exception:
            pass
        return None

    async def _itunes_search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        try:
            resp = await self._http.get(
                "https://itunes.apple.com/search",
                params={"term": query, "media": "music", "entity": "song", "limit": limit},
            )
            if resp.status_code == 200:
                items = resp.json().get("results") or []
                return [self._normalize_itunes_track(x) for x in items if x.get("trackName")]
        except Exception:
            pass
        return []

    async def _ytdlp_search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        """Direct YouTube search via yt-dlp (supports URLs and niche songs/remixes)."""
        is_url = query.startswith("http://") or query.startswith("https://")
        if is_url and not is_safe_external_url(query, allow_http=False):
            return []
        target = query if is_url else f"ytsearch{limit}:{query}"

        def _run() -> list[dict[str, Any]]:
            opts = {
                "quiet": True,
                "no_warnings": True,
                "extract_flat": "in_playlist",
                "skip_download": True,
                "noplaylist": not is_url,
            }
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target, download=False)
                if not info:
                    return []
                entries = info.get("entries") if "entries" in info else [info]
                results: list[dict[str, Any]] = []
                for e in entries or []:
                    if not e or not e.get("id"):
                        continue
                    vid = str(e["id"])
                    raw_title = (e.get("title") or "Sin título").strip()
                    channel = (e.get("channel") or e.get("uploader") or "YouTube").replace(" - Topic", "").strip()
                    # Try splitting "Artist - Song"
                    artist, title = channel, raw_title
                    if " - " in raw_title and len(raw_title.split(" - ", 1)[0]) < 45:
                        parts = raw_title.split(" - ", 1)
                        artist, title = parts[0].strip(), parts[1].strip()
                    thumbs = e.get("thumbnails") or []
                    cover = ""
                    if thumbs:
                        cover = thumbs[-1].get("url") or ""
                    if not cover:
                        cover = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
                    results.append(
                        {
                            "id": f"yt_{vid}",
                            "title": title,
                            "artist": artist,
                            "album": "YouTube Music",
                            "duration": int(e.get("duration") or 0),
                            "cover_url": cover,
                            "source": "youtube",
                            "youtube_id": vid,
                            "preview_url": "",
                        }
                    )
                return results

        try:
            return await asyncio.to_thread(_run)
        except Exception:
            return []

    async def search(self, query: str, mode: str = "all", limit: int = 24) -> dict[str, Any]:
        """Search tracks & artists across catalog (Deezer/iTunes) and/or YouTube directly."""
        q = (query or "").strip()
        if not q:
            return {"tracks": [], "artists": [], "query": ""}

        is_url = q.startswith("http://") or q.startswith("https://")
        if is_url or mode == "youtube":
            yt_tracks = await self._ytdlp_search(q, limit=min(limit, 15))
            return {
                "tracks": self.db.enrich_tracks_with_flags(yt_tracks),
                "artists": [],
                "query": q,
                "mode": "youtube",
            }

        if mode == "lyrics":
            return await self._search_by_lyrics(q, limit=min(limit, 12))

        # Fast catalog search via Deezer (tracks + artists in parallel)
        dz_tracks_task = self._deezer_get("/search/track", {"q": q, "limit": limit})
        dz_artists_task = self._deezer_get("/search/artist", {"q": q, "limit": 8})
        dz_tracks_data, dz_artists_data = await asyncio.gather(dz_tracks_task, dz_artists_task)

        tracks: list[dict[str, Any]] = []
        artists: list[dict[str, Any]] = []

        if dz_tracks_data and dz_tracks_data.get("data"):
            tracks = [self._normalize_deezer_track(x) for x in dz_tracks_data["data"]]
        else:
            tracks = await self._itunes_search(q, limit=limit)

        if dz_artists_data and dz_artists_data.get("data"):
            for a in dz_artists_data["data"][:8]:
                artists.append(
                    {
                        "id": str(a.get("id")),
                        "name": a.get("name") or "",
                        "picture_url": a.get("picture_big") or a.get("picture_medium") or "",
                        "fans": int(a.get("nb_fan") or 0),
                    }
                )

        # Fallback to yt-dlp if catalog returned nothing
        if not tracks:
            tracks = await self._ytdlp_search(q, limit=12)

        return {
            "tracks": self.db.enrich_tracks_with_flags(tracks),
            "artists": artists,
            "query": q,
            "mode": "catalog",
        }

    async def _search_by_lyrics(self, query: str, limit: int = 10) -> dict[str, Any]:
        """Search songs matching a lyric snippet via LRCLIB and resolve metadata on Deezer/iTunes."""
        try:
            resp = await self._http.get(
                "https://lrclib.net/api/search",
                params={"q": query},
                timeout=9.0,
            )
            items = resp.json() if resp.status_code == 200 else []
        except Exception:
            items = []

        candidates: list[dict[str, str]] = []
        seen_keys: set[str] = set()
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            tn = str(it.get("trackName") or "").strip()
            ta = str(it.get("artistName") or "").strip()
            if not tn:
                continue
            key = f"{_norm_match_text(ta)}::{_norm_match_text(tn)}"
            if key in seen_keys:
                continue
            seen_keys.add(key)
            candidates.append({
                "title": tn,
                "artist": ta,
                "album": str(it.get("albumName") or ""),
                "duration": str(int(it.get("duration") or 0)),
            })
            if len(candidates) >= limit:
                break

        sem = asyncio.Semaphore(6)

        async def _resolve_cand(c: dict[str, str]) -> dict[str, Any]:
            q = f"{c['artist']} {c['title']}".strip()
            async with sem:
                try:
                    dz = await self._deezer_get("/search/track", {"q": q, "limit": 2})
                    if dz and dz.get("data"):
                        return self._normalize_deezer_track(dz["data"][0])
                except Exception:
                    pass
                return {
                    "id": _make_track_id("lrc", q),
                    "title": c["title"],
                    "artist": c["artist"] or "Artista",
                    "album": c["album"],
                    "duration": int(c["duration"] or 0),
                    "cover_url": "",
                    "source": "online",
                    "youtube_id": "",
                    "preview_url": "",
                }

        resolved = await asyncio.gather(*[_resolve_cand(c) for c in candidates]) if candidates else []
        tracks = list(resolved)
        if not tracks:
            fallback = await self._deezer_get("/search/track", {"q": query, "limit": 8})
            tracks = [self._normalize_deezer_track(x) for x in ((fallback or {}).get("data") or [])]
        return {
            "tracks": self.db.enrich_tracks_with_flags(tracks),
            "artists": [],
            "query": query,
            "mode": "lyrics",
        }

    async def get_home_feed(self) -> dict[str, Any]:
        """Return personalized home sections: recently played, global charts, artists, genres, mixes."""
        now = time.time()
        cached = self._home_cache.get("data")
        if not cached or now > self._home_cache.get("expires_at", 0):
            chart_data = await self._deezer_get("/chart/0", {"limit": 24})
            trending: list[dict[str, Any]] = []
            top_artists: list[dict[str, Any]] = []
            if chart_data:
                for t in (chart_data.get("tracks") or {}).get("data") or []:
                    trending.append(self._normalize_deezer_track(t))
                for a in ((chart_data.get("artists") or {}).get("data") or [])[:12]:
                    top_artists.append(
                        {
                            "id": str(a.get("id")),
                            "name": a.get("name") or "",
                            "picture_url": a.get("picture_big") or a.get("picture_medium") or "",
                            "fans": int(a.get("nb_fan") or 0),
                        }
                    )
            if not trending:
                trending = await self._itunes_search("top hits 2025", limit=20)

            cached = {"trending": trending, "top_artists": top_artists}
            self._home_cache = {"data": cached, "expires_at": now + 900}

        return {
            "recently_played": self.db.get_recently_played(12),
            "most_played": self.db.get_most_played(10),
            "trending": self.db.enrich_tracks_with_flags(cached["trending"]),
            "top_artists": cached["top_artists"],
            "genres": GENRE_CARDS,
            "curated_mixes": CURATED_MIXES,
            "playlists": self.db.list_playlists(),
        }

    # ------------------------------------------------------------------
    # Full-Length Audio Stream Resolution (via yt-dlp)
    # ------------------------------------------------------------------

    def _resolve_yt_audio_sync(self, query_or_id: str, is_video_id: bool) -> dict[str, Any]:
        target = f"https://www.youtube.com/watch?v={query_or_id}" if is_video_id else f"ytsearch1:{query_or_id}"
        opts = {
            "format": "bestaudio[ext=m4a]/bestaudio[acodec=opus]/bestaudio/best",
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "geo_bypass": True,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(target, download=False)
            if not info:
                raise RuntimeError("No se encontró fuente de audio.")
            if "entries" in info:
                entries = [e for e in (info.get("entries") or []) if e]
                if not entries:
                    raise RuntimeError("Sin resultados de audio.")
                info = entries[0]

            stream_url = info.get("url")
            ext = (info.get("ext") or "m4a").lower()
            mime_map = {
                "m4a": "audio/mp4",
                "mp4": "audio/mp4",
                "webm": "audio/webm",
                "opus": "audio/webm",
                "mp3": "audio/mpeg",
                "ogg": "audio/ogg",
            }
            if not stream_url:
                # Pick best audio-only format manually
                fmts = [f for f in (info.get("formats") or []) if f.get("url") and f.get("acodec") != "none"]
                audio_only = [f for f in fmts if f.get("vcodec") in (None, "none")]
                chosen = (audio_only or fmts)[-1]
                stream_url = chosen["url"]
                ext = (chosen.get("ext") or "m4a").lower()

            return {
                "url": stream_url,
                "mime": mime_map.get(ext, "audio/mp4"),
                "youtube_id": str(info.get("id") or ""),
                "resolved_title": str(info.get("title") or ""),
                "duration": int(info.get("duration") or 0),
                "headers": info.get("http_headers") or {"User-Agent": USER_AGENT},
                "expires_at": time.time() + 5400,  # 90 min
            }

    async def resolve_stream(self, track: dict[str, Any]) -> dict[str, Any]:
        """Resolve a streamable full-length audio URL for the given track (with smart YT matching)."""
        track_id = str(track["id"])
        censorship_filter = bool(self.db.get_settings().get("censorship_filter", False))
        cache_key = f"{track_id}:{int(censorship_filter)}"
        cached = self._stream_cache.get(cache_key)
        if cached and time.time() < cached["expires_at"]:
            return cached

        lock = self._resolve_locks.setdefault(cache_key, asyncio.Lock())
        async with lock:
            cached = self._stream_cache.get(cache_key)
            if cached and time.time() < cached["expires_at"]:
                return cached
            return await self._resolve_stream_locked(track, track_id, censorship_filter, cache_key)

    async def _resolve_stream_locked(
        self, track: dict[str, Any], track_id: str, censorship_filter: bool, cache_key: str
    ) -> dict[str, Any]:
        pinned = self.db.get_pinned_source(track_id)
        is_pinned = bool(pinned and pinned.get("youtube_id"))
        youtube_id = (pinned["youtube_id"] if is_pinned else (track.get("youtube_id") or "")).strip()
        if not youtube_id and track_id.startswith("yt_"):
            youtube_id = track_id[3:]

        try:
            resolved: dict[str, Any] | None = None
            if youtube_id:
                resolved = await asyncio.to_thread(self._resolve_yt_audio_sync, youtube_id, True)
                if not is_pinned and is_resolved_audio_mismatched(
                    resolved.get("resolved_title", ""),
                    int(resolved.get("duration") or 0),
                    track,
                    censorship_filter=censorship_filter,
                ):
                    better_id = await asyncio.to_thread(
                        find_best_youtube_id_sync, track, censorship_filter
                    )
                    if better_id and better_id != youtube_id:
                        resolved = await asyncio.to_thread(self._resolve_yt_audio_sync, better_id, True)
            else:
                best_id = await asyncio.to_thread(find_best_youtube_id_sync, track, censorship_filter)
                if best_id:
                    resolved = await asyncio.to_thread(self._resolve_yt_audio_sync, best_id, True)
                else:
                    suffix = "clean official audio" if censorship_filter else "official audio"
                    search_query = f"{track.get('artist', '')} - {track.get('title', '')} {suffix}".strip()
                    resolved = await asyncio.to_thread(self._resolve_yt_audio_sync, search_query, False)

            if resolved.get("youtube_id"):
                self.db.set_track_youtube_id(
                    track_id, resolved["youtube_id"], resolved.get("duration", 0)
                )
            self._stream_cache[cache_key] = resolved
            return resolved
        except Exception as exc:
            from .telemetry import capture_exception_safe

            capture_exception_safe(
                exc,
                tags={"subsystem": "yt_dlp_stream_resolve"},
                context={"has_youtube_id": bool(youtube_id), "censorship_filter": bool(censorship_filter)},
            )
            # Graceful fallback to preview URL if full stream couldn't resolve
            preview = track.get("preview_url") or ""
            if preview and is_safe_external_url(preview):
                return {
                    "url": preview,
                    "mime": "audio/mpeg",
                    "youtube_id": youtube_id,
                    "duration": 30,
                    "headers": {"User-Agent": USER_AGENT},
                    "expires_at": time.time() + 600,
                    "is_preview_fallback": True,
                }
            raise RuntimeError(f"No se pudo obtener el audio: {exc}") from exc

    # ------------------------------------------------------------------
    # Artist & Album Views + YouTube Playlist URL Extraction
    # ------------------------------------------------------------------

    async def get_artist_detail(self, artist_id: str = "", name: str = "") -> dict[str, Any]:
        """Fetch rich Artist profile (info, top tracks, albums, related artists) from Deezer."""
        aid = (artist_id or "").strip()
        if not aid and (name or "").strip():
            search_res = await self._deezer_get("/search/artist", {"q": name.strip(), "limit": 3})
            items = (search_res or {}).get("data") or []
            if items:
                aid = str(items[0].get("id") or "")

        if not aid:
            # Fallback to search results if artist isn't indexed on Deezer
            tracks = await self._itunes_search(name.strip(), limit=15) if name.strip() else []
            return {
                "artist": {"id": "", "name": name.strip() or "Artista", "picture_url": "", "fans": 0},
                "top_tracks": self.db.enrich_tracks_with_flags(tracks),
                "albums": [],
                "related_artists": [],
            }

        info_d, top_d, albums_d, rel_d = await asyncio.gather(
            self._deezer_get(f"/artist/{aid}"),
            self._deezer_get(f"/artist/{aid}/top", {"limit": 15}),
            self._deezer_get(f"/artist/{aid}/albums", {"limit": 12}),
            self._deezer_get(f"/artist/{aid}/related", {"limit": 8}),
        )

        artist_obj = {
            "id": aid,
            "name": (info_d or {}).get("name") or name or "Artista",
            "picture_url": (info_d or {}).get("picture_xl")
            or (info_d or {}).get("picture_big")
            or (info_d or {}).get("picture_medium")
            or "",
            "fans": int((info_d or {}).get("nb_fan") or 0),
        }
        top_tracks = [self._normalize_deezer_track(t) for t in (top_d or {}).get("data") or []]
        albums = [
            {
                "id": str(al.get("id") or ""),
                "title": al.get("title") or "Álbum",
                "cover_url": al.get("cover_xl") or al.get("cover_big") or al.get("cover_medium") or "",
                "release_date": al.get("release_date") or "",
                "record_type": al.get("record_type") or "album",
            }
            for al in (albums_d or {}).get("data") or []
            if al.get("id")
        ]
        related = [
            {
                "id": str(ra.get("id") or ""),
                "name": ra.get("name") or "",
                "picture_url": ra.get("picture_big") or ra.get("picture_medium") or "",
                "fans": int(ra.get("nb_fan") or 0),
            }
            for ra in (rel_d or {}).get("data") or []
            if ra.get("id")
        ]

        return {
            "artist": artist_obj,
            "top_tracks": self.db.enrich_tracks_with_flags(top_tracks),
            "albums": albums,
            "related_artists": related,
        }

    async def get_album_detail(self, album_id: str) -> dict[str, Any] | None:
        """Fetch album metadata and full enriched tracklist from Deezer."""
        aid = (album_id or "").strip()
        if not aid:
            return None
        data = await self._deezer_get(f"/album/{aid}")
        if not data or not data.get("id"):
            return None

        album_title = data.get("title") or "Álbum"
        cover = data.get("cover_xl") or data.get("cover_big") or data.get("cover_medium") or ""
        alb_artist = (data.get("artist") or {}).get("name") or "Artista"
        alb_artist_id = str((data.get("artist") or {}).get("id") or "")

        tracks: list[dict[str, Any]] = []
        for t in (data.get("tracks") or {}).get("data") or []:
            nt = self._normalize_deezer_track(t)
            if not nt.get("cover_url"):
                nt["cover_url"] = cover
            if not nt.get("album") or nt["album"] == "Single":
                nt["album"] = album_title
            tracks.append(nt)

        return {
            "album": {
                "id": str(data["id"]),
                "title": album_title,
                "artist": alb_artist,
                "artist_id": alb_artist_id,
                "cover_url": cover,
                "release_date": data.get("release_date") or "",
                "nb_tracks": int(data.get("nb_tracks") or len(tracks)),
            },
            "tracks": self.db.enrich_tracks_with_flags(tracks),
        }

    async def extract_youtube_playlist(self, url: str, limit: int = 300) -> dict[str, Any]:
        """Extract tracks from a public YouTube/YouTube Music playlist URL."""
        clean_url = (url or "").strip()
        if not is_safe_youtube_url(clean_url):
            raise ValueError("URL inválida. Usa un enlace de youtube.com, music.youtube.com o youtu.be.")

        def _run() -> dict[str, Any]:
            opts = {
                "quiet": True,
                "no_warnings": True,
                "extract_flat": True,
                "skip_download": True,
                "noplaylist": False,
                "playlistend": limit,
            }
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(clean_url, download=False)
                if not info:
                    raise RuntimeError("No se pudo leer la playlist desde YouTube.")
                entries = info.get("entries") if "entries" in info else [info]
                tracks: list[dict[str, Any]] = []
                for e in entries or []:
                    if not e or not e.get("id"):
                        continue
                    vid = str(e["id"])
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
                    tracks.append(
                        {
                            "id": f"yt_{vid}",
                            "title": title,
                            "artist": artist,
                            "album": info.get("title") or "YouTube Playlist",
                            "duration": int(e.get("duration") or 0),
                            "cover_url": cover,
                            "source": "youtube",
                            "youtube_id": vid,
                            "preview_url": "",
                        }
                    )
                return {
                    "title": (info.get("title") or "Playlist de YouTube").strip()[:90],
                    "tracks": tracks,
                }

        return await asyncio.to_thread(_run)

    async def extract_playlist_from_url(self, url: str, limit: int = 300) -> dict[str, Any]:
        """Extract up to `limit` tracks from a public YouTube, Deezer, or Spotify playlist/album URL."""
        raw = (url or "").strip()
        lower = raw.lower()
        limit = max(1, min(int(limit or 300), 300))

        # 1. Deezer playlist / album (direct public JSON API with pagination up to 300)
        if "deezer.com" in lower or "deezer.page.link" in lower:
            resolved_url = raw
            if "deezer.page.link" in lower:
                try:
                    r = await self._http.get(raw, follow_redirects=True, timeout=10.0)
                    resolved_url = str(r.url)
                except Exception:
                    pass
            m_pl = re.search(r"/playlist/(\d+)", resolved_url)
            m_al = re.search(r"/album/(\d+)", resolved_url)
            if m_pl:
                pl_id = m_pl.group(1)
                data = await self._deezer_get(f"/playlist/{pl_id}")
                if not data or data.get("error"):
                    raise RuntimeError("No se pudo leer esa playlist pública de Deezer.")
                items: list[dict[str, Any]] = []
                offset = 0
                while len(items) < limit:
                    page = await self._deezer_get(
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
                    items = [x for x in ((data.get("tracks") or {}).get("data") or []) if isinstance(x, dict)]
                return {
                    "title": str(data.get("title") or "Playlist de Deezer"),
                    "source": "Deezer",
                    "tracks": [self._normalize_deezer_track(x) for x in items[:limit]],
                }
            if m_al:
                data = await self._deezer_get(f"/album/{m_al.group(1)}")
                if not data or data.get("error"):
                    raise RuntimeError("No se pudo leer ese álbum de Deezer.")
                items = ((data.get("tracks") or {}).get("data") or [])[:limit]
                alb_cover = data.get("cover_xl") or data.get("cover_big") or ""
                alb_title = str(data.get("title") or "Álbum de Deezer")
                out = []
                for x in items:
                    if not isinstance(x, dict):
                        continue
                    tr = self._normalize_deezer_track(x)
                    if not tr.get("cover_url"):
                        tr["cover_url"] = alb_cover
                    if not tr.get("album"):
                        tr["album"] = alb_title
                    out.append(tr)
                return {"title": alb_title, "source": "Deezer", "tracks": out}
            raise RuntimeError("Enlace de Deezer no reconocido (usa una playlist o álbum público).")

        # 2. Spotify public playlist / album via embed JSON (+ optional pagination up to 300) + parallel catalog match
        if "spotify.com" in lower:
            m_sp = re.search(r"/(playlist|album)/([A-Za-z0-9]+)", raw)
            if not m_sp:
                raise RuntimeError("Usa un enlace público de playlist o álbum de Spotify.")
            kind, sp_id = m_sp.group(1), m_sp.group(2)
            embed_url = f"https://open.spotify.com/embed/{kind}/{sp_id}"
            resp = await self._http.get(embed_url, headers={"User-Agent": USER_AGENT}, timeout=15.0)
            if resp.status_code != 200:
                raise RuntimeError("Spotify no devolvió la playlist (verifica que sea pública).")
            html = resp.text
            m_nd = re.search(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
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

            # Attempt to fetch additional pages (>100 up to limit) via Spotify Web API if anonymous token is accepted
            if kind == "playlist" and len(raw_items) >= 100 and len(raw_items) < limit:
                tok = (((state_obj.get("settings") or {}).get("session")) or {}).get("accessToken")
                if tok:
                    offset = len(raw_items)
                    while len(raw_items) < limit:
                        try:
                            r_more = await self._http.get(
                                f"https://api.spotify.com/v1/playlists/{sp_id}/tracks",
                                params={
                                    "offset": offset,
                                    "limit": min(100, limit - len(raw_items)),
                                    "fields": "items(track(id,name,duration_ms,artists(name),album(images)))",
                                },
                                headers={"Authorization": f"Bearer {tok}", "User-Agent": USER_AGENT},
                                timeout=8.0,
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

            sem = asyncio.Semaphore(4)

            async def _match_sp_item(item: dict[str, Any]) -> dict[str, Any]:
                async with sem:
                    return await self._match_imported_track(
                        title=item["title"],
                        artist=item["artist"],
                        album=pl_title,
                        duration=int(item.get("duration") or 0),
                        fallback_cover=item.get("cover_url") or (pl_cover if kind == "album" else ""),
                        spotify_track_id=item.get("spotify_track_id") or "",
                        id_prefix="sp",
                    )

            matched = await asyncio.gather(*[_match_sp_item(it) for it in raw_items[:limit]])
            tracks = [t for t in matched if t]
            return {"title": pl_title, "source": "Spotify", "tracks": tracks}

        # 3. Default: YouTube / YouTube Music
        extracted = await self.extract_youtube_playlist(raw, limit=limit)
        extracted["source"] = "YouTube"
        return extracted

    async def find_track_versions(self, track: dict[str, Any], limit: int = 14) -> dict[str, Any]:
        """Find studio, official audio, video, acoustic, live, demo, and remix versions for a track."""
        artist = (track.get("artist") or "").strip()
        title = (track.get("title") or "").strip()
        expected_dur = int(track.get("duration") or 0)
        clean_title = _YT_PAREN_RE.sub("", title).strip() or title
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

        def _search_sync() -> list[dict[str, Any]]:
            flat_opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}
            seen: set[str] = set()
            items: list[dict[str, Any]] = []
            queries = [
                (f'{artist} "{clean_title}" official audio', 6),
                (f"{artist} - {clean_title}", 6),
                (f"{artist} {clean_title} acoustic OR live OR remix", 5),
            ]
            with yt_dlp.YoutubeDL(flat_opts) as ydl:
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
                            sc = score_youtube_candidate(
                                e, title, artist, expected_dur, censorship_filter=censorship_filter
                            )
                            badge = classify_youtube_version(ctitle, cchan)
                            items.append({
                                "youtube_id": vid,
                                "title": ctitle,
                                "channel": cchan,
                                "duration": dur,
                                "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                                "badge": badge,
                                "score": sc,
                                "is_active": vid == active_yt,
                            })
                    except Exception:
                        pass
            items.sort(key=lambda x: (1 if x["is_active"] else 0, x["score"]), reverse=True)
            return items[:limit]

        versions = await asyncio.to_thread(_search_sync)
        return {
            "track_id": track_id,
            "active_youtube_id": active_yt,
            "is_pinned": bool(pinned),
            "versions": versions,
        }

    async def extract_playlist_from_csv(
        self,
        content: str,
        fallback_title: str = "Playlist CSV",
        limit: int = 300,
    ) -> dict[str, Any]:
        """Parse Exportify/Spotify CSV, generic CSV, or plain text (Artist - Song) up to 300 tracks."""
        text = (content or "").lstrip("\ufeff").strip()
        if not text:
            raise ValueError("El archivo o texto está vacío.")
        limit = max(1, min(int(limit or 300), 300))

        lines = [ln for ln in text.splitlines() if ln.strip()]
        if not lines:
            raise ValueError("No se encontraron canciones en el contenido.")

        raw_items: list[dict[str, Any]] = []

        # Detect delimiter & header row for CSV (Exportify / TuneMyMusic / Soundiiz / custom)
        first_line = lines[0]
        delim = ","
        for candidate_d in (",", ";", "\t"):
            if first_line.count(candidate_d) > first_line.count(delim):
                delim = candidate_d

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
                        ta = re.sub(r"\s+", " ", str(row.get(a_col) or "")).strip() if a_col else ""
                        ta = ta.replace(";", ", ")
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

        sem = asyncio.Semaphore(4)

        async def _match_item(item: dict[str, Any]) -> dict[str, Any]:
            async with sem:
                return await self._match_imported_track(
                    title=item["title"],
                    artist=item["artist"],
                    album=item.get("album") or fallback_title,
                    duration=int(item.get("duration") or 0),
                    fallback_cover="",
                    spotify_track_id="",
                    id_prefix="csv",
                )

        tracks = await asyncio.gather(*[_match_item(it) for it in raw_items[:limit]])
        return {"title": fallback_title, "source": "CSV", "tracks": list(tracks)}

    @staticmethod
    def _score_catalog_match(
        cand: dict[str, Any],
        target_title: str,
        target_artist: str,
        target_duration: int = 0,
    ) -> float:
        """Score how accurately a Deezer/iTunes candidate matches an imported Spotify/CSV track."""
        c_title_raw = str(cand.get("title") or "")
        c_art_raw = str(cand.get("artist") or "")
        t_clean = _clean_title_for_match(target_title)
        c_clean = _clean_title_for_match(c_title_raw)
        t_norm = _norm_match_text(t_clean or target_title)
        c_norm = _norm_match_text(c_clean or c_title_raw)
        if not t_norm or not c_norm:
            return -100.0

        t_tokens = _match_tokens(t_clean or target_title)
        c_tokens = _match_tokens(c_clean or c_title_raw)
        title_overlap = len(t_tokens & c_tokens) / max(1, len(t_tokens)) if t_tokens else (1.0 if t_norm == c_norm else 0.0)
        if t_norm != c_norm and t_norm not in c_norm and title_overlap < 0.5:
            return -100.0

        primary_art = re.split(r"\s*(?:,|&|;|/|\bfeat\.?\b|\bft\.?\b)\s*", target_artist or "", flags=re.I)[0].strip()
        a_norm = _norm_match_text(primary_art)
        ca_norm = _norm_match_text(c_art_raw)
        a_tokens = _match_tokens(primary_art)
        ca_tokens = _match_tokens(c_art_raw)
        art_overlap = len(a_tokens & ca_tokens) / max(1, len(a_tokens)) if a_tokens else 1.0
        if a_norm and ca_norm:
            if a_norm not in ca_norm and ca_norm not in a_norm and art_overlap < 0.5:
                return -100.0

        score = 0.0
        if t_norm == c_norm:
            score += 45.0
        elif t_norm in c_norm:
            score += 32.0
        else:
            score += title_overlap * 32.0

        if a_norm:
            if a_norm == ca_norm or a_norm in ca_norm:
                score += 35.0
            else:
                score += art_overlap * 30.0
        else:
            score += 15.0

        # Penalize unwanted cover/karaoke/tribute/remix versions unless requested in target_title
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

    async def _fetch_spotify_oembed_cover(self, spotify_track_id: str) -> str:
        if not spotify_track_id:
            return ""
        try:
            r = await self._http.get(
                "https://open.spotify.com/oembed",
                params={"url": f"https://open.spotify.com/track/{spotify_track_id}"},
                headers={"User-Agent": USER_AGENT},
                timeout=6.0,
            )
            if r.status_code == 200:
                return str((r.json() or {}).get("thumbnail_url") or "")
        except Exception:
            pass
        return ""

    async def _match_imported_track(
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
        clean_title = _clean_title_for_match(title) or title

        async def _dz_search_with_retry(q_str: str) -> list[dict[str, Any]]:
            for attempt in range(2):
                try:
                    dz = await self._deezer_get("/search/track", {"q": q_str, "limit": 6})
                    if isinstance(dz, dict) and (dz.get("error") or {}).get("code") == 4:
                        if attempt == 0:
                            await asyncio.sleep(0.55)
                            continue
                        return []
                    if dz and dz.get("data"):
                        return [self._normalize_deezer_track(x) for x in dz["data"]]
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
            _consider(await _dz_search_with_retry(f'artist:"{primary_art}" track:"{clean_title}"'))
        if best_score < 65.0:
            _consider(await _dz_search_with_retry(f"{primary_art} {clean_title}".strip()))
        if best_score < 65.0:
            try:
                it_cands = await self._itunes_search(f"{primary_art} {clean_title}".strip(), limit=6)
                _consider(it_cands)
            except Exception:
                pass

        if best is not None and best_score >= 45.0:
            if not best.get("cover_url"):
                cov = fallback_cover or await self._fetch_spotify_oembed_cover(spotify_track_id)
                if cov:
                    best["cover_url"] = cov
            return best

        cov = fallback_cover or await self._fetch_spotify_oembed_cover(spotify_track_id)
        return {
            "id": _make_track_id(id_prefix, f"{artist}-{title}"),
            "title": title,
            "artist": artist or "Artista",
            "album": album,
            "duration": int(duration or 0),
            "cover_url": cov,
            "source": "online",
            "youtube_id": "",
            "preview_url": "",
        }

    def invalidate_stream_cache(self, track_id: str) -> None:
        tid = str(track_id or "")
        for key in (tid, f"{tid}:0", f"{tid}:1"):
            self._stream_cache.pop(key, None)

    # ------------------------------------------------------------------
    # Synced & Plain Lyrics (LRCLIB)
    # ------------------------------------------------------------------

    @staticmethod
    def parse_lrc(lrc_text: str) -> list[dict[str, Any]]:
        lines: list[dict[str, Any]] = []
        for raw in (lrc_text or "").splitlines():
            m = _LRC_LINE_RE.match(raw.strip())
            if m:
                mins = int(m.group(1))
                secs = float(m.group(2))
                text = m.group(3).strip()
                if text:
                    lines.append({"time": round(mins * 60 + secs, 2), "text": text})
        lines.sort(key=lambda x: x["time"])
        return lines

    async def get_lyrics(self, track: dict[str, Any]) -> dict[str, Any]:
        """Fetch synced LRC or plain lyrics via LRCLIB with SQLite caching."""
        track_id = str(track["id"])
        cached = self.db.get_cached_lyrics(track_id)
        if cached is not None:
            synced_lines = self.parse_lrc(cached.get("synced_lyrics") or "")
            return {
                "track_id": track_id,
                "synced": synced_lines,
                "plain": cached.get("plain_lyrics") or "",
                "found": bool(synced_lines or cached.get("plain_lyrics")),
            }

        title = re.sub(r"\s*[\(\[].*?[\)\]]", "", track.get("title") or "").strip()
        artist = (track.get("artist") or "").split(",")[0].strip()

        synced_raw = ""
        plain_raw = ""

        try:
            resp = await self._http.get(
                "https://lrclib.net/api/get",
                params={"artist_name": artist, "track_name": title},
                timeout=8.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                synced_raw = data.get("syncedLyrics") or ""
                plain_raw = data.get("plainLyrics") or ""
        except Exception:
            pass

        if not synced_raw and not plain_raw:
            try:
                q = quote(f"{artist} {title}".strip())
                resp = await self._http.get(f"https://lrclib.net/api/search?q={q}", timeout=8.0)
                if resp.status_code == 200:
                    items = resp.json()
                    if isinstance(items, list) and items:
                        best = next((i for i in items if i.get("syncedLyrics")), items[0])
                        synced_raw = best.get("syncedLyrics") or ""
                        plain_raw = best.get("plainLyrics") or ""
            except Exception:
                pass

        if synced_raw or plain_raw:
            self.db.save_cached_lyrics(track_id, synced_raw, plain_raw)

        synced_lines = self.parse_lrc(synced_raw)
        return {
            "track_id": track_id,
            "synced": synced_lines,
            "plain": plain_raw,
            "found": bool(synced_lines or plain_raw),
        }
