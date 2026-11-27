"""Robocopy-based copy engine: builds the command line, runs it, and parses
its output into live progress counters.

The GUI and the benchmark both go through this module, so the benchmark
measures exactly what the GUI runs (including the cost of parsing output).
"""
from __future__ import annotations

import codecs
import dataclasses
import os
import tempfile
import re
import shutil
import subprocess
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
    args = ["robocopy", _clean_path(opts.source), _clean_path(opts.dest)]
    args.append("/MIR" if opts.mode == "mirror" else "/E")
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
    # Output we parse: one line per file, full paths, exact byte sizes, and
    # skipped files too (/V) so progress reaches 100% on re-runs.
    args += ["/NP", "/NDL", "/FP", "/BYTES", "/V"]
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
_ERROR_RE = re.compile(r"ERROR (?P<code>\d+) \(0x[0-9A-Fa-f]+\) (?P<what>.*)$")
_SUMMARY_RE = re.compile(r"^\s*(?P<kind>Dirs|Files|Bytes)\s*:\s*(?P<nums>[\d\s.]+?)\s*$")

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
    errors: list[tuple[int, str, str]] = field(default_factory=list)  # (code, what, message)
    current: str = ""
    summary: dict[str, list[int]] = field(default_factory=dict)

    def snapshot(self) -> "Stats":
        s = dataclasses.replace(self)
        s.errors = list(self.errors)
        s.summary = dict(self.summary)
        return s


class RobocopyRun:
    """Runs one robocopy job in the background and keeps live Stats."""

    def __init__(self, opts: CopyOptions):
        opts.validate()
        self.opts = opts
        # The log must not exist before robocopy creates it: robocopy rewrites a
        # pre-existing file from the start, which a reader already open on it misses.
        self._temp_dir = None
        if opts.log_file is None:
            self._temp_dir = tempfile.mkdtemp(prefix="paracopy-")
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
            self._proc.terminate()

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
        if self.started_at is None:
            return 0.0
        end = self.ended_at if self.ended_at is not None else time.perf_counter()
        return end - self.started_at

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
        if self._temp_dir:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
        self.exit_code = -1 if self._cancelled else code

    def _handle_line(self, line: str) -> None:
        with self._lock:
            st = self.stats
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
                return
            if "\t" not in line and " : " not in line and (":\\" in line or line.startswith("\\\\")):
                st.current = line.strip()  # a path written on its own line
                return
            m = _ERROR_RE.search(line)
            if m:
                self._pending_error = (int(m["code"]), m["what"].strip())
                return
            m = _SUMMARY_RE.match(line)
            if m:
                nums = [int(float(n)) for n in m["nums"].split()]
                st.summary[m["kind"].lower()] = nums
