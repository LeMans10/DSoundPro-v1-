"""Self-updating yt-dlp engine manager (works inside frozen PyInstaller .exe and regular Python).

Downloads the official pure-Python wheel from PyPI, verifies its SHA-256 digest,
extracts it into a writable override directory prepended to sys.path, hot-reloads
yt_dlp in memory, and automatically rolls back to the bundled version on any error.
"""

from __future__ import annotations

import hashlib
import importlib
import io
import shutil
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .config import DATA_DIR, ensure_directories

YTDLP_OVERRIDE_DIR = DATA_DIR / "yt_dlp_override"
PYPI_YTDLP_JSON_URL = "https://pypi.org/pypi/yt-dlp/json"
ALLOWED_WHEEL_HOSTS = {"files.pythonhosted.org", "pypi.org"}
MAX_WHEEL_BYTES = 25 * 1024 * 1024  # 25 MB safety cap
AUTO_CHECK_INTERVAL_SEC = 24 * 3600

_UPDATE_LOCK = threading.Lock()


def _parse_version_tuple(ver: str) -> tuple[int, ...]:
    parts: list[int] = []
    for token in str(ver or "").strip().split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        if digits:
            parts.append(int(digits))
    return tuple(parts)


def is_newer_version(latest: str, current: str) -> bool:
    lt = _parse_version_tuple(latest)
    ct = _parse_version_tuple(current)
    if lt and ct:
        return lt > ct
    return bool(latest and current and latest != current and latest > current)


def is_override_present(override_dir: Path = YTDLP_OVERRIDE_DIR) -> bool:
    return (override_dir / "yt_dlp" / "__init__.py").is_file()


def _ensure_sys_path(override_dir: Path = YTDLP_OVERRIDE_DIR, enable: bool = True) -> None:
    target = str(override_dir.resolve())
    sys.path[:] = [p for p in sys.path if Path(p).resolve() != override_dir.resolve()]
    if enable and is_override_present(override_dir):
        sys.path.insert(0, target)


def _reload_ytdlp_in_memory(override_dir: Path = YTDLP_OVERRIDE_DIR, use_override: bool = True) -> Any:
    """Clear yt_dlp modules from sys.modules, re-import cleanly, and refresh engine/downloader refs."""
    _ensure_sys_path(override_dir, enable=use_override)
    for mod_name in list(sys.modules.keys()):
        if mod_name == "yt_dlp" or mod_name.startswith("yt_dlp."):
            sys.modules.pop(mod_name, None)
    importlib.invalidate_caches()
    mod = importlib.import_module("yt_dlp")
    # Sanity check that the loaded module is intact and usable
    _ = mod.YoutubeDL
    ver = str(getattr(getattr(mod, "version", None), "__version__", "") or "")
    if not ver:
        raise RuntimeError("Módulo yt_dlp inválido tras recargar.")

    # Refresh module-level references in already-imported DSoundPro modules
    for mod_key in ("dsoundpro.music_engine", "dsoundpro.downloader"):
        loaded = sys.modules.get(mod_key)
        if loaded is not None and hasattr(loaded, "yt_dlp"):
            setattr(loaded, "yt_dlp", mod)
    return mod


def activate_ytdlp_override(override_dir: Path = YTDLP_OVERRIDE_DIR) -> bool:
    """Prepend yt_dlp_override to sys.path before yt_dlp is imported; auto-rollback if corrupt."""
    ensure_directories()
    if not is_override_present(override_dir):
        return False
    _ensure_sys_path(override_dir, enable=True)
    try:
        mod = importlib.import_module("yt_dlp")
        _ = mod.YoutubeDL
        return True
    except Exception:
        # Auto-rollback: remove broken override so bundled yt_dlp loads cleanly
        shutil.rmtree(override_dir, ignore_errors=True)
        _ensure_sys_path(override_dir, enable=False)
        for mod_name in list(sys.modules.keys()):
            if mod_name == "yt_dlp" or mod_name.startswith("yt_dlp."):
                sys.modules.pop(mod_name, None)
        importlib.invalidate_caches()
        return False


def get_current_ytdlp_version() -> str:
    try:
        import yt_dlp

        return str(getattr(getattr(yt_dlp, "version", None), "__version__", "desconocida"))
    except Exception:
        return "desconocida"


def _fetch_pypi_wheel_info(timeout: float = 8.0) -> dict[str, Any]:
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(PYPI_YTDLP_JSON_URL, headers={"Accept": "application/json"})
        resp.raise_for_status()
        data = resp.json()

    latest = str((data.get("info") or {}).get("version") or "")
    wheel_url = ""
    wheel_sha256 = ""
    for item in data.get("urls") or []:
        if item.get("packagetype") == "bdist_wheel" and str(item.get("filename") or "").endswith("-py3-none-any.whl"):
            wheel_url = str(item.get("url") or "")
            wheel_sha256 = str((item.get("digests") or {}).get("sha256") or "")
            break

    if wheel_url:
        parsed = urlparse(wheel_url)
        if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_WHEEL_HOSTS:
            raise ValueError("URL de wheel de PyPI no permitida.")

    return {
        "latest": latest,
        "wheel_url": wheel_url,
        "sha256": wheel_sha256,
    }


def check_ytdlp_update(override_dir: Path = YTDLP_OVERRIDE_DIR) -> dict[str, Any]:
    current = get_current_ytdlp_version()
    override_active = is_override_present(override_dir)
    latest = current
    update_available = False
    error = ""
    try:
        info = _fetch_pypi_wheel_info(timeout=6.0)
        latest = info["latest"] or current
        update_available = is_newer_version(latest, current) and bool(info["wheel_url"])
    except Exception as exc:
        error = str(exc)[:140]
    return {
        "current": current,
        "latest": latest,
        "update_available": update_available,
        "override_active": override_active,
        "error": error,
    }


def _safe_extract_ytdlp_wheel(wheel_bytes: bytes, dest_dir: Path) -> None:
    """Extract only yt_dlp/ and yt_dlp*.dist-info/ with strict zip-slip protection."""
    dest_resolved = dest_dir.resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    extracted_pkg = False
    with zipfile.ZipFile(io.BytesIO(wheel_bytes), "r") as zf:
        for member in zf.infolist():
            name = member.filename.replace("\\", "/")
            if not name or name.endswith("/"):
                continue
            if not (name.startswith("yt_dlp/") or ".dist-info/" in name):
                continue
            target = (dest_dir / name).resolve()
            if not str(target).startswith(str(dest_resolved) + "\\") and not str(target).startswith(str(dest_resolved) + "/"):
                raise ValueError(f"Ruta inválida en wheel: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)
            if name == "yt_dlp/__init__.py":
                extracted_pkg = True
    if not extracted_pkg:
        raise RuntimeError("El paquete wheel no contiene yt_dlp/__init__.py.")


def update_ytdlp_now(
    override_dir: Path = YTDLP_OVERRIDE_DIR,
    force: bool = False,
) -> dict[str, Any]:
    """Download latest yt-dlp wheel from PyPI, verify SHA-256, install override, and hot-reload."""
    with _UPDATE_LOCK:
        ensure_directories()
        current = get_current_ytdlp_version()
        info = _fetch_pypi_wheel_info(timeout=10.0)
        latest = info["latest"] or current
        wheel_url = info["wheel_url"]
        expected_sha256 = info["sha256"].lower()

        if not force and not is_newer_version(latest, current):
            return {
                "updated": False,
                "already_latest": True,
                "current": current,
                "latest": latest,
                "override_active": is_override_present(override_dir),
                "message": f"yt-dlp ya está al día ({current}).",
            }

        if not wheel_url or not expected_sha256:
            raise RuntimeError("No se encontró el paquete wheel oficial con SHA-256 en PyPI.")

        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            resp = client.get(wheel_url)
            resp.raise_for_status()
            wheel_bytes = resp.content

        if len(wheel_bytes) > MAX_WHEEL_BYTES or len(wheel_bytes) < 100_000:
            raise RuntimeError("Tamaño de paquete yt-dlp inesperado.")

        actual_sha256 = hashlib.sha256(wheel_bytes).hexdigest().lower()
        if actual_sha256 != expected_sha256:
            raise RuntimeError("Fallo de verificación SHA-256 al descargar yt-dlp.")

        staging_dir = override_dir.parent / f"{override_dir.name}_staging"
        backup_dir = override_dir.parent / f"{override_dir.name}_bak"
        shutil.rmtree(staging_dir, ignore_errors=True)
        shutil.rmtree(backup_dir, ignore_errors=True)

        try:
            _safe_extract_ytdlp_wheel(wheel_bytes, staging_dir)
            if override_dir.exists():
                override_dir.rename(backup_dir)
            staging_dir.rename(override_dir)
            mod = _reload_ytdlp_in_memory(override_dir, use_override=True)
            new_ver = str(getattr(getattr(mod, "version", None), "__version__", latest))
            shutil.rmtree(backup_dir, ignore_errors=True)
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
            # Automatic rollback to backup or bundled version
            shutil.rmtree(staging_dir, ignore_errors=True)
            shutil.rmtree(override_dir, ignore_errors=True)
            if backup_dir.exists():
                try:
                    backup_dir.rename(override_dir)
                except Exception:
                    shutil.rmtree(backup_dir, ignore_errors=True)
            try:
                _reload_ytdlp_in_memory(override_dir, use_override=is_override_present(override_dir))
            except Exception:
                pass
            raise RuntimeError(f"Actualización revertida automáticamente: {exc}") from exc


def rollback_ytdlp_override(override_dir: Path = YTDLP_OVERRIDE_DIR) -> dict[str, Any]:
    """Remove any downloaded yt-dlp override and reload the bundled version."""
    with _UPDATE_LOCK:
        if override_dir.exists():
            shutil.rmtree(override_dir, ignore_errors=True)
        mod = _reload_ytdlp_in_memory(override_dir, use_override=False)
        ver = str(getattr(getattr(mod, "version", None), "__version__", "desconocida"))
        return {
            "rolled_back": True,
            "current": ver,
            "override_active": False,
            "message": f"Restaurada la versión incluida de yt-dlp ({ver}).",
        }


def schedule_background_auto_update(db: Any, on_updated: Any = None) -> None:
    """Check PyPI at most once every 24h in a daemon thread when auto_update_ytdlp is enabled."""
    def _worker() -> None:
        try:
            settings = db.get_settings()
            if not settings.get("auto_update_ytdlp", True):
                return
            last_check = float(settings.get("ytdlp_last_check_ts", 0) or 0)
            now = time.time()
            if now - last_check < AUTO_CHECK_INTERVAL_SEC:
                return
            db.save_settings({"ytdlp_last_check_ts": int(now)})
            status = check_ytdlp_update()
            if status.get("update_available"):
                res = update_ytdlp_now()
                if res.get("updated") and callable(on_updated):
                    on_updated(res)
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True, name="ytdlp-auto-update").start()
