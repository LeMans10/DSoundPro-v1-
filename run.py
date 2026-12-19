"""DSoundPro Launcher — Starts the Python server, displays Mobile QR URL, and opens the Desktop App."""

from __future__ import annotations

import argparse
import multiprocessing
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Callable

import uvicorn

from dsoundpro import __version__
from dsoundpro.config import (
    DATA_DIR,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DOWNLOADS_DIR,
    IS_FROZEN,
    STATIC_DIR,
    ensure_directories,
    get_local_ip,
)
from dsoundpro.ytdlp_updater import activate_ytdlp_override

activate_ytdlp_override()


def ensure_app_icons() -> None:
    """Generate crisp PNG icons for PWA, favicon, and mobile home screen if missing."""
    icons_dir = STATIC_DIR / "icons"
    icon_192 = icons_dir / "icon-192.png"
    icon_512 = icons_dir / "icon-512.png"
    if icon_192.is_file() and icon_512.is_file():
        return
    if IS_FROZEN:
        return

    icons_dir.mkdir(parents=True, exist_ok=True)
    from PIL import Image, ImageDraw

    def _draw_icon(size: int, dest: Path) -> None:
        img = Image.new("RGBA", (size, size), (8, 8, 10, 255))
        draw = ImageDraw.Draw(img)
        pad = int(size * 0.08)
        draw.ellipse((pad, pad, size - pad, size - pad), fill=(30, 215, 96, 255))
        cx, cy = size // 2, size // 2
        stroke = max(6, int(size * 0.068))
        for factor, y_shift in ((0.56, -0.05), (0.43, 0.09), (0.31, 0.22)):
            r = int(size * factor)
            bbox = (
                cx - r,
                int(cy + size * y_shift) - int(r * 0.42),
                cx + r,
                int(cy + size * y_shift) + int(r * 0.95),
            )
            draw.arc(bbox, start=212, end=328, fill=(8, 8, 10, 255), width=stroke)
        img.save(dest, format="PNG")

    _draw_icon(192, icon_192)
    _draw_icon(512, icon_512)


def find_available_port(preferred: int, max_tries: int = 20) -> int:
    """Return preferred port if free, otherwise pick the next available TCP port."""
    for port in range(preferred, preferred + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("0.0.0.0", port))
                return port
            except OSError:
                continue
    return preferred


def open_desktop_window(url: str, delay: float = 1.5, native_window: Any = None) -> None:
    """Focus the native desktop window if active, or open Edge/Chrome --app mode."""
    if native_window is not None:
        try:
            native_window.show()
            native_window.restore()
            if sys.platform.startswith("win") and getattr(native_window, "native", None) is not None:
                import ctypes

                hwnd = int(native_window.native.Handle.ToInt64())
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            return
        except Exception:
            pass
    if delay > 0:
        time.sleep(delay)
    if sys.platform.startswith("win"):
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
        ]
        for exe in candidates:
            if exe.is_file():
                try:
                    subprocess.Popen(
                        [str(exe), f"--app={url}", "--window-size=1280,820"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    return
                except Exception:
                    pass
    else:
        for cmd in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            found = shutil.which(cmd)
            if found:
                try:
                    subprocess.Popen([found, f"--app={url}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return
                except Exception:
                    pass
    webbrowser.open(url)


def print_banner(port: int) -> None:
    local_ip = get_local_ip()
    line = "=" * 62
    if sys.platform.startswith("win"):
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleTitleW(f"DSoundPro {__version__} — Tu Música Sin Límites")
        except Exception:
            pass
    print(f"\n{line}")
    print(f"   DSoundPro {__version__} — Tu Música Sin Límites (PC + Celular + MP3)")
    print(line)
    print(f"   Ordenador : http://localhost:{port}")
    print(f"   Celular   : http://{local_ip}:{port}  (mismo Wi-Fi)")
    print(f"   Descargas : {DOWNLOADS_DIR}")
    print("   Bandeja   : Icono activo en la bandeja del sistema (clic derecho para menú)")
    print(f"{line}\n")


def start_windows_system_tray(
    url: str,
    on_quit: Callable[[], None],
    hide_console_initially: bool = False,
    on_open: Callable[[], None] | None = None,
) -> Callable[[], None]:
    """Zero-dependency native Windows System Tray icon (open app, toggle console, quit)."""
    if not sys.platform.startswith("win"):
        return lambda: None

    tray_hwnd_holder: list[int] = []

    def _tray_thread() -> None:
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            shell32 = ctypes.windll.shell32

            # Explicit argtypes/restypes for 64-bit Windows pointer safety
            LRESULT = ctypes.c_ssize_t
            WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

            class WNDCLASSW(ctypes.Structure):
                _fields_ = [
                    ("style", wintypes.UINT),
                    ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HINSTANCE),
                    ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HANDLE),
                    ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR),
                    ("lpszClassName", wintypes.LPCWSTR),
                ]

            class NOTIFYICONDATAW(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("hWnd", wintypes.HWND),
                    ("uID", wintypes.UINT),
                    ("uFlags", wintypes.UINT),
                    ("uCallbackMessage", wintypes.UINT),
                    ("hIcon", wintypes.HICON),
                    ("szTip", wintypes.WCHAR * 128),
                ]

            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE
            kernel32.GetConsoleWindow.argtypes = []
            kernel32.GetConsoleWindow.restype = wintypes.HWND

            user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.DefWindowProcW.restype = LRESULT
            user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
            user32.RegisterClassW.restype = wintypes.ATOM
            user32.CreateWindowExW.argtypes = [
                wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
            ]
            user32.CreateWindowExW.restype = wintypes.HWND
            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                ctypes.c_int, ctypes.c_int, wintypes.UINT,
            ]
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
            user32.LoadIconW.restype = wintypes.HICON
            user32.CreatePopupMenu.argtypes = []
            user32.CreatePopupMenu.restype = wintypes.HMENU
            user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
            user32.AppendMenuW.restype = wintypes.BOOL
            user32.TrackPopupMenu.argtypes = [
                wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
            ]
            user32.TrackPopupMenu.restype = wintypes.BOOL
            user32.DestroyMenu.argtypes = [wintypes.HMENU]
            user32.DestroyMenu.restype = wintypes.BOOL
            user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.ShowWindow.restype = wintypes.BOOL
            user32.SetForegroundWindow.argtypes = [wintypes.HWND]
            user32.SetForegroundWindow.restype = wintypes.BOOL
            user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.PostMessageW.restype = wintypes.BOOL
            user32.DestroyWindow.argtypes = [wintypes.HWND]
            user32.DestroyWindow.restype = wintypes.BOOL
            shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
            shell32.Shell_NotifyIconW.restype = wintypes.BOOL

            WM_DESTROY = 0x0002
            WM_CLOSE = 0x0010
            WM_COMMAND = 0x0111
            WM_USER = 0x0400
            WM_TRAY = WM_USER + 20
            WM_LBUTTONUP = 0x0202
            WM_LBUTTONDBLCLK = 0x0203
            WM_RBUTTONUP = 0x0205
            NIM_ADD = 0x00000000
            NIM_DELETE = 0x00000002
            NIF_MESSAGE = 0x00000001
            NIF_ICON = 0x00000002
            NIF_TIP = 0x00000004
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            LR_DEFAULTSIZE = 0x0040
            MF_STRING = 0x0000
            MF_SEPARATOR = 0x0800
            TPM_LEFTALIGN = 0x0000
            TPM_BOTTOMALIGN = 0x0020
            TPM_RETURNCMD = 0x0100
            SW_HIDE = 0
            SW_SHOW = 5

            ID_OPEN = 1001
            ID_TOGGLE_CONSOLE = 1002
            ID_EXIT = 1003
            ID_OPEN_DOWNLOADS = 1004

            console_hwnd = kernel32.GetConsoleWindow()
            console_visible = [True]
            if hide_console_initially and console_hwnd:
                time.sleep(1.2)
                user32.ShowWindow(console_hwnd, SW_HIDE)
                console_visible[0] = False

            nid_holder: list[NOTIFYICONDATAW] = []

            def _wnd_proc(hwnd, msg, wparam, lparam):
                if msg == WM_TRAY:
                    ev = lparam & 0xFFFF
                    if ev in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                        if on_open is not None:
                            threading.Thread(target=on_open, daemon=True).start()
                        else:
                            threading.Thread(target=open_desktop_window, args=(url, 0.0), daemon=True).start()
                        return 0
                    if ev == WM_RBUTTONUP:
                        hmenu = user32.CreatePopupMenu()
                        user32.AppendMenuW(hmenu, MF_STRING, ID_OPEN, "Abrir DSoundPro")
                        user32.AppendMenuW(hmenu, MF_STRING, ID_OPEN_DOWNLOADS, "Abrir carpeta de descargas")
                        if console_hwnd:
                            lbl = "Ocultar consola" if console_visible[0] else "Mostrar consola"
                            user32.AppendMenuW(hmenu, MF_STRING, ID_TOGGLE_CONSOLE, lbl)
                        user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
                        user32.AppendMenuW(hmenu, MF_STRING, ID_EXIT, "Salir de DSoundPro")
                        pt = wintypes.POINT()
                        user32.GetCursorPos(ctypes.byref(pt))
                        user32.SetForegroundWindow(hwnd)
                        cmd = user32.TrackPopupMenu(
                            hmenu, TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RETURNCMD, pt.x, pt.y, 0, hwnd, None
                        )
                        user32.DestroyMenu(hmenu)
                        if cmd == ID_OPEN:
                            if on_open is not None:
                                threading.Thread(target=on_open, daemon=True).start()
                            else:
                                threading.Thread(target=open_desktop_window, args=(url, 0.0), daemon=True).start()
                        elif cmd == ID_OPEN_DOWNLOADS:
                            try:
                                DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
                                os.startfile(str(DOWNLOADS_DIR))
                            except Exception:
                                pass
                        elif cmd == ID_TOGGLE_CONSOLE and console_hwnd:
                            if console_visible[0]:
                                user32.ShowWindow(console_hwnd, SW_HIDE)
                                console_visible[0] = False
                            else:
                                user32.ShowWindow(console_hwnd, SW_SHOW)
                                user32.SetForegroundWindow(console_hwnd)
                                console_visible[0] = True
                        elif cmd == ID_EXIT:
                            if nid_holder:
                                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid_holder[0]))
                                nid_holder.clear()
                            user32.PostQuitMessage(0)
                            on_quit()
                        return 0
                elif msg == WM_CLOSE:
                    user32.DestroyWindow(hwnd)
                    return 0
                elif msg == WM_COMMAND:
                    return 0
                elif msg == WM_DESTROY:
                    if nid_holder:
                        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid_holder[0]))
                        nid_holder.clear()
                    user32.PostQuitMessage(0)
                    return 0
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            wnd_proc_cb = WNDPROC(_wnd_proc)
            hinstance = kernel32.GetModuleHandleW(None)
            cls_name = "DSoundProTrayWindowClass"
            wc = WNDCLASSW()
            wc.lpfnWndProc = wnd_proc_cb
            wc.hInstance = hinstance
            wc.lpszClassName = cls_name
            user32.RegisterClassW(ctypes.byref(wc))

            hwnd = user32.CreateWindowExW(0, cls_name, "DSoundProTray", 0, 0, 0, 0, 0, 0, 0, hinstance, None)
            if not hwnd:
                return
            tray_hwnd_holder.append(int(hwnd))

            ico_path = STATIC_DIR / "icons" / "dsoundpro.ico"
            hicon = None
            if ico_path.is_file():
                hicon = user32.LoadImageW(0, str(ico_path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
            if not hicon:
                hicon = user32.LoadIconW(0, 32512)  # IDI_APPLICATION

            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = hwnd
            nid.uID = 1
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = WM_TRAY
            nid.hIcon = hicon
            nid.szTip = "DSoundPro — Tu Música Sin Límites"
            nid_holder.append(nid)
            shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            pass

    threading.Thread(target=_tray_thread, daemon=True).start()

    def _stop_tray() -> None:
        if tray_hwnd_holder:
            try:
                import ctypes
                ctypes.windll.user32.PostMessageW(tray_hwnd_holder[0], 0x0010, 0, 0)  # WM_CLOSE
            except Exception:
                pass

    return _stop_tray


def _wait_for_server(port: int, timeout: float = 10.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return
        except OSError:
            time.sleep(0.08)


def _run_native_windows_app(
    url: str,
    server: Any,
    server_thread: threading.Thread,
    use_tray: bool,
) -> bool:
    """Launch DSoundPro inside an Edge WebView2 window with native Taskbar ThumbBar controls."""
    try:
        import json
        import webview
        from dsoundpro.win_taskbar import WindowsTaskbarControls
    except Exception:
        return False

    state_lock = threading.Lock()
    taskbar_holder: list[WindowsTaskbarControls] = []
    window_holder: list[Any] = []

    def _invoke_ui(fn: Callable[[], None]) -> None:
        if not window_holder:
            return
        win = window_holder[0]
        native = getattr(win, "native", None)
        if native is None:
            return
        try:
            from System import Action

            native.BeginInvoke(Action(fn))
        except Exception:
            try:
                fn()
            except Exception:
                pass

    class _DesktopJsApi:
        def update_playback_state(self, title: str = "", artist: str = "", is_playing: bool = False) -> None:
            def _apply() -> None:
                with state_lock:
                    if taskbar_holder:
                        taskbar_holder[0].update_state(bool(is_playing), str(title or ""), str(artist or ""))

            _invoke_ui(_apply)

    def _dispatch_action(action: str) -> None:
        if not window_holder:
            return
        try:
            js = f"window.__dsoundTaskbarAction && window.__dsoundTaskbarAction({json.dumps(action)});"
            window_holder[0].evaluate_js(js)
        except Exception:
            pass

    def _on_shown() -> None:
        def _attach() -> None:
            if not window_holder:
                return
            win = window_holder[0]
            native = getattr(win, "native", None)
            if native is None:
                return
            try:
                hwnd = int(native.Handle.ToInt64())
            except Exception:
                return

            # Set crisp DSoundPro Win32 icon on window + taskbar
            try:
                import ctypes

                ico_path = STATIC_DIR / "icons" / "dsoundpro.ico"
                if ico_path.is_file():
                    user32 = ctypes.windll.user32
                    hicon_big = user32.LoadImageW(0, str(ico_path), 1, 32, 32, 0x0010)
                    hicon_sm = user32.LoadImageW(0, str(ico_path), 1, 16, 16, 0x0010)
                    if hicon_big:
                        user32.SendMessageW(hwnd, 0x0080, 1, hicon_big)  # WM_SETICON ICON_BIG
                    if hicon_sm:
                        user32.SendMessageW(hwnd, 0x0080, 0, hicon_sm)  # WM_SETICON ICON_SMALL
            except Exception:
                pass

            with state_lock:
                if not taskbar_holder:
                    taskbar_holder.append(WindowsTaskbarControls(hwnd, _dispatch_action))

        _invoke_ui(_attach)

    def _on_closing() -> None:
        with state_lock:
            if taskbar_holder:
                try:
                    taskbar_holder[0].cleanup()
                except Exception:
                    pass
                taskbar_holder.clear()
        server.should_exit = True

    _wait_for_server(int(url.rsplit(":", 1)[-1]))

    win = webview.create_window(
        "DSoundPro — Tu Música Sin Límites",
        url=url,
        width=1280,
        height=820,
        min_size=(840, 600),
        background_color="#09090b",
        js_api=_DesktopJsApi(),
    )
    window_holder.append(win)
    win.events.shown += _on_shown
    win.events.closing += _on_closing

    stop_tray: Callable[[], None] = lambda: None
    if use_tray:
        def _quit_all() -> None:
            server.should_exit = True
            try:
                win.destroy()
            except Exception:
                pass

        stop_tray = start_windows_system_tray(
            url,
            _quit_all,
            hide_console_initially=IS_FROZEN,
            on_open=lambda: open_desktop_window(url, 0.0, native_window=win),
        )

    cache_dir = DATA_DIR / "webview_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    try:
        webview.start(
            gui="edgechromium",
            private_mode=False,
            storage_path=str(cache_dir),
        )
    except Exception:
        stop_tray()
        return False
    finally:
        stop_tray()
        server.should_exit = True
        if server_thread.is_alive():
            server_thread.join(timeout=2.5)
    return True


def main() -> None:
    multiprocessing.freeze_support()

    parser = argparse.ArgumentParser(description="Inicia DSoundPro")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Host de escucha (por defecto 0.0.0.0)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Puerto (por defecto 8765)")
    parser.add_argument("--no-browser", action="store_true", help="No abrir ventana automáticamente")
    parser.add_argument("--no-tray", action="store_true", help="No mostrar icono en la bandeja del sistema")
    args = parser.parse_args()

    ensure_directories()
    ensure_app_icons()

    port = find_available_port(args.port)
    url = f"http://localhost:{port}"
    print_banner(port)

    from dsoundpro.server import app

    config = uvicorn.Config(
        app,
        host=args.host,
        port=port,
        log_level="warning" if IS_FROZEN else "info",
        use_colors=not IS_FROZEN,
    )
    server = uvicorn.Server(config)

    if not args.no_browser and sys.platform.startswith("win"):
        server_thread = threading.Thread(target=server.run, daemon=True)
        server_thread.start()
        if _run_native_windows_app(url, server, server_thread, use_tray=not args.no_tray):
            return
        server.should_exit = True
        if server_thread.is_alive():
            server_thread.join(timeout=2.5)
        server = uvicorn.Server(config)

    if not args.no_browser:
        threading.Thread(
            target=open_desktop_window,
            args=(url,),
            daemon=True,
        ).start()

    stop_tray: Callable[[], None] = lambda: None
    if not args.no_tray and sys.platform.startswith("win"):
        def _quit_server() -> None:
            server.should_exit = True
        stop_tray = start_windows_system_tray(url, _quit_server, hide_console_initially=IS_FROZEN)

    try:
        server.run()
    finally:
        stop_tray()


if __name__ == "__main__":
    main()
