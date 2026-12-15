"""Windows Taskbar Thumbnail Toolbar (ITaskbarList3) for DSoundPro.

Adds native Prev / Play-Pause / Next playback buttons to the Windows taskbar
hover preview of the desktop player window, and updates the Play/Pause icon
and tooltip in real time.
"""

from __future__ import annotations

import ctypes
import sys
import threading
from ctypes import wintypes
from typing import Callable

from PIL import Image, ImageDraw

BTN_PREV = 4101
BTN_PLAY_PAUSE = 4102
BTN_NEXT = 4103

WM_COMMAND = 0x0111
WM_NCDESTROY = 0x0082
THBN_CLICKED = 0x1800
GWLP_WNDPROC = -4

THB_BITMAP = 0x1
THB_ICON = 0x2
THB_TOOLTIP = 0x4
THB_FLAGS = 0x8

THBF_ENABLED = 0x0


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, s: str) -> "GUID":
        import uuid

        u = uuid.UUID(s)
        data4 = (ctypes.c_ubyte * 8)(*u.bytes[8:])
        return cls(u.time_low, u.time_mid, u.time_hi_version, data4)


class THUMBBUTTON(ctypes.Structure):
    _fields_ = [
        ("dwMask", wintypes.DWORD),
        ("iId", wintypes.UINT),
        ("iBitmap", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 260),
        ("dwFlags", wintypes.DWORD),
    ]


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def _create_hicon_from_pil(img: Image.Image) -> int:
    """Convert an RGBA Pillow image into a Win32 HICON."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    # Convert RGBA -> BGRA bottom-up for CreateDIBSection
    r, g, b, a = rgba.split()
    bgra = Image.merge("RGBA", (b, g, r, a)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    raw_bytes = bgra.tobytes()

    gdi32 = ctypes.windll.gdi32
    user32 = ctypes.windll.user32

    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = h
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0  # BI_RGB

    bits = ctypes.c_void_p()
    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.c_void_p,
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    hbm_color = gdi32.CreateDIBSection(0, ctypes.byref(bmi), 0, ctypes.byref(bits), 0, 0)
    if not hbm_color:
        return 0
    ctypes.memmove(bits.value, raw_bytes, len(raw_bytes))

    gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
    gdi32.CreateBitmap.restype = wintypes.HBITMAP
    hbm_mask = gdi32.CreateBitmap(w, h, 1, 1, None)

    ii = ICONINFO()
    ii.fIcon = True
    ii.xHotspot = 0
    ii.yHotspot = 0
    ii.hbmMask = hbm_mask
    ii.hbmColor = hbm_color

    user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
    user32.CreateIconIndirect.restype = wintypes.HICON
    hicon = user32.CreateIconIndirect(ctypes.byref(ii))

    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject(hbm_color)
    if hbm_mask:
        gdi32.DeleteObject(hbm_mask)
    return int(hicon or 0)


def _render_transport_icons(size: int = 32) -> dict[str, int]:
    """Render crisp white media transport icons for the Windows taskbar preview."""
    fg = (245, 247, 255, 255)
    icons: dict[str, int] = {}

    # Previous (bar + left-pointing triangle)
    im_prev = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im_prev)
    d.rounded_rectangle((6, 7, 10, size - 7), radius=1, fill=fg)
    d.polygon([(11, size // 2), (size - 6, 7), (size - 6, size - 7)], fill=fg)
    icons["prev"] = _create_hicon_from_pil(im_prev)

    # Next (right-pointing triangle + bar)
    im_next = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im_next)
    d.polygon([(6, 7), (size - 11, size // 2), (6, size - 7)], fill=fg)
    d.rounded_rectangle((size - 10, 7, size - 6, size - 7), radius=1, fill=fg)
    icons["next"] = _create_hicon_from_pil(im_next)

    # Play (right-pointing triangle)
    im_play = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im_play)
    d.polygon([(9, 6), (size - 6, size // 2), (9, size - 6)], fill=fg)
    icons["play"] = _create_hicon_from_pil(im_play)

    # Pause (two rounded bars)
    im_pause = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im_pause)
    d.rounded_rectangle((8, 6, 13, size - 6), radius=2, fill=fg)
    d.rounded_rectangle((size - 13, 6, size - 8, size - 6), radius=2, fill=fg)
    icons["pause"] = _create_hicon_from_pil(im_pause)

    return icons


class WindowsTaskbarControls:
    """Attaches Prev / Play-Pause / Next buttons to a Windows HWND via ITaskbarList3."""

    def __init__(self, hwnd: int, on_action: Callable[[str], None]) -> None:
        self.hwnd = int(hwnd)
        self.on_action = on_action
        self._lock = threading.Lock()
        self._is_playing = False
        self._taskbar_ptr = ctypes.c_void_p()
        self._buttons_added = False
        self._icons: dict[str, int] = {}
        self._old_wnd_proc = 0
        self._new_wnd_proc_ref = None
        self._taskbar_created_msg = 0

        if not sys.platform.startswith("win") or not self.hwnd:
            return
        self._setup_on_ui_thread()

    def _create_taskbar_list3(self) -> ctypes.c_void_p:
        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED

        clsid = GUID.from_str("{56FDF344-FD6D-11d0-958A-006097C9A090}")
        iid = GUID.from_str("{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}")
        ptr = ctypes.c_void_p()

        ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(GUID),
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        ole32.CoCreateInstance.restype = ctypes.c_long
        hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 0x1, ctypes.byref(iid), ctypes.byref(ptr))
        if hr != 0 or not ptr.value:
            return ctypes.c_void_p()

        # Call HrInit() at vtable index 3
        vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        hr_init = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtable[3])
        hr_init(ptr)
        return ptr

    def _call_thumb_bar(self, vtable_idx: int, buttons: list[THUMBBUTTON]) -> bool:
        if not self._taskbar_ptr.value or not self.hwnd:
            return False
        arr = (THUMBBUTTON * len(buttons))(*buttons)
        vtable = ctypes.cast(self._taskbar_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn = ctypes.WINFUNCTYPE(
            ctypes.c_long,
            ctypes.c_void_p,
            wintypes.HWND,
            wintypes.UINT,
            ctypes.POINTER(THUMBBUTTON),
        )(vtable[vtable_idx])
        hr = fn(self._taskbar_ptr, self.hwnd, len(buttons), arr)
        return hr == 0

    def _build_buttons(self) -> list[THUMBBUTTON]:
        b_prev = THUMBBUTTON()
        b_prev.dwMask = THB_ICON | THB_TOOLTIP | THB_FLAGS
        b_prev.iId = BTN_PREV
        b_prev.hIcon = self._icons.get("prev", 0)
        b_prev.szTip = "Anterior"
        b_prev.dwFlags = THBF_ENABLED

        b_play = THUMBBUTTON()
        b_play.dwMask = THB_ICON | THB_TOOLTIP | THB_FLAGS
        b_play.iId = BTN_PLAY_PAUSE
        b_play.hIcon = self._icons.get("pause" if self._is_playing else "play", 0)
        b_play.szTip = "Pausar" if self._is_playing else "Reproducir"
        b_play.dwFlags = THBF_ENABLED

        b_next = THUMBBUTTON()
        b_next.dwMask = THB_ICON | THB_TOOLTIP | THB_FLAGS
        b_next.iId = BTN_NEXT
        b_next.hIcon = self._icons.get("next", 0)
        b_next.szTip = "Siguiente"
        b_next.dwFlags = THBF_ENABLED

        return [b_prev, b_play, b_next]

    def _add_or_refresh_buttons(self) -> None:
        if not self._taskbar_ptr.value:
            self._taskbar_ptr = self._create_taskbar_list3()
        if not self._taskbar_ptr.value:
            return
        btns = self._build_buttons()
        if not self._buttons_added:
            if self._call_thumb_bar(15, btns):  # ThumbBarAddButtons
                self._buttons_added = True
        else:
            self._call_thumb_bar(16, btns)  # ThumbBarUpdateButtons

    def _setup_on_ui_thread(self) -> None:
        user32 = ctypes.windll.user32
        self._icons = _render_transport_icons(32)
        self._taskbar_created_msg = user32.RegisterWindowMessageW("TaskbarButtonCreated")
        self._taskbar_ptr = self._create_taskbar_list3()
        self._add_or_refresh_buttons()

        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallWindowProcW.restype = LRESULT
        user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        user32.SetWindowLongPtrW.restype = ctypes.c_void_p

        def _subclass_proc(hwnd, msg, wparam, lparam):
            if msg == WM_COMMAND:
                hiword = (int(wparam) >> 16) & 0xFFFF
                loword = int(wparam) & 0xFFFF
                if hiword == THBN_CLICKED:
                    action = {
                        BTN_PREV: "prev",
                        BTN_PLAY_PAUSE: "play_pause",
                        BTN_NEXT: "next",
                    }.get(loword)
                    if action:
                        threading.Thread(target=self.on_action, args=(action,), daemon=True).start()
                        return 0
            elif self._taskbar_created_msg and msg == self._taskbar_created_msg:
                self._buttons_added = False
                self._add_or_refresh_buttons()
            elif msg == WM_NCDESTROY:
                self.cleanup()
            return user32.CallWindowProcW(self._old_wnd_proc, hwnd, msg, wparam, lparam)

        self._new_wnd_proc_ref = WNDPROC(_subclass_proc)
        new_ptr = ctypes.cast(self._new_wnd_proc_ref, ctypes.c_void_p).value
        prev_ptr = user32.SetWindowLongPtrW(self.hwnd, GWLP_WNDPROC, new_ptr)
        self._old_wnd_proc = int(prev_ptr or 0)

    def update_state(self, is_playing: bool, title: str = "", artist: str = "") -> None:
        """Update Play/Pause button icon + taskbar preview tooltip."""
        if not sys.platform.startswith("win") or not self._taskbar_ptr.value or not self.hwnd:
            return
        with self._lock:
            self._is_playing = bool(is_playing)
            b_play = THUMBBUTTON()
            b_play.dwMask = THB_ICON | THB_TOOLTIP | THB_FLAGS
            b_play.iId = BTN_PLAY_PAUSE
            b_play.hIcon = self._icons.get("pause" if self._is_playing else "play", 0)
            b_play.szTip = "Pausar" if self._is_playing else "Reproducir"
            b_play.dwFlags = THBF_ENABLED
            self._call_thumb_bar(16, [b_play])

            if title:
                tip = f"{title} — {artist}" if artist else title
                vtable = ctypes.cast(self._taskbar_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                set_tip = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, wintypes.HWND, wintypes.LPCWSTR
                )(vtable[19])  # SetThumbnailTooltip
                set_tip(self._taskbar_ptr, self.hwnd, tip[:255])

    def cleanup(self) -> None:
        user32 = ctypes.windll.user32
        if self._old_wnd_proc and self.hwnd:
            try:
                user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
                user32.SetWindowLongPtrW(self.hwnd, GWLP_WNDPROC, self._old_wnd_proc)
            except Exception:
                pass
            self._old_wnd_proc = 0
        for hicon in self._icons.values():
            if hicon:
                try:
                    user32.DestroyIcon(hicon)
                except Exception:
                    pass
        self._icons.clear()
        if self._taskbar_ptr.value:
            try:
                vtable = ctypes.cast(self._taskbar_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
                release(self._taskbar_ptr)
            except Exception:
                pass
            self._taskbar_ptr = ctypes.c_void_p()
