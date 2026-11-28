"""The notification-area (system tray) icon shown while RocketCopy copies.

While a copy runs, the icon's tooltip shows its progress
("Copying 2.1 GB of 4.6 GB (120 MB/s), 45%"). When it ends, a notification
says how it went; Windows 10 and 11 show it as a toast with RocketCopy's
icon, and keep it in the notification centre. The icon goes away a little
later, or when the app closes.

Plain Shell_NotifyIcon through ctypes, so no extra packages are needed.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Optional

from . import APP_NAME, winutil

NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION = 0, 1, 2, 4
NIF_ICON, NIF_TIP, NIF_INFO, NIF_SHOWTIP = 0x02, 0x04, 0x10, 0x80
NIIF_INFO, NIIF_WARNING, NIIF_USER, NIIF_NOSOUND, NIIF_LARGE_ICON = 0x1, 0x2, 0x4, 0x10, 0x20
NOTIFYICON_VERSION_4 = 4
SM_CXICON, SM_CXSMICON, IMAGE_ICON, LR_LOADFROMFILE = 11, 49, 1, 0x10
_next_id = 1


class GUID(ctypes.Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD),
                ("d", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),          # union with uTimeout
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


def _load_icon(size: int) -> Optional[int]:
    user32 = ctypes.windll.user32
    user32.LoadImageW.restype = ctypes.c_void_p
    user32.LoadImageW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int,
                                  ctypes.c_int, wintypes.UINT]
    return user32.LoadImageW(None, winutil.icon_path(), IMAGE_ICON, size, size, LR_LOADFROMFILE) or None


def _clip(text: str, n: int) -> str:
    return text if len(text) < n else text[: n - 2] + "…"


class TrayIcon:
    """One icon in the notification area, owned by a Tk window."""

    def __init__(self, widget):
        global _next_id
        self.hwnd = winutil._toplevel_hwnd(widget)
        self.uid = _next_id
        _next_id += 1
        self.visible = False
        self._small: Optional[int] = None
        self._large: Optional[int] = None
        self._shell = None
        try:
            shell = ctypes.windll.shell32
            shell.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
            shell.Shell_NotifyIconW.restype = wintypes.BOOL
            self._shell = shell
            user32 = ctypes.windll.user32
            self._small = _load_icon(user32.GetSystemMetrics(SM_CXSMICON))
            self._large = _load_icon(user32.GetSystemMetrics(SM_CXICON))
        except (AttributeError, OSError):
            self._shell = None

    def _data(self, flags: int) -> NOTIFYICONDATAW:
        d = NOTIFYICONDATAW()
        d.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        d.hWnd = self.hwnd
        d.uID = self.uid
        d.uFlags = flags
        d.hIcon = self._small
        return d

    def _call(self, message: int, data: NOTIFYICONDATAW) -> bool:
        if not self._shell or not self.hwnd:
            return False
        try:
            return bool(self._shell.Shell_NotifyIconW(message, ctypes.byref(data)))
        except OSError:
            return False

    def show(self, tip: str) -> bool:
        """Show the icon (or update its tooltip if it is already shown)."""
        if self.visible:
            return self.set_tip(tip)
        d = self._data(NIF_ICON | NIF_TIP | NIF_SHOWTIP)
        d.szTip = _clip(f"{APP_NAME}\n{tip}", 128)
        self.visible = self._call(NIM_ADD, d)
        if self.visible:
            v = self._data(0)
            v.uVersion = NOTIFYICON_VERSION_4
            self._call(NIM_SETVERSION, v)
        return self.visible

    def set_tip(self, tip: str) -> bool:
        if not self.visible:
            return False
        d = self._data(NIF_TIP | NIF_SHOWTIP)
        d.szTip = _clip(f"{APP_NAME}\n{tip}", 128)
        return self._call(NIM_MODIFY, d)

    def notify(self, title: str, text: str, warning: bool = False) -> bool:
        """Show a notification from the icon (adding the icon if needed).
        Silent: the app plays its own sound."""
        if not self.visible and not self.show(title):
            return False
        d = self._data(NIF_INFO | NIF_TIP | NIF_SHOWTIP)
        d.szTip = _clip(f"{APP_NAME}\n{title}", 128)
        d.szInfoTitle = _clip(title, 64)
        d.szInfo = _clip(text, 256)
        if warning or not self._large:
            d.dwInfoFlags = (NIIF_WARNING if warning else NIIF_INFO) | NIIF_NOSOUND
        else:
            d.dwInfoFlags = NIIF_USER | NIIF_LARGE_ICON | NIIF_NOSOUND
            d.hBalloonIcon = self._large
        return self._call(NIM_MODIFY, d)

    def remove(self) -> None:
        if self.visible:
            self._call(NIM_DELETE, self._data(0))
            self.visible = False
