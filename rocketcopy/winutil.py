"""Small Windows integrations: keep the PC awake, flash the taskbar button,
dark title bars, and the Explorer right-click menu.

Everything here fails quietly off Windows or when an API is missing."""
from __future__ import annotations

import os
import sys
from typing import Optional

from . import APP_NAME

# ------------------------------------------------------------- keep awake ---

ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def keep_awake(on: bool) -> bool:
    """Stop Windows sleeping while a copy runs (the screen may still turn off).
    Must be called from the same thread to turn it on and off."""
    try:
        import ctypes
        flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(flags))
    except (AttributeError, OSError):
        return False


# ------------------------------------------------------------ notification ---

def _toplevel_hwnd(widget) -> Optional[int]:
    try:
        import ctypes
        return ctypes.windll.user32.GetParent(widget.winfo_id()) or widget.winfo_id()
    except (AttributeError, OSError):
        return None


def flash_taskbar(widget, times: int = 5) -> None:
    """Flash the window's taskbar button until the user switches to it."""
    hwnd = _toplevel_hwnd(widget)
    if not hwnd:
        return
    try:
        import ctypes
        from ctypes import wintypes

        class FLASHWINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                        ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]

        FLASHW_ALL, FLASHW_TIMERNOFG = 0x3, 0xC
        info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, FLASHW_ALL | FLASHW_TIMERNOFG, times, 0)
        ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
    except (AttributeError, OSError):
        pass


def play_sound(ok: bool) -> None:
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_OK if ok else winsound.MB_ICONHAND)
    except (ImportError, RuntimeError):
        pass


def window_has_focus(widget) -> bool:
    try:
        return widget.focus_displayof() is not None
    except Exception:  # tkinter raises KeyError for some popups
        return False


# ------------------------------------------------------------------ theme ---

def system_uses_dark_mode() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return False


def set_dark_title_bar(widget, dark: bool) -> None:
    hwnd = _toplevel_hwnd(widget)
    if not hwnd:
        return
    try:
        import ctypes
        value = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (newer, older builds)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), 4) == 0:
                break
        # Redraw the frame so the change shows at once.
        SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 1, 2, 4, 0x10, 0x20
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER
                                          | SWP_NOACTIVATE | SWP_FRAMECHANGED)
    except (AttributeError, OSError):
        pass


_icon_handles: dict[int, int] = {}  # size -> HICON, kept for the app's lifetime


def set_window_icon(widget) -> None:
    """Give the window sharp title-bar and taskbar icons.

    Tk's iconbitmap shrinks one large image to every size, which blurs the
    16 px title-bar icon. Here Windows loads the exact sizes it draws (at the
    current display scaling) from the hand-drawn entries in app.ico.
    """
    hwnd = _toplevel_hwnd(widget)
    if not hwnd:
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p]
        SM_CXICON, SM_CXSMICON, IMAGE_ICON, LR_LOADFROMFILE, WM_SETICON = 11, 49, 1, 0x10, 0x80
        path = icon_path()
        for which, metric in ((0, SM_CXSMICON), (1, SM_CXICON)):  # ICON_SMALL, ICON_BIG
            size = user32.GetSystemMetrics(metric)
            if size not in _icon_handles:
                handle = user32.LoadImageW(None, path, IMAGE_ICON, size, size, LR_LOADFROMFILE)
                if not handle:
                    return
                _icon_handles[size] = handle
            user32.SendMessageW(hwnd, WM_SETICON, which, _icon_handles[size])
    except (AttributeError, OSError):
        pass


# ------------------------------------------------- Explorer right-click menu ---

# All entries live under the current user's own classes (no administrator
# rights needed). Tests point this somewhere harmless.
_CLASSES = r"Software\Classes"


def launch_command() -> list[str]:
    """How Explorer should start this app: the .exe when frozen, otherwise
    pythonw.exe with the launcher script."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pyw):
        exe = pyw
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "RocketCopy.pyw")
    return [exe, script]


def icon_path() -> str:
    """The app icon, also inside a single-file .exe (unpacked to sys._MEIPASS)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    sub = os.path.join("rocketcopy", "assets") if hasattr(sys, "_MEIPASS") else "assets"
    return os.path.join(base, sub, "app.ico")


def _quote(parts: list[str]) -> str:
    return " ".join(f'"{p}"' for p in parts)


def context_menu_entries(exe: Optional[str] = None) -> list[tuple[str, str, str]]:
    """(registry key, menu text, command) for each Explorer menu entry.

    Folder:              Copy with RocketCopy…  /  Paste into this folder with RocketCopy
    Inside a folder:     Copy a folder here with RocketCopy…  /  Paste with RocketCopy
    Drive (This PC):     Paste into this drive with RocketCopy
    """
    base = _quote([exe]) if exe else _quote(launch_command())
    c = _CLASSES
    return [
        (rf"{c}\Directory\shell\{APP_NAME}", f"Copy with {APP_NAME}…", f'{base} --source "%1"'),
        (rf"{c}\Directory\shell\{APP_NAME}Paste", f"Paste into this folder with {APP_NAME}",
         f'{base} --paste "%1"'),
        (rf"{c}\Directory\Background\shell\{APP_NAME}", f"Copy a folder here with {APP_NAME}…",
         f'{base} --dest "%V"'),
        (rf"{c}\Directory\Background\shell\{APP_NAME}Paste", f"Paste with {APP_NAME}",
         f'{base} --paste "%V"'),
        (rf"{c}\Drive\shell\{APP_NAME}Paste", f"Paste into this drive with {APP_NAME}",
         f'{base} --paste "%1"'),
    ]


def context_menu_installed() -> bool:
    try:
        import winreg
        key = context_menu_entries()[0][0]
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key + r"\command"):
            return True
    except (ImportError, OSError):
        return False


def install_context_menu(exe: Optional[str] = None) -> None:
    """Add the entries for the current user. exe: the program they start
    (default: this one)."""
    import winreg
    # A .exe carries its own icon; otherwise point at the .ico file.
    icon = exe or (launch_command()[0] if getattr(sys, "frozen", False) else icon_path())
    for key, text, command in context_menu_entries(exe):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, text)
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, icon)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + r"\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, command)


def _delete_keys(keys) -> None:
    import winreg
    for key in keys:
        for sub in (key + r"\command", key):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except OSError:
                pass


def uninstall_context_menu() -> None:
    _delete_keys(key for key, _text, _command in context_menu_entries())


# ------------------------------------------- moving over from the old name ---

OLD_NAME = "ParaCopy"  # what the app was called before 0.3.0
_OLD_KEYS = [rf"Software\Classes\Directory\shell\{OLD_NAME}",
             rf"Software\Classes\Directory\Background\shell\{OLD_NAME}"]


def migrate_from_old_name(settings_path: str) -> None:
    """Carry over what the app had under its old name, once:
    - copy the old settings file if there is no new one yet;
    - replace old Explorer menu entries with new ones, so Explorer does not
      show both (the old ones point at the old program)."""
    old_settings = os.path.join(os.path.dirname(os.path.dirname(settings_path)), OLD_NAME,
                                os.path.basename(settings_path))
    if not os.path.exists(settings_path) and os.path.exists(old_settings):
        try:
            import shutil
            os.makedirs(os.path.dirname(settings_path), exist_ok=True)
            shutil.copy2(old_settings, settings_path)
        except OSError:
            pass
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _OLD_KEYS[0]):
            had_old_menu = True
    except (ImportError, OSError):
        had_old_menu = False
    if had_old_menu:
        try:
            _delete_keys(_OLD_KEYS)
            install_context_menu()
        except OSError:
            pass
