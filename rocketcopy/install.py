"""Install and uninstall RocketCopy for the current user (no administrator
rights needed), the way per-user apps such as VS Code do:

- the program goes to %LOCALAPPDATA%\\Programs\\RocketCopy\\RocketCopy.exe
- a Start menu shortcut (and optionally one on the desktop)
- the Explorer right-click entries (Paste with RocketCopy and others)
- an entry in Settings > Apps > Installed apps, whose Uninstall button runs
  "RocketCopy.exe --uninstall"

Uninstalling removes all of these. Settings in %APPDATA%\\RocketCopy are kept
unless asked otherwise.

Setting the environment variable ROCKETCOPY_TEST_ROOT to a folder sends every
file there and every registry change under HKCU\\Software\\RocketCopyTest, so
tests can install and uninstall without touching the real system.
"""
from __future__ import annotations

import datetime
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Optional

from . import APP_NAME, __version__, winutil

EXE_NAME = f"{APP_NAME}.exe"
CREATE_NO_WINDOW = 0x08000000
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


@dataclass
class Locations:
    install_dir: str
    start_menu: str      # folder holding the Start menu shortcut
    desktop: str
    uninstall_key: str   # under HKEY_CURRENT_USER
    classes: str         # under HKEY_CURRENT_USER, for the Explorer menu

    @property
    def exe(self) -> str:
        return os.path.join(self.install_dir, EXE_NAME)

    @property
    def shortcuts(self) -> list[str]:
        return [os.path.join(self.start_menu, f"{APP_NAME}.lnk"),
                os.path.join(self.desktop, f"{APP_NAME}.lnk")]


def _known_folder(name: str) -> str:
    """Desktop and similar folders, even when moved (to OneDrive, say)."""
    try:
        import ctypes
        from ctypes import wintypes
        ids = {"desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
               "programs": "{A77F5D77-2E2B-44C3-A6A2-ABA601054A51}"}

        class GUID(ctypes.Structure):
            _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD),
                        ("d", ctypes.c_ubyte * 8)]
        guid = GUID()
        ctypes.windll.ole32.CLSIDFromString(ids[name], ctypes.byref(guid))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None,
                                                      ctypes.byref(out)) == 0:
            path = out.value
            ctypes.windll.ole32.CoTaskMemFree(out)
            if path:
                return path
    except (OSError, AttributeError, KeyError):
        pass
    home = os.path.expanduser("~")
    return (os.path.join(home, "Desktop") if name == "desktop" else
            os.path.join(os.environ.get("APPDATA", home), r"Microsoft\Windows\Start Menu\Programs"))


def default_locations(install_dir: Optional[str] = None) -> Locations:
    test_root = os.environ.get("ROCKETCOPY_TEST_ROOT")
    if test_root:
        return Locations(
            install_dir=install_dir or os.path.join(test_root, "Programs", APP_NAME),
            start_menu=os.path.join(test_root, "StartMenu"),
            desktop=os.path.join(test_root, "Desktop"),
            uninstall_key=rf"Software\RocketCopyTest\Uninstall\{APP_NAME}",
            classes=r"Software\RocketCopyTest\Classes")
    local = os.environ.get("LOCALAPPDATA", os.path.expanduser(r"~\AppData\Local"))
    return Locations(
        install_dir=install_dir or os.path.join(local, "Programs", APP_NAME),
        start_menu=_known_folder("programs"),
        desktop=_known_folder("desktop"),
        uninstall_key=rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_NAME}",
        classes=r"Software\Classes")


def normalize_install_dir(path: str) -> str:
    """Always install into a folder of our own, so uninstalling can remove it
    without touching anything else: D:\\Tools becomes D:\\Tools\\RocketCopy."""
    path = os.path.abspath(path.strip().strip('"'))
    if os.path.basename(path.rstrip("\\/")).lower() != APP_NAME.lower():
        path = os.path.join(path, APP_NAME)
    return path


# ------------------------------------------------------------- shortcuts ---

def make_shortcut(link: str, target: str, description: str) -> None:
    """Create a .lnk file. Windows only offers this through COM, which
    PowerShell reaches in one line; paths go in through environment variables
    so no quoting can go wrong."""
    os.makedirs(os.path.dirname(link), exist_ok=True)
    env = dict(os.environ, RC_LINK=link, RC_TARGET=target, RC_DIR=os.path.dirname(target),
               RC_DESC=description)
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:RC_LINK); "
              "$s.TargetPath = $env:RC_TARGET; $s.WorkingDirectory = $env:RC_DIR; "
              "$s.IconLocation = $env:RC_TARGET + ',0'; $s.Description = $env:RC_DESC; $s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                    "-Command", script], env=env, check=True, capture_output=True,
                   creationflags=CREATE_NO_WINDOW, timeout=60)
    if not os.path.exists(link):
        raise OSError(f"Could not create the shortcut {link}")


# ------------------------------------------------------------- registry ---

def installed_info(loc: Optional[Locations] = None) -> Optional[dict]:
    """What the Apps list knows about an existing installation, or None."""
    import winreg
    loc = loc or default_locations()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, loc.uninstall_key) as k:
            info = {}
            for name in ("DisplayVersion", "InstallLocation", "DesktopShortcut"):
                try:
                    info[name] = winreg.QueryValueEx(k, name)[0]
                except OSError:
                    pass
            return info
    except OSError:
        return None


def _register_app(loc: Locations, desktop: bool) -> None:
    import winreg
    size_kb = os.path.getsize(loc.exe) // 1024
    values = {
        "DisplayName": APP_NAME,
        "DisplayVersion": __version__,
        "Publisher": APP_NAME,
        "DisplayIcon": loc.exe,
        "InstallLocation": loc.install_dir,
        "UninstallString": f'"{loc.exe}" --uninstall',
        "QuietUninstallString": f'"{loc.exe}" --uninstall --quiet',
        "InstallDate": datetime.date.today().strftime("%Y%m%d"),
        "Comments": "Fast multithreaded file and folder copies, using robocopy.",
    }
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, loc.uninstall_key) as k:
        for name, value in values.items():
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
        for name, value in (("NoModify", 1), ("NoRepair", 1), ("EstimatedSize", size_kb),
                            ("DesktopShortcut", int(desktop))):
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, value)


def _with_classes(loc: Locations, fn, *args):
    saved = winutil._CLASSES
    winutil._CLASSES = loc.classes
    try:
        return fn(*args)
    finally:
        winutil._CLASSES = saved


# -------------------------------------------------------------- install ---

def install(source_exe: str, loc: Locations, *, desktop: bool = False,
            context_menu: bool = True) -> str:
    """Install (or upgrade) and return the installed program's path."""
    os.makedirs(loc.install_dir, exist_ok=True)
    for attempt in range(20):
        try:
            shutil.copy2(source_exe, loc.exe)
            break
        except PermissionError:
            if attempt == 19:
                raise OSError(f"{APP_NAME} is running. Close it and try again.") from None
            time.sleep(0.25)
    make_shortcut(loc.shortcuts[0], loc.exe, "Fast file and folder copies")
    if desktop:
        make_shortcut(loc.shortcuts[1], loc.exe, "Fast file and folder copies")
    elif os.path.exists(loc.shortcuts[1]):
        os.remove(loc.shortcuts[1])  # upgrading with the box now unticked
    if context_menu:
        _with_classes(loc, winutil.install_context_menu, loc.exe)
    else:
        _with_classes(loc, winutil.uninstall_context_menu)
    _register_app(loc, desktop)
    return loc.exe


# ------------------------------------------------------------ uninstall ---

def uninstall(loc: Optional[Locations] = None, *, remove_settings: bool = False,
              settings_dir: Optional[str] = None) -> list[str]:
    """Remove everything install() added. Returns what was removed, for the
    final message. If this program is the installed one, it cannot delete
    itself while running, so a hidden command deletes it a moment after exit."""
    import winreg
    loc = loc or default_locations()
    info = installed_info(loc) or {}
    if info.get("InstallLocation"):
        loc.install_dir = info["InstallLocation"]
    removed = []

    _with_classes(loc, winutil.uninstall_context_menu)
    if loc.classes == r"Software\Classes":
        winutil._delete_keys(winutil._OLD_KEYS)
    removed.append("Explorer right-click entries")

    for link in loc.shortcuts:
        try:
            os.remove(link)
            removed.append(f"shortcut {link}")
        except OSError:
            pass

    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, loc.uninstall_key)
        removed.append("entry in Settings > Apps")
    except OSError:
        pass

    if remove_settings and settings_dir and os.path.isdir(settings_dir):
        shutil.rmtree(settings_dir, ignore_errors=True)
        removed.append(f"settings {settings_dir}")

    exe = loc.exe
    running_from_it = (getattr(sys, "frozen", False)
                       and os.path.normcase(os.path.abspath(sys.executable)) == os.path.normcase(exe))
    if running_from_it:
        _delete_after_exit(exe, loc.install_dir)
        removed.append(f"program {exe}")
    elif os.path.exists(exe):
        try:
            os.remove(exe)
            removed.append(f"program {exe}")
        except OSError:
            _delete_after_exit(exe, loc.install_dir)
    try:
        os.rmdir(loc.install_dir)  # only if now empty: never removes other files
    except OSError:
        pass
    return removed


def _delete_after_exit(exe: str, folder: str) -> None:
    """Delete exe (and its folder, if then empty) once this process has
    exited: a hidden cmd retries for up to about 40 seconds."""
    for p in (exe, folder):
        if '"' in p or "%" in p:
            return  # would break the command line; leave the file rather than risk it
    cmd = (f'for /l %i in (1,1,20) do (ping -n 3 127.0.0.1 >nul & del /f /q "{exe}" 2>nul & '
           f'if not exist "{exe}" (rmdir "{folder}" 2>nul & exit /b))')
    kwargs = dict(close_fds=True, cwd=os.environ.get("SystemRoot", "C:\\Windows"))
    # A hidden console (not DETACHED_PROCESS: cmd without any console fails at
    # once). If this process runs inside a Windows "job" that ends its child
    # processes when it exits, break away from it where the job allows that.
    for flags in (CREATE_NO_WINDOW | CREATE_BREAKAWAY_FROM_JOB, CREATE_NO_WINDOW):
        try:
            subprocess.Popen(f'cmd.exe /d /c "{cmd}"', creationflags=flags, **kwargs)
            return
        except OSError:
            continue
