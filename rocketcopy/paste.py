"""Paste with RocketCopy: take the files and folders that were copied (Ctrl+C)
or cut (Ctrl+X) in Explorer, and copy or move them into a folder with robocopy.

Explorer puts copied files on the clipboard as a list of paths (the CF_HDROP
format) plus a "Preferred DropEffect" saying whether it was Copy or Cut. We
read that same list, so a normal Ctrl+V keeps working as before, and files
copied anywhere in Explorer can be pasted with RocketCopy.
"""
from __future__ import annotations

import collections
import ctypes
import os
import time
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Optional

from .engine import CopyOptions

CF_HDROP = 15
DROPEFFECT_MOVE = 2
FILE_CHUNK = 50  # file names per robocopy call (keeps the command line short)


# -------------------------------------------------------------- clipboard ---

def _api():
    k32, u32, sh = ctypes.windll.kernel32, ctypes.windll.user32, ctypes.windll.shell32
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.GetClipboardData.restype = ctypes.c_void_p
    u32.GetClipboardData.argtypes = [wintypes.UINT]
    u32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    u32.RegisterClipboardFormatW.restype = wintypes.UINT
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    sh.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    sh.DragQueryFileW.restype = wintypes.UINT
    return k32, u32, sh


def files_from_hdrop(handle) -> list[str]:
    """The paths in an HDROP (the clipboard's file-list format)."""
    _k32, _u32, sh = _api()
    count = sh.DragQueryFileW(handle, 0xFFFFFFFF, None, 0)
    paths = []
    for i in range(count):
        n = sh.DragQueryFileW(handle, i, None, 0)
        buf = ctypes.create_unicode_buffer(n + 1)
        sh.DragQueryFileW(handle, i, buf, n + 1)
        paths.append(buf.value)
    return paths


def read_clipboard() -> tuple[list[str], bool]:
    """(paths, is_cut) for files copied or cut in Explorer; ([], False) if the
    clipboard holds no files."""
    k32, u32, _sh = _api()
    for _attempt in range(10):  # another program may have it open briefly
        if u32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise OSError("The clipboard is in use by another program; try again.")
    try:
        handle = u32.GetClipboardData(CF_HDROP)
        if not handle:
            return [], False
        paths = files_from_hdrop(handle)
        is_cut = False
        effect = u32.GetClipboardData(u32.RegisterClipboardFormatW("Preferred DropEffect"))
        if effect:
            p = k32.GlobalLock(effect)
            if p:
                is_cut = bool(ctypes.c_uint32.from_address(p).value & DROPEFFECT_MOVE)
                k32.GlobalUnlock(effect)
        return paths, is_cut
    finally:
        u32.CloseClipboard()


# --------------------------------------------------------------- planning ---

@dataclass
class PastePlan:
    dest: str
    move: bool
    jobs: list[CopyOptions] = field(default_factory=list)
    renames: list[tuple[str, str]] = field(default_factory=list)  # instant same-drive moves
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (path, reason)
    folders: list[str] = field(default_factory=list)              # sources, for counting
    files: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.jobs or self.renames)


def _norm(p: str) -> str:
    return os.path.normcase(os.path.abspath(p)).rstrip("\\/")


def _item_name(path: str) -> str:
    """Name for the item in the destination (a drive root D:\\ becomes "D")."""
    name = os.path.basename(path.rstrip("\\/"))
    return name or path.rstrip(":\\/").replace(":", "") or "Drive"


def _same_drive(a: str, b: str) -> bool:
    return os.path.splitdrive(_norm(a))[0] == os.path.splitdrive(_norm(b))[0]


def plan_paste(paths: list[str], dest: str, move: bool, **options) -> PastePlan:
    """Turn the copied items into robocopy jobs that put each item inside dest.

    - A folder goes to dest\\<folder name> with everything in it.
    - Files are grouped by the folder they are in, one robocopy call per
      group (robocopy takes file names after the two folders).
    - A cut item on the same drive whose name is free in dest is simply
      renamed, which is instant, as Explorer does.
    Existing files in dest are replaced only if they differ (robocopy's rule);
    identical ones are left alone.
    """
    plan = PastePlan(dest=dest, move=move)
    d = _norm(dest)
    files_by_parent: dict[str, list[str]] = collections.OrderedDict()
    for p in paths:
        src = _norm(p)
        if not os.path.exists(p):
            plan.skipped.append((p, "no longer exists"))
            continue
        parent = os.path.dirname(src)
        if parent == d and os.path.basename(src):
            plan.skipped.append((p, "is already in this folder"))
            continue
        if os.path.isdir(p):
            if d == src or d.startswith(src + os.sep):
                plan.skipped.append((p, "is the destination folder or contains it"))
                continue
            target = os.path.join(dest, _item_name(p))
            if move and _same_drive(p, dest) and not os.path.exists(target) and os.path.basename(src):
                plan.renames.append((p, target))
                continue
            plan.folders.append(p)
            plan.jobs.append(CopyOptions(p, target, move=move, **options))
        else:
            target = os.path.join(dest, os.path.basename(p))
            if move and _same_drive(p, dest) and not os.path.exists(target):
                plan.renames.append((p, target))
                continue
            plan.files.append(p)
            files_by_parent.setdefault(os.path.dirname(p), []).append(os.path.basename(p))
    for parent, names in files_by_parent.items():
        for i in range(0, len(names), FILE_CHUNK):
            plan.jobs.append(CopyOptions(parent, dest, files=names[i:i + FILE_CHUNK],
                                         recurse=False, move=move, **options))
    return plan


def do_renames(plan: PastePlan) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Carry out the instant moves. Any that fail (a file in use, say) are
    turned into ordinary robocopy move jobs instead. Returns (done, failed)."""
    done, failed = [], []
    common = {}
    if plan.jobs:
        o = plan.jobs[0]
        common = dict(threads=o.threads, retries=o.retries, wait=o.wait)
    for src, target in plan.renames:
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.rename(src, target)
            done.append((src, target))
        except OSError as e:
            failed.append((src, str(e)))
            if os.path.isdir(src):
                plan.folders.append(src)
                plan.jobs.append(CopyOptions(src, target, move=True, **common))
            else:
                plan.files.append(src)
                plan.jobs.append(CopyOptions(os.path.dirname(src), plan.dest,
                                             files=[os.path.basename(src)], recurse=False,
                                             move=True, **common))
    plan.renames = []
    return done, failed


def describe_items(paths: list[str]) -> str:
    """'report.docx', '3 items' and so on, for titles."""
    if len(paths) == 1:
        return f"\u201c{_item_name(paths[0])}\u201d"
    return f"{len(paths):,} items"


def first_existing(paths: list[str]) -> Optional[str]:
    for p in paths:
        if os.path.exists(p):
            return p if os.path.isdir(p) else os.path.dirname(p)
    return None
