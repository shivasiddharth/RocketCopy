"""Check a finished copy: every source file is in the destination with the
same size, and optionally the same contents (compared by hash)."""
from __future__ import annotations

import concurrent.futures
import hashlib
import os
import threading
from dataclasses import dataclass, field
from typing import Iterator, Optional

from .scan import _matches

LIST_CAP = 10_000  # problems kept for display; counts are always exact


@dataclass
class VerifyResult:
    checked_files: int = 0
    checked_bytes: int = 0
    hashed_bytes: int = 0
    missing: list[str] = field(default_factory=list)        # relative paths
    size_differs: list[str] = field(default_factory=list)
    content_differs: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)          # only checked after a mirror
    unreadable: list[str] = field(default_factory=list)
    newer_in_dest: int = 0       # update mode: kept on purpose, not a problem
    problem_count: int = 0
    done: bool = False
    cancelled: bool = False

    @property
    def ok(self) -> bool:
        return self.done and not self.cancelled and self.problem_count == 0

    def problems(self) -> Iterator[tuple[str, str]]:
        for kind, items in (("Missing", self.missing), ("Different size", self.size_differs),
                            ("Different contents", self.content_differs),
                            ("Extra in destination", self.extra), ("Could not read", self.unreadable)):
            for rel in items:
                yield kind, rel

    def _add(self, items: list[str], rel: str) -> None:
        self.problem_count += 1
        if len(items) < LIST_CAP:
            items.append(rel)


def iter_files(root: str, exclude_dirs=(), exclude_files=()) -> Iterator[tuple[str, os.stat_result]]:
    """(relative path, stat) for every file under root, applying the same
    name exclusions as robocopy /XD and /XF."""
    root = os.path.abspath(root)
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        try:
            with os.scandir(os.path.join(root, rel_dir)) as it:
                for e in it:
                    rel = os.path.join(rel_dir, e.name) if rel_dir else e.name
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if not (exclude_dirs and _matches(e.name, exclude_dirs)):
                                stack.append(rel)
                        elif not (exclude_files and _matches(e.name, exclude_files)):
                            yield rel, e.stat(follow_symlinks=False)
                    except OSError:
                        continue
        except OSError:
            continue


def file_hash(path: str, cancel: Optional[threading.Event] = None) -> Optional[bytes]:
    h = hashlib.blake2b(digest_size=32)
    with open(path, "rb", buffering=0) as f:
        while chunk := f.read(1 << 20):
            if cancel is not None and cancel.is_set():
                return None
            h.update(chunk)
    return h.digest()


def verify_trees(source: str, dest: str, *, mode: str = "copy", exclude_dirs=(), exclude_files=(),
                 compare_contents: bool = False, result: Optional[VerifyResult] = None,
                 cancel: Optional[threading.Event] = None, workers: int = 8) -> VerifyResult:
    res = result if result is not None else VerifyResult()
    cancel = cancel or threading.Event()
    exclude_dirs = [p for p in exclude_dirs if p]
    exclude_files = [p for p in exclude_files if p]
    lock = threading.Lock()

    def compare(rel: str) -> None:
        try:
            a = file_hash(os.path.join(source, rel), cancel)
            b = file_hash(os.path.join(dest, rel), cancel)
        except OSError:
            with lock:
                res._add(res.unreadable, rel)
            return
        with lock:
            if a is not None and b is not None:
                res.hashed_bytes += os.path.getsize(os.path.join(source, rel))
                if a != b:
                    res._add(res.content_differs, rel)

    pool = concurrent.futures.ThreadPoolExecutor(workers) if compare_contents else None
    pending: set = set()
    try:
        for rel, st in iter_files(source, exclude_dirs, exclude_files):
            if cancel.is_set():
                res.cancelled = True
                break
            try:
                dst_st = os.stat(os.path.join(dest, rel))
            except FileNotFoundError:
                with lock:
                    res._add(res.missing, rel)
                continue
            except OSError:
                with lock:
                    res._add(res.unreadable, rel)
                continue
            with lock:
                res.checked_files += 1
                res.checked_bytes += st.st_size
                if dst_st.st_size != st.st_size:
                    if mode == "update" and dst_st.st_mtime > st.st_mtime + 2:
                        res.newer_in_dest += 1  # update mode keeps newer destination files
                    else:
                        res._add(res.size_differs, rel)
                    continue
            if pool is not None:
                pending.add(pool.submit(compare, rel))
                if len(pending) >= workers * 4:  # keep memory bounded on huge trees
                    _, pending = concurrent.futures.wait(
                        pending, return_when=concurrent.futures.FIRST_COMPLETED)
        if pending:
            concurrent.futures.wait(pending)
        if mode == "mirror" and not res.cancelled:
            for rel, _st in iter_files(dest, exclude_dirs, exclude_files):
                if cancel.is_set():
                    res.cancelled = True
                    break
                if not os.path.lexists(os.path.join(source, rel)):
                    with lock:
                        res._add(res.extra, rel)
    finally:
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
    res.cancelled = res.cancelled or cancel.is_set()
    res.done = True
    return res
