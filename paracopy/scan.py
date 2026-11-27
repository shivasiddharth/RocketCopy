"""Fast folder scan (file count and total bytes), used to show % progress."""
from __future__ import annotations

import fnmatch
import os
import threading
from dataclasses import dataclass
from typing import Callable, Iterable, Optional


@dataclass
class ScanResult:
    files: int = 0
    bytes: int = 0
    dirs: int = 0
    done: bool = False
    cancelled: bool = False


def _matches(name: str, patterns: Iterable[str]) -> bool:
    lname = name.lower()
    return any(fnmatch.fnmatchcase(lname, p.lower()) for p in patterns)


def scan_tree(
    root: str,
    exclude_dirs: Iterable[str] = (),
    exclude_files: Iterable[str] = (),
    result: Optional[ScanResult] = None,
    cancel: Optional[threading.Event] = None,
    on_progress: Optional[Callable[[ScanResult], None]] = None,
) -> ScanResult:
    """Count files and bytes under root, skipping excluded names the way
    robocopy /XD and /XF do (by name, wildcards allowed)."""
    exclude_dirs = [p for p in exclude_dirs if p]
    exclude_files = [p for p in exclude_files if p]
    res = result if result is not None else ScanResult()
    stack = [root]
    since_report = 0
    while stack:
        if cancel is not None and cancel.is_set():
            res.cancelled = True
            return res
        path = stack.pop()
        try:
            with os.scandir(path) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if exclude_dirs and _matches(entry.name, exclude_dirs):
                                continue
                            res.dirs += 1
                            stack.append(entry.path)
                        else:
                            if exclude_files and _matches(entry.name, exclude_files):
                                continue
                            res.files += 1
                            res.bytes += entry.stat(follow_symlinks=False).st_size
                            since_report += 1
                    except OSError:
                        continue
        except OSError:
            continue
        if on_progress and since_report >= 5000:
            since_report = 0
            on_progress(res)
    res.done = True
    if on_progress:
        on_progress(res)
    return res
