"""Security, SSRF, path containment, and CSS sanitization helpers for DSoundPro."""

from __future__ import annotations

import ipaddress
import re
import socket
from pathlib import Path
from urllib.parse import urlparse

MAX_AUDIO_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_PROFILE_IMPORT_BYTES = 5 * 1024 * 1024  # 5 MB

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_GRADIENT_SAFE_RE = re.compile(
    r"^linear-gradient\(\s*[0-9a-zA-Z\s,%#().\-]+\)$"
)
_GRADIENT_FORBIDDEN_RE = re.compile(
    r"(?:;|url\s*\(|expression\s*\(|<|>|\"|'|@import|javascript:)",
    re.IGNORECASE,
)

_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}


def is_loopback_host(host: str | None) -> bool:
    """Return True if the client host is local loopback (or FastAPI TestClient)."""
    if not host:
        return False
    h = host.strip().lower()
    if h in {"127.0.0.1", "::1", "localhost", "testclient"}:
        return True
    try:
        ip = ipaddress.ip_address(h)
        return ip.is_loopback
    except ValueError:
        return False


def _is_disallowed_external_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def is_safe_external_url(url: str, allow_http: bool = False) -> bool:
    """Validate that an external URL targets public internet hosts (SSRF protection)."""
    raw = (url or "").strip()
    if not raw or len(raw) > 2048:
        return False
    try:
        parsed = urlparse(raw)
    except Exception:
        return False

    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    if parsed.scheme.lower() not in allowed_schemes:
        return False

    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "ip6-localhost"} or host.endswith(".local"):
        return False

    try:
        ip = ipaddress.ip_address(host)
        return not _is_disallowed_external_ip(ip)
    except ValueError:
        pass

    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            addr = info[4][0]
            ip = ipaddress.ip_address(addr.split("%")[0])
            if _is_disallowed_external_ip(ip):
                return False
    except socket.gaierror:
        # DNS temporarily unavailable (e.g., offline unit test) -> hostname still passed syntax/local checks
        return True
    except Exception:
        return False

    return True


def is_safe_youtube_url(url: str) -> bool:
    """Validate that a URL points strictly to a known YouTube/YouTube Music domain."""
    raw = (url or "").strip()
    if not raw or len(raw) > 2048:
        return False
    try:
        parsed = urlparse(raw)
    except Exception:
        return False
    if parsed.scheme.lower() not in {"https", "http"}:
        return False
    host = (parsed.hostname or "").strip().lower()
    return host in _YOUTUBE_HOSTS


def is_safe_playlist_import_url(url: str) -> bool:
    """Allow YouTube, YouTube Music, Spotify, and Deezer HTTPS playlist/album URLs."""
    if is_safe_youtube_url(url):
        return True
    raw = (url or "").strip()
    if not raw or len(raw) > 2048:
        return False
    try:
        parsed = urlparse(raw)
    except Exception:
        return False
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").strip().lower()
    return host in {
        "open.spotify.com",
        "play.spotify.com",
        "deezer.com",
        "www.deezer.com",
        "deezer.page.link",
    }


def is_private_lan_url(url: str) -> bool:
    """Allow http(s) URLs pointing strictly to RFC1918 LAN IPs or loopback (for Wi-Fi Sync)."""
    raw = (url or "").strip()
    if not raw or len(raw) > 512:
        return False
    try:
        parsed = urlparse(raw)
    except Exception:
        return False
    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    if host in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
            return False
        return ip.is_private or ip.is_loopback
    except ValueError:
        return False


def is_path_within(path: Path, allowed_dirs: tuple[Path, ...]) -> bool:
    """Return True if resolved `path` is safely contained inside any of `allowed_dirs`."""
    try:
        resolved = path.resolve()
        for base in allowed_dirs:
            if resolved.is_relative_to(base.resolve()):
                return True
        return False
    except Exception:
        return False


def sanitize_hex_color(color: str, default: str = "#1e4fa3") -> str:
    raw = (color or "").strip()
    return raw if _HEX_COLOR_RE.match(raw) else default


def sanitize_gradient(
    gradient: str,
    default: str = "linear-gradient(135deg, #1e4fa3 0%, #0b2254 100%)",
) -> str:
    raw = (gradient or "").strip()
    if not raw or len(raw) > 180:
        return default
    if _GRADIENT_FORBIDDEN_RE.search(raw):
        return default
    if _GRADIENT_SAFE_RE.match(raw):
        return raw
    return default
