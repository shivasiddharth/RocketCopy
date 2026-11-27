"""Windows Shell copy (the engine behind Explorer's copy dialog) via SHFileOperationW."""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

FO_COPY = 0x0002
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_NOCONFIRMMKDIR = 0x0200
FOF_NOERRORUI = 0x0400


class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", ctypes.c_void_p),
        ("pTo", ctypes.c_void_p),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


_shell32 = ctypes.windll.shell32
_shell32.SHFileOperationW.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
_shell32.SHFileOperationW.restype = ctypes.c_int
_com_ready = False


def _double_null(s: str):
    # SHFileOperation takes double-NUL-terminated path lists.
    return (ctypes.c_wchar * (len(s) + 2))(*s)


def shell_copy_contents(src: str, dst: str, show_ui: bool = False) -> None:
    """Copy everything inside src into dst (created if missing), the way
    Explorer does when you select all and paste. Overwrites without asking."""
    global _com_ready
    if not _com_ready:
        ctypes.windll.ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED
        _com_ready = True
    os.makedirs(dst, exist_ok=True)
    p_from = _double_null(os.path.join(os.path.abspath(src), "*"))
    p_to = _double_null(os.path.abspath(dst))
    flags = FOF_NOCONFIRMATION | FOF_NOCONFIRMMKDIR | FOF_NOERRORUI
    if not show_ui:
        flags |= FOF_SILENT
    op = SHFILEOPSTRUCTW(
        hwnd=None, wFunc=FO_COPY,
        pFrom=ctypes.cast(p_from, ctypes.c_void_p).value,
        pTo=ctypes.cast(p_to, ctypes.c_void_p).value,
        fFlags=flags,
    )
    rc = _shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted:
        raise OSError(f"SHFileOperationW failed with code 0x{rc:x}")
