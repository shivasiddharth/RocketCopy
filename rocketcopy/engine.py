"""Robocopy-based copy engine: builds the command line, runs it, and parses
its output into live progress counters.

The GUI and the benchmark both go through this module, so the benchmark
measures exactly what the GUI runs (including the cost of parsing output).
"""
from __future__ import annotations

import codecs
import collections
import dataclasses
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

MODES = ("copy", "update", "mirror")

# Robocopy exit codes are a bit field; anything >= 8 means at least one failure.
EXIT_MEANINGS = {
    0: "No files needed copying.",
    1: "Files were copied successfully.",
    2: "Extra files or folders exist in the destination.",
    4: "Some mismatched files or folders were detected.",
    8: "Some files or folders could not be copied.",
    16: "Fatal error: robocopy did not copy any files.",
}

# Dry runs keep the lists of affected files for the preview, up to this many each.
LIST_CAP = 50_000


def describe_exit_code(code: int) -> str:
    if code < 0:
        return "Cancelled."
    if code == 0:
        return EXIT_MEANINGS[0]
    parts = [text for bit, text in EXIT_MEANINGS.items() if bit and code & bit]
    return " ".join(parts) or f"Exit code {code}."


@dataclass
class CopyOptions:
    source: str
    dest: str
    threads: int = 16
    mode: str = "copy"  # copy | update | mirror
    exclude_dirs: list[str] = field(default_factory=list)
    exclude_files: list[str] = field(default_factory=list)
    retries: int = 1
    wait: int = 1
    unbuffered: bool = False
    log_file: Optional[str] = None
    dry_run: bool = False          # list what would happen (/L), change nothing
    files: list[str] = field(default_factory=list)  # copy only these names
    recurse: bool = True           # include subfolders
    move: bool = False             # delete from the source once copied

    def validate(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"Unknown mode {self.mode!r}")
        if not 1 <= self.threads <= 128:
            raise ValueError("Threads must be between 1 and 128")
        src = os.path.normcase(os.path.abspath(self.source)).rstrip("\\/")
        dst = os.path.normcase(os.path.abspath(self.dest)).rstrip("\\/")
        if not os.path.isdir(self.source):
            raise ValueError(f"Source folder does not exist: {self.source}")
        if src == dst:
            raise ValueError("Source and destination are the same folder")
        if dst.startswith(src + os.sep):
            raise ValueError("Destination is inside the source folder; the copy would never end")


def _clean_path(p: str) -> str:
    # robocopy treats a trailing backslash before the closing quote as an escape,
    # so strip it (but keep "D:\" style roots valid by turning them into "D:\.").
    p = os.path.normpath(p)
    if p.endswith("\\"):
        p += "."
    return p


def build_args(opts: CopyOptions, log_path: Optional[str] = None) -> list[str]:
    """Return the robocopy argument list for these options.

    Progress is read from a Unicode log file rather than the console: with /MT,
    robocopy's console output interleaves lines from different threads and
    drops some of them, while /UNILOG output stays intact."""
    args = ["robocopy", _clean_path(opts.source), _clean_path(opts.dest), *opts.files]
    if opts.recurse:
        args.append("/MIR" if opts.mode == "mirror" else "/E")
    if opts.move:
        # /MOVE also removes the emptied source folders (and the source folder
        # itself); /MOV moves files only, for loose files pasted from a folder.
        args.append("/MOVE" if opts.recurse else "/MOV")
    if opts.mode == "update":
        args.append("/XO")  # never replace a destination file that is newer
    if opts.threads > 1:
        args.append(f"/MT:{opts.threads}")
    args += [f"/R:{opts.retries}", f"/W:{opts.wait}"]
    if opts.unbuffered:
        args.append("/J")
    if opts.exclude_dirs:
        args += ["/XD", *opts.exclude_dirs]
    if opts.exclude_files:
        args += ["/XF", *opts.exclude_files]
    if opts.dry_run:
        args.append("/L")
    # Output we parse: one line per file, full paths, exact byte sizes, and
    # skipped files too (/V) so progress reaches 100% on re-runs. A dry run
    # also lists folders, so the preview can show folders that would be deleted.
    args += ["/NP", "/FP", "/BYTES", "/V"]
    if not opts.dry_run:
        args.append("/NDL")
    log_path = log_path or opts.log_file
    if log_path:
        args.append(f"/UNILOG:{log_path}")
    return args


def format_command(args: list[str]) -> str:
    return subprocess.list2cmdline(args)


# ---------------------------------------------------------------- parsing ---

# A file entry looks like "\t    New File  \t\t   25113\tD:\\x\\y.opus".
# With /MT, robocopy writes the "status + size" part and the path part
# separately, and parts from different threads can interleave, e.g.
#   "D:\\a.bin\t   same\t\t   101\t"   or   "\t   same\t\t   123\t"
# The status+size token always arrives intact, so we count tokens, not lines.
_TOKEN_RE = re.compile(r"(?:^|\t)\s*(?P<status>\*?[A-Za-z][A-Za-z ]*?)\s*\t+\s*(?P<size>\d+)\t(?P<path>[^\t]*)")
# Folder entries use spaces, not a tab, before the count: "\t*EXTRA Dir        -1\tD:\\x\\"
_DIR_RE = re.compile(r"^\s*(?P<status>\*EXTRA Dir|New Dir)\s+-?\d+\t(?P<path>.*)$")
_ERROR_RE = re.compile(r"ERROR (?P<code>\d+) \(0x[0-9A-Fa-f]+\) (?P<what>.*)$")
_SUMMARY_RE = re.compile(r"^\s*(?P<kind>Dirs|Files|Bytes)\s*:\s*(?P<nums>[\d\s.]+?)\s*$")
_PATH_RE = re.compile(r"([A-Za-z]:\\.*|\\\\.*)$")

COPY_STATUSES = {"new file", "newer", "older", "changed", "modified", "tweaked"}
SKIP_STATUSES = {"same", "lonely", "attrib"}


def parse_file_tokens(line: str) -> list[tuple[str, int, str]]:
    """Return every (status, size, path) file entry in a log line.
    path may be "" when robocopy wrote it on a different line."""
    return [(m["status"].strip(), int(m["size"]), m["path"].strip())
            for m in _TOKEN_RE.finditer(line)]


@dataclass
class Stats:
    processed_files: int = 0      # source files robocopy has dealt with
    processed_bytes: int = 0
    copied_files: int = 0
    copied_bytes: int = 0
    skipped_files: int = 0
    extra_files: int = 0          # destination-only files (deleted in mirror mode)
    extra_bytes: int = 0
    extra_dirs: int = 0           # destination-only folders (dry runs only)
    errors: list[tuple[int, str, str]] = field(default_factory=list)  # (code, what, message)
    current: str = ""
    summary: dict[str, list[int]] = field(default_factory=dict)
    # Dry runs only: what would be copied and deleted.
    copy_list: list[tuple[str, int, str]] = field(default_factory=list)  # (status, size, path)
    extra_list: list[tuple[int, str]] = field(default_factory=list)      # (size, path)
    extra_dir_list: list[str] = field(default_factory=list)

    def snapshot(self) -> "Stats":
        s = dataclasses.replace(self)
        s.errors = list(self.errors)
        s.summary = dict(self.summary)
        s.copy_list = list(self.copy_list)
        s.extra_list = list(self.extra_list)
        s.extra_dir_list = list(self.extra_dir_list)
        return s

    def add(self, other: "Stats") -> None:
        """Add another run's counters to this one (used to combine retry runs)."""
        for f in ("processed_files", "processed_bytes", "copied_files", "copied_bytes",
                  "skipped_files", "extra_files", "extra_bytes", "extra_dirs"):
            setattr(self, f, getattr(self, f) + getattr(other, f))
        self.errors.extend(other.errors)
        if other.current:
            self.current = other.current


# --------------------------------------------------- process suspend/resume ---

def _suspend(proc: subprocess.Popen, resume: bool) -> bool:
    """Suspend or resume every thread of a process (what Task Manager's
    'Suspend' does). Returns False if it could not be done."""
    try:
        import ctypes
        fn = ctypes.windll.ntdll.NtResumeProcess if resume else ctypes.windll.ntdll.NtSuspendProcess
        return fn(ctypes.c_void_p(int(proc._handle))) == 0  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return False


class RobocopyRun:
    """Runs one robocopy job in the background and keeps live Stats."""

    def __init__(self, opts: CopyOptions):
        opts.validate()
        self.opts = opts
        # The log must not exist before robocopy creates it: robocopy rewrites a
        # pre-existing file from the start, which a reader already open on it misses.
        self._temp_dir = None
        if opts.log_file is None:
            self._temp_dir = tempfile.mkdtemp(prefix="rocketcopy-")
            self.log_path = os.path.join(self._temp_dir, "robocopy.log")
        else:
            self.log_path = opts.log_file
            if os.path.exists(self.log_path):
                os.remove(self.log_path)
        self.args = build_args(opts, self.log_path)
        self.stats = Stats()
        self.exit_code: Optional[int] = None
        self.started_at: Optional[float] = None
        self.ended_at: Optional[float] = None
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._reader: Optional[threading.Thread] = None
        self._cancelled = False
        self._pending_error: Optional[tuple[int, str]] = None
        self._paused_at: Optional[float] = None
        self._paused_total = 0.0

    # -- control ---------------------------------------------------------
    def start(self) -> None:
        self.started_at = time.perf_counter()
        self._proc = subprocess.Popen(
            self.args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._reader = threading.Thread(target=self._read_output, daemon=True)
        self._reader.start()

    def cancel(self) -> None:
        self._cancelled = True
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()  # works on a suspended process too
        self._end_pause()

    def pause(self) -> bool:
        if not self.running or self._paused_at is not None:
            return False
        if _suspend(self._proc, resume=False):  # type: ignore[arg-type]
            self._paused_at = time.perf_counter()
            return True
        return False

    def resume(self) -> bool:
        if self._paused_at is None or self._proc is None:
            return False
        if self._proc.poll() is None and not _suspend(self._proc, resume=True):
            return False
        self._end_pause()
        return True

    def _end_pause(self) -> None:
        if self._paused_at is not None:
            self._paused_total += time.perf_counter() - self._paused_at
            self._paused_at = None

    @property
    def paused(self) -> bool:
        return self._paused_at is not None

    def wait(self) -> int:
        assert self._proc is not None
        self._proc.wait()
        if self._reader:
            self._reader.join()
        return self.exit_code  # type: ignore[return-value]

    @property
    def running(self) -> bool:
        return self._proc is not None and self.exit_code is None

    @property
    def elapsed(self) -> float:
        """Seconds spent copying, not counting time spent paused."""
        if self.started_at is None:
            return 0.0
        end = self.ended_at if self.ended_at is not None else time.perf_counter()
        paused = self._paused_total
        if self._paused_at is not None:
            paused += end - self._paused_at
        return max(0.0, end - self.started_at - paused)

    def snapshot(self) -> Stats:
        with self._lock:
            return self.stats.snapshot()

    # -- output parsing --------------------------------------------------
    def _read_output(self) -> None:
        """Tail robocopy's UTF-16 log file until the process exits."""
        assert self._proc
        decoder = codecs.getincrementaldecoder("utf-16")(errors="replace")
        pending = ""
        while not os.path.exists(self.log_path):
            if self._proc.poll() is not None:  # robocopy failed before creating its log
                self.ended_at = time.perf_counter()
                self.exit_code = -1 if self._cancelled else self._proc.returncode
                return
            time.sleep(0.01)
        with open(self.log_path, "rb") as f:
            while True:
                finished = self._proc.poll() is not None
                chunk = f.read(1 << 20)
                if chunk:
                    pending += decoder.decode(chunk)
                    *lines, pending = pending.split("\n")
                    for line in lines:
                        line = line.rstrip("\r")
                        if line.strip():
                            self._handle_line(line)
                elif finished:
                    break
                else:
                    time.sleep(0.05)
        if pending.strip():
            self._handle_line(pending.rstrip("\r"))
        code = self._proc.wait()
        self.ended_at = time.perf_counter()
        self._end_pause()
        if self._temp_dir:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
        self.exit_code = -1 if self._cancelled else code

    def _handle_line(self, line: str) -> None:
        with self._lock:
            st = self.stats
            dry = self.opts.dry_run
            if self._pending_error is not None:
                code, what = self._pending_error
                self._pending_error = None
                st.errors.append((code, what, line.strip()))
                return
            tokens = parse_file_tokens(line)
            if tokens:
                for status, size, path in tokens:
                    key = status.lower()
                    if key.startswith("*extra"):
                        st.extra_files += 1
                        st.extra_bytes += size
                        if dry and len(st.extra_list) < LIST_CAP:
                            st.extra_list.append((size, path))
                        continue
                    st.processed_files += 1
                    st.processed_bytes += size
                    if path:
                        st.current = path
                    if key in SKIP_STATUSES or (key == "older" and self.opts.mode == "update"):
                        st.skipped_files += 1
                    elif key in COPY_STATUSES:
                        st.copied_files += 1
                        st.copied_bytes += size
                        if dry and len(st.copy_list) < LIST_CAP:
                            st.copy_list.append((status, size, path))
                return
            m = _DIR_RE.match(line)
            if m:
                if m["status"].startswith("*EXTRA"):
                    st.extra_dirs += 1
                    if dry and len(st.extra_dir_list) < LIST_CAP:
                        st.extra_dir_list.append(m["path"].strip())
                return
            # Errors first: an error line also contains a path and no tab.
            m = _ERROR_RE.search(line)
            if m:
                self._pending_error = (int(m["code"]), m["what"].strip())
                return
            if "\t" not in line and " : " not in line and (":\\" in line or line.startswith("\\\\")):
                st.current = line.strip()  # a path written on its own line
                return
            m = _SUMMARY_RE.match(line)
            if m:
                nums = [int(float(n)) for n in m["nums"].split()]
                st.summary[m["kind"].lower()] = nums


# ---------------------------------------------------------- retry failures ---

def failed_paths(errors: list[tuple[int, str, str]]) -> list[str]:
    """The distinct file or folder paths named in robocopy error entries."""
    seen: dict[str, None] = {}
    for _code, what, _msg in errors:
        m = _PATH_RE.search(what)
        if m:
            seen.setdefault(m.group(1).strip(), None)
    return list(seen)


def retry_options(opts: CopyOptions, errors: list[tuple[int, str, str]],
                  chunk: int = 50) -> list[CopyOptions]:
    """Robocopy jobs that copy again only the files and folders that failed.

    Failed files are grouped by folder (robocopy takes file names after the
    two folders); failed folders are copied again with their contents. Retries
    never delete anything, even after a mirror."""
    src = os.path.abspath(opts.source).rstrip("\\/")
    dst = os.path.abspath(opts.dest).rstrip("\\/")
    mode = "copy" if opts.mode == "mirror" else opts.mode
    by_folder: dict[str, list[str]] = collections.OrderedDict()
    folders: list[str] = []
    for p in failed_paths(errors):
        rel = None
        for base in (src, dst):
            prefix = os.path.normcase(base) + "\\"
            if os.path.normcase(p).startswith(prefix):
                rel = p[len(prefix):]
                break
        if rel is None:
            continue
        if rel.endswith("\\") or os.path.isdir(os.path.join(src, rel)):
            if rel.rstrip("\\") not in folders:
                folders.append(rel.rstrip("\\"))
            continue
        parent, name = os.path.split(rel)
        by_folder.setdefault(parent, [])
        if name not in by_folder[parent]:
            by_folder[parent].append(name)

    common = dict(threads=opts.threads, mode=mode, exclude_dirs=opts.exclude_dirs,
                  exclude_files=opts.exclude_files, retries=opts.retries, wait=opts.wait,
                  unbuffered=opts.unbuffered)
    jobs = [CopyOptions(os.path.join(src, rel), os.path.join(dst, rel), **common)
            for rel in folders]
    for parent, names in by_folder.items():
        s, d = (os.path.join(src, parent), os.path.join(dst, parent)) if parent else (src, dst)
        for i in range(0, len(names), chunk):
            jobs.append(CopyOptions(s, d,
                                    files=names[i:i + chunk], recurse=False, **common))
    return jobs


class RetryJob:
    """Runs several robocopy jobs one after another, with the same interface
    as RobocopyRun so the GUI can show its progress the same way."""

    def __init__(self, jobs: list[CopyOptions]):
        self.jobs = jobs
        self.opts = jobs[0] if jobs else None
        self.exit_code: Optional[int] = None
        self._done = Stats()
        self._current: Optional[RobocopyRun] = None
        self._cancelled = False
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._elapsed_done = 0.0

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run_all, daemon=True)
        self._thread.start()

    def _run_all(self) -> None:
        code = 0
        for opts in self.jobs:
            if self._cancelled:
                break
            try:
                run = RobocopyRun(opts)
            except ValueError as e:  # e.g. the source folder no longer exists
                with self._lock:
                    self._done.errors.append((0, opts.source, str(e)))
                code |= 8
                continue
            with self._lock:
                self._current = run
            run.start()
            rc = run.wait()
            with self._lock:
                self._done.add(run.snapshot())
                self._elapsed_done += run.elapsed
                self._current = None
            if rc < 0:
                break
            code |= rc
        self.exit_code = -1 if self._cancelled else code

    def cancel(self) -> None:
        self._cancelled = True
        with self._lock:
            if self._current:
                self._current.cancel()

    def pause(self) -> bool:
        with self._lock:
            return bool(self._current and self._current.pause())

    def resume(self) -> bool:
        with self._lock:
            return bool(self._current and self._current.resume())

    @property
    def paused(self) -> bool:
        with self._lock:
            return bool(self._current and self._current.paused)

    def wait(self) -> int:
        if self._thread:
            self._thread.join()
        return self.exit_code  # type: ignore[return-value]

    @property
    def running(self) -> bool:
        return self._thread is not None and self.exit_code is None

    @property
    def elapsed(self) -> float:
        with self._lock:
            return self._elapsed_done + (self._current.elapsed if self._current else 0.0)

    def snapshot(self) -> Stats:
        with self._lock:
            s = self._done.snapshot()
            if self._current:
                s.add(self._current.snapshot())
            return s
