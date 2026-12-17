"""DSoundPro Telemetry Module — Sentry/GlitchTip SDK integration with strict PII scrubbing."""

from __future__ import annotations

import os
import platform as _platform
import re
import threading
import uuid
from typing import Any

from . import __version__
from .config import IS_FROZEN

# Release channel controls default opt-in behavior:
# - "beta": telemetry enabled by default with first-run notice + toggle to disable.
# - "prod": telemetry disabled by default with first-run opt-in prompt.
TELEMETRY_RELEASE_CHANNEL: str = os.environ.get("DSOUNDPRO_CHANNEL", "beta").strip().lower()
if TELEMETRY_RELEASE_CHANNEL not in ("beta", "prod"):
    TELEMETRY_RELEASE_CHANNEL = "beta"

TELEMETRY_DEFAULT_ENABLED: bool = TELEMETRY_RELEASE_CHANNEL != "prod"
DEFAULT_TELEMETRY_DSN: str = os.environ.get(
    "DSOUNDPRO_TELEMETRY_DSN",
    "https://d8701aef537347aba2dad0f995587000@telemetry.gardic-coder.dev/1",
).strip()

_LOCK = threading.RLock()
_STATE: dict[str, Any] = {
    "enabled": False,
    "dsn": "",
    "install_id": "",
    "platform": "",
    "initialized": False,
}

_PATH_RE = re.compile(r"([A-Za-z]:\\Users\\|/home/|/Users/)[^\\/\s\"']+")
_TOKEN_QS_RE = re.compile(r"([?&]token=)[^&\s\"']+", re.IGNORECASE)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE)
_COOKIE_RE = re.compile(r"(dsoundpro_session=)[^;\s\"']+", re.IGNORECASE)


def scrub_text(value: str) -> str:
    """Redact local usernames/paths and auth tokens from any telemetry string."""
    if not value:
        return value
    cleaned = _PATH_RE.sub(r"\1<USER>", value)
    cleaned = _TOKEN_QS_RE.sub(r"\1<REDACTED>", cleaned)
    cleaned = _BEARER_RE.sub(r"\1<REDACTED>", cleaned)
    cleaned = _COOKIE_RE.sub(r"\1<REDACTED>", cleaned)
    return cleaned


def _scrub_recursive(obj: Any, depth: int = 0) -> Any:
    if depth > 8:
        return obj
    if isinstance(obj, str):
        return scrub_text(obj)
    if isinstance(obj, list):
        return [_scrub_recursive(item, depth + 1) for item in obj]
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if kl in ("x-dsound-token", "authorization", "cookie", "set-cookie", "password", "secret"):
                out[k] = "<REDACTED>"
            else:
                out[k] = _scrub_recursive(v, depth + 1)
        return out
    return obj


def scrub_event(event: dict[str, Any], _hint: dict[str, Any] | None = None) -> dict[str, Any]:
    """Sentry/GlitchTip before_send hook that strips PII, IPs, paths, and session tokens."""
    if not isinstance(event, dict):
        return event
    user = event.get("user")
    if isinstance(user, dict):
        user.pop("ip_address", None)
        user.pop("email", None)
        user.pop("username", None)
    req = event.get("request")
    if isinstance(req, dict):
        req.pop("cookies", None)
        env = req.get("env")
        if isinstance(env, dict):
            env.pop("REMOTE_ADDR", None)
    return _scrub_recursive(event)


def detect_platform_name() -> str:
    sys_name = _platform.system().strip()
    if sys_name == "Windows":
        return "Windows"
    if sys_name == "Linux":
        return "Linux"
    if sys_name == "Darwin":
        return "macOS"
    return sys_name or "Desktop"


def _get_yt_dlp_version() -> str:
    try:
        import yt_dlp

        return str(getattr(getattr(yt_dlp, "version", None), "__version__", "unknown"))
    except Exception:
        return "unknown"


def is_valid_dsn(dsn: str) -> bool:
    s = (dsn or "").strip()
    return s.startswith("https://") or s.startswith("http://")


def get_telemetry_status() -> dict[str, Any]:
    with _LOCK:
        return {
            "enabled": bool(_STATE["enabled"]),
            "configured": bool(_STATE["enabled"] and _STATE["initialized"] and _STATE["dsn"]),
            "channel": TELEMETRY_RELEASE_CHANNEL,
            "default_enabled": TELEMETRY_DEFAULT_ENABLED,
            "platform": _STATE["platform"] or detect_platform_name(),
        }


def configure_telemetry(
    enabled: bool,
    dsn: str = "",
    install_id: str = "",
    platform_name: str | None = None,
) -> dict[str, Any]:
    """Initialize or disable sentry_sdk dynamically from runtime settings."""
    with _LOCK:
        clean_dsn = (dsn or DEFAULT_TELEMETRY_DSN or "").strip()
        plat = platform_name or detect_platform_name()
        inst_id = (install_id or "").strip() or str(uuid.uuid4())
        _STATE["enabled"] = bool(enabled)
        _STATE["dsn"] = clean_dsn
        _STATE["install_id"] = inst_id
        _STATE["platform"] = plat

        try:
            import sentry_sdk
        except ImportError:
            _STATE["initialized"] = False
            return get_telemetry_status()

        if not enabled or not is_valid_dsn(clean_dsn):
            try:
                sentry_sdk.init(dsn=None)
            except Exception:
                pass
            _STATE["initialized"] = False
            return get_telemetry_status()

        integrations = []
        try:
            from sentry_sdk.integrations.fastapi import FastApiIntegration

            integrations.append(FastApiIntegration())
        except Exception:
            pass
        try:
            from sentry_sdk.integrations.httpx import HttpxIntegration

            integrations.append(HttpxIntegration())
        except Exception:
            pass

        try:
            sentry_sdk.init(
                dsn=clean_dsn,
                release=f"dsoundpro@{__version__}",
                environment=TELEMETRY_RELEASE_CHANNEL,
                send_default_pii=False,
                traces_sample_rate=0.0,
                before_send=scrub_event,
                integrations=integrations,
                shutdown_timeout=2,
            )
            sentry_sdk.set_user({"id": inst_id})
            sentry_sdk.set_tag("platform", plat)
            sentry_sdk.set_tag("app_version", __version__)
            sentry_sdk.set_tag("yt_dlp_version", _get_yt_dlp_version())
            sentry_sdk.set_tag("is_frozen", str(IS_FROZEN).lower())
            sentry_sdk.set_tag("channel", TELEMETRY_RELEASE_CHANNEL)
            _STATE["initialized"] = True
        except Exception:
            _STATE["initialized"] = False

        return get_telemetry_status()


def _new_scope(sentry_sdk: Any) -> Any:
    if hasattr(sentry_sdk, "new_scope"):
        return sentry_sdk.new_scope()
    return sentry_sdk.push_scope()


def capture_exception_safe(
    exc: BaseException,
    context: dict[str, Any] | None = None,
    tags: dict[str, str] | None = None,
) -> str | None:
    """Safely send a backend exception to GlitchTip/Sentry if telemetry is active."""
    with _LOCK:
        if not (_STATE["enabled"] and _STATE["initialized"]):
            return None
    try:
        import sentry_sdk

        with _new_scope(sentry_sdk) as scope:
            if tags:
                for k, v in tags.items():
                    scope.set_tag(str(k), scrub_text(str(v)))
            if context:
                scope.set_context("dsoundpro_context", _scrub_recursive(context))
            return sentry_sdk.capture_exception(exc)
    except Exception:
        return None


def capture_frontend_event(payload: dict[str, Any]) -> str | None:
    """Forward a sanitized frontend JS/Audio/API error event to GlitchTip/Sentry."""
    with _LOCK:
        if not (_STATE["enabled"] and _STATE["initialized"]):
            return None
    try:
        import sentry_sdk

        category = scrub_text(str(payload.get("category") or "js_runtime"))
        level = str(payload.get("level") or "error").lower()
        if level not in ("fatal", "error", "warning", "info", "debug"):
            level = "error"
        error_type = scrub_text(str(payload.get("error_type") or "FrontendError"))
        message = scrub_text(str(payload.get("message") or "Frontend error"))
        stack = scrub_text(str(payload.get("stack") or ""))
        context = _scrub_recursive(payload.get("context") or {})
        breadcrumbs = _scrub_recursive(payload.get("breadcrumbs") or [])

        with _new_scope(sentry_sdk) as scope:
            scope.set_tag("source", "frontend")
            scope.set_tag("category", category)
            if isinstance(context, dict) and context.get("client_platform"):
                scope.set_tag("client_platform", str(context["client_platform"]))
            scope.fingerprint = [category, error_type, message[:120]]
            scope.set_context("frontend", context if isinstance(context, dict) else {"raw": context})
            if stack:
                scope.set_extra("js_stack", stack)
            if isinstance(breadcrumbs, list):
                for bc in breadcrumbs[-20:]:
                    if isinstance(bc, dict):
                        sentry_sdk.add_breadcrumb(
                            category=str(bc.get("category") or "ui"),
                            message=str(bc.get("message") or ""),
                            level=str(bc.get("level") or "info"),
                            data=bc.get("data") if isinstance(bc.get("data"), dict) else None,
                        )
            return sentry_sdk.capture_message(f"[{error_type}] {message}", level=level)
    except Exception:
        return None


def capture_bug_report(
    category: str,
    description: str,
    diagnostics: dict[str, Any] | None = None,
    breadcrumbs: list[dict[str, Any]] | None = None,
    client_meta: dict[str, Any] | None = None,
) -> str | None:
    """Send a manual user bug report with diagnostics snapshot attached."""
    with _LOCK:
        if not (_STATE["enabled"] and _STATE["initialized"]):
            return None
    try:
        import sentry_sdk

        clean_cat = scrub_text(str(category or "other"))[:48]
        clean_desc = scrub_text(str(description or ""))[:3000]
        with _new_scope(sentry_sdk) as scope:
            scope.set_tag("source", "user_bug_report")
            scope.set_tag("report_category", clean_cat)
            if isinstance(client_meta, dict) and client_meta.get("client_platform"):
                scope.set_tag("client_platform", str(client_meta["client_platform"]))
            scope.fingerprint = ["user_bug_report", clean_cat, clean_desc[:80]]
            if diagnostics:
                scope.set_context("diagnostics", _scrub_recursive(diagnostics))
            if client_meta:
                scope.set_context("client", _scrub_recursive(client_meta))
            if isinstance(breadcrumbs, list):
                for bc in breadcrumbs[-20:]:
                    if isinstance(bc, dict):
                        sentry_sdk.add_breadcrumb(
                            category=str(bc.get("category") or "ui"),
                            message=str(bc.get("message") or ""),
                            level=str(bc.get("level") or "info"),
                        )
            event_id = sentry_sdk.capture_message(
                f"[Bug Report - {clean_cat}] {clean_desc}",
                level="warning",
            )
        sentry_sdk.flush(timeout=4.0)
        return event_id
    except Exception:
        return None


def send_test_event() -> dict[str, Any]:
    """Send a test event and flush immediately to verify end-to-end connectivity."""
    with _LOCK:
        if not _STATE["enabled"]:
            return {"ok": False, "detail": "La telemetría está desactivada en Configuración."}
        if not is_valid_dsn(_STATE["dsn"]):
            return {"ok": False, "detail": "No hay un DSN válido configurado (ej. https://key@telemetry.tudominio.com/1)."}
        if not _STATE["initialized"]:
            return {"ok": False, "detail": "El SDK sentry-sdk no está inicializado."}
    try:
        import sentry_sdk

        with _new_scope(sentry_sdk) as scope:
            scope.set_tag("source", "connectivity_test")
            scope.fingerprint = ["dsoundpro_connectivity_test", _STATE["platform"]]
            event_id = sentry_sdk.capture_message(
                f"DSoundPro Telemetry Test ({_STATE['platform']} / {__version__})",
                level="info",
            )
        sentry_sdk.flush(timeout=5.0)
        return {
            "ok": bool(event_id),
            "event_id": event_id,
            "platform": _STATE["platform"],
            "channel": TELEMETRY_RELEASE_CHANNEL,
        }
    except Exception as exc:
        return {"ok": False, "detail": scrub_text(str(exc))[:200]}
