"""ParaCopy desktop GUI (tkinter, standard library only)."""
from __future__ import annotations

import collections
import json
import os
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from .engine import CopyOptions, RobocopyRun, build_args, describe_exit_code, format_command
from .scan import ScanResult, scan_tree

APP_NAME = "ParaCopy"
SETTINGS_PATH = os.path.join(
    os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME, "settings.json"
)
POLL_MS = 200

MODE_LABELS = {
    "copy": "Copy: replace destination files that differ",
    "update": "Update: never replace a newer destination file",
    "mirror": "Mirror: make destination identical (deletes extra files!)",
}


# ------------------------------------------------------------- formatting ---

def fmt_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:,.0f} {unit}" if unit == "B" else f"{n:,.2f} {unit}"
        n /= 1024
    return f"{n:.2f} TB"


def fmt_duration(seconds: Optional[float]) -> str:
    if seconds is None or seconds != seconds or seconds == float("inf"):
        return "--:--"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def split_patterns(text: str) -> list[str]:
    return [p.strip() for p in text.replace(",", ";").split(";") if p.strip()]


class RateMeter:
    """Moving-average rates over the last few seconds."""

    def __init__(self, window: float = 5.0):
        self.window = window
        self.samples: collections.deque = collections.deque()

    def add(self, t: float, files: int, nbytes: int) -> None:
        self.samples.append((t, files, nbytes))
        while len(self.samples) > 2 and t - self.samples[0][0] > self.window:
            self.samples.popleft()

    def rates(self) -> tuple[float, float]:
        if len(self.samples) < 2:
            return 0.0, 0.0
        t0, f0, b0 = self.samples[0]
        t1, f1, b1 = self.samples[-1]
        dt = t1 - t0
        if dt <= 0:
            return 0.0, 0.0
        return (f1 - f0) / dt, (b1 - b0) / dt


# -------------------------------------------------------------------- app ---

class App(ttk.Frame):
    def __init__(self, root: tk.Tk):
        super().__init__(root, padding=12)
        self.root = root
        self.run: Optional[RobocopyRun] = None
        self.scan: Optional[ScanResult] = None
        self.scan_cancel = threading.Event()
        self.meter = RateMeter()
        self.shown_errors = 0

        s = self._load_settings()
        self.v_src = tk.StringVar(value=s.get("source", ""))
        self.v_dst = tk.StringVar(value=s.get("dest", ""))
        self.v_mode = tk.StringVar(value=s.get("mode", "copy"))
        self.v_threads = tk.IntVar(value=s.get("threads", 16))
        self.v_retries = tk.IntVar(value=s.get("retries", 1))
        self.v_unbuffered = tk.BooleanVar(value=s.get("unbuffered", False))
        self.v_prescan = tk.BooleanVar(value=s.get("prescan", True))
        self.v_xd = tk.StringVar(value=s.get("exclude_dirs", ""))
        self.v_xf = tk.StringVar(value=s.get("exclude_files", ""))
        self.v_cmd = tk.StringVar()

        self._build()
        for v in (self.v_src, self.v_dst, self.v_mode, self.v_threads, self.v_retries,
                  self.v_unbuffered, self.v_xd, self.v_xf):
            v.trace_add("write", lambda *_: self._update_preview())
        self._update_preview()
        root.protocol("WM_DELETE_WINDOW", self._on_close)

    # -- layout ----------------------------------------------------------
    def _build(self) -> None:
        self.grid(sticky="nsew")
        self.columnconfigure(0, weight=1)

        paths = ttk.LabelFrame(self, text="Folders", padding=8)
        paths.grid(row=0, column=0, sticky="ew")
        paths.columnconfigure(1, weight=1)
        for row, (label, var) in enumerate((("Source", self.v_src), ("Destination", self.v_dst))):
            ttk.Label(paths, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=2)
            ttk.Entry(paths, textvariable=var).grid(row=row, column=1, sticky="ew", pady=2)
            ttk.Button(paths, text="Browse…", command=lambda v=var: self._browse(v)).grid(
                row=row, column=2, padx=(8, 0), pady=2)
        ttk.Label(paths, text="The contents of Source are copied into Destination.",
                  foreground="gray").grid(row=2, column=1, sticky="w")

        opts = ttk.LabelFrame(self, text="Options", padding=8)
        opts.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        opts.columnconfigure(1, weight=1)
        for i, mode in enumerate(("copy", "update", "mirror")):
            ttk.Radiobutton(opts, text=MODE_LABELS[mode], value=mode, variable=self.v_mode).grid(
                row=i, column=0, columnspan=4, sticky="w")

        row = 3
        ttk.Label(opts, text="Threads").grid(row=row, column=0, sticky="w", pady=(8, 2))
        tf = ttk.Frame(opts)
        tf.grid(row=row, column=1, columnspan=3, sticky="w", pady=(8, 2))
        ttk.Spinbox(tf, from_=1, to=128, width=5, textvariable=self.v_threads).pack(side="left")
        ttk.Label(tf, text="  8 for hard drives / USB sticks, 16–64 for SSDs",
                  foreground="gray").pack(side="left")
        ttk.Label(tf, text="     Retries").pack(side="left")
        ttk.Spinbox(tf, from_=0, to=10, width=4, textvariable=self.v_retries).pack(side="left", padx=4)

        row += 1
        ttk.Label(opts, text="Exclude folders").grid(row=row, column=0, sticky="w", pady=2)
        ttk.Entry(opts, textvariable=self.v_xd).grid(row=row, column=1, columnspan=3, sticky="ew", pady=2)
        row += 1
        ttk.Label(opts, text="Exclude files").grid(row=row, column=0, sticky="w", pady=2)
        ttk.Entry(opts, textvariable=self.v_xf).grid(row=row, column=1, columnspan=3, sticky="ew", pady=2)
        row += 1
        ttk.Label(opts, text="Separate with ;   e.g.  node_modules; .venv; *.tmp",
                  foreground="gray").grid(row=row, column=1, sticky="w")
        row += 1
        cf = ttk.Frame(opts)
        cf.grid(row=row, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ttk.Checkbutton(cf, text="Unbuffered I/O (faster for very large files)",
                        variable=self.v_unbuffered).pack(side="left")
        ttk.Checkbutton(cf, text="Count files first to show % and time left",
                        variable=self.v_prescan).pack(side="left", padx=(16, 0))

        row += 1
        ttk.Label(opts, text="Command").grid(row=row, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(opts, textvariable=self.v_cmd, state="readonly").grid(
            row=row, column=1, columnspan=3, sticky="ew", pady=(8, 0))

        btns = ttk.Frame(self)
        btns.grid(row=2, column=0, sticky="ew", pady=10)
        self.b_start = ttk.Button(btns, text="Start copy", command=self.start)
        self.b_start.pack(side="left")
        self.b_cancel = ttk.Button(btns, text="Cancel", command=self.cancel, state="disabled")
        self.b_cancel.pack(side="left", padx=8)
        self.b_open = ttk.Button(btns, text="Open destination", command=self._open_dest)
        self.b_open.pack(side="right")

        prog = ttk.LabelFrame(self, text="Progress", padding=8)
        prog.grid(row=3, column=0, sticky="nsew")
        prog.columnconfigure(1, weight=1)
        self.rowconfigure(3, weight=1)
        self.pbar = ttk.Progressbar(prog, mode="determinate", maximum=1000)
        self.pbar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.l_pct = ttk.Label(prog, text="", width=8, anchor="e")
        self.l_pct.grid(row=0, column=2, padx=(8, 0))

        self.labels: dict[str, ttk.Label] = {}
        for i, key in enumerate(("Files", "Data", "Speed", "Time", "Errors")):
            ttk.Label(prog, text=key).grid(row=i + 1, column=0, sticky="w", padx=(0, 12))
            lab = ttk.Label(prog, text="–")
            lab.grid(row=i + 1, column=1, columnspan=2, sticky="w")
            self.labels[key] = lab
        self.l_current = ttk.Label(prog, text="", foreground="gray")
        self.l_current.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(4, 4))

        cols = ("code", "file", "message")
        self.err_tree = ttk.Treeview(prog, columns=cols, show="headings", height=5)
        for c, w in zip(cols, (60, 420, 260)):
            self.err_tree.heading(c, text=c.capitalize())
            self.err_tree.column(c, width=w, stretch=(c != "code"))
        self.err_tree.grid(row=7, column=0, columnspan=3, sticky="nsew")
        prog.rowconfigure(7, weight=1)

        self.status = ttk.Label(self, text="Ready.", anchor="w")
        self.status.grid(row=4, column=0, sticky="ew", pady=(8, 0))

    # -- helpers ---------------------------------------------------------
    def _browse(self, var: tk.StringVar) -> None:
        path = filedialog.askdirectory(initialdir=var.get() or None, mustexist=False)
        if path:
            var.set(os.path.normpath(path))

    def _copy_options(self) -> CopyOptions:
        return CopyOptions(
            source=self.v_src.get().strip().strip('"'),
            dest=self.v_dst.get().strip().strip('"'),
            threads=int(self.v_threads.get()),
            mode=self.v_mode.get(),
            exclude_dirs=split_patterns(self.v_xd.get()),
            exclude_files=split_patterns(self.v_xf.get()),
            retries=int(self.v_retries.get()),
            unbuffered=bool(self.v_unbuffered.get()),
        )

    def _update_preview(self) -> None:
        try:
            self.v_cmd.set(format_command(build_args(self._copy_options())))
        except (tk.TclError, ValueError):
            pass  # half-typed number in a spinbox

    def _set_running(self, running: bool) -> None:
        self.b_start.config(state="disabled" if running else "normal")
        self.b_cancel.config(state="normal" if running else "disabled")

    def _open_dest(self) -> None:
        d = self.v_dst.get().strip()
        if d and os.path.isdir(d):
            os.startfile(d)

    def _load_settings(self) -> dict:
        try:
            with open(SETTINGS_PATH, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save_settings(self) -> None:
        data = {
            "source": self.v_src.get(), "dest": self.v_dst.get(), "mode": self.v_mode.get(),
            "threads": self.v_threads.get(), "retries": self.v_retries.get(),
            "unbuffered": self.v_unbuffered.get(), "prescan": self.v_prescan.get(),
            "exclude_dirs": self.v_xd.get(), "exclude_files": self.v_xf.get(),
        }
        try:
            os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError:
            pass

    # -- actions ---------------------------------------------------------
    def start(self) -> None:
        try:
            opts = self._copy_options()
            opts.validate()
        except (ValueError, tk.TclError) as e:
            messagebox.showerror(APP_NAME, str(e))
            return
        if opts.mode == "mirror" and os.path.isdir(opts.dest) and any(os.scandir(opts.dest)):
            if not messagebox.askyesno(
                APP_NAME,
                f"Mirror mode will DELETE every file in\n\n{opts.dest}\n\n"
                "that is not in the source folder. Continue?",
                icon="warning", default="no"):
                return
        self._save_settings()

        for item in self.err_tree.get_children():
            self.err_tree.delete(item)
        self.shown_errors = 0
        self.meter = RateMeter()
        self.scan = None
        self.scan_cancel = threading.Event()

        try:
            self.run = RobocopyRun(opts)
            self.run.start()
        except (OSError, ValueError) as e:
            messagebox.showerror(APP_NAME, f"Could not start robocopy:\n{e}")
            return

        if self.v_prescan.get():
            self.scan = ScanResult()
            threading.Thread(
                target=scan_tree,
                args=(opts.source, opts.exclude_dirs, opts.exclude_files, self.scan, self.scan_cancel),
                daemon=True,
            ).start()
        self.pbar.config(mode="indeterminate")
        self.pbar.start(15)
        self._set_running(True)
        self.status.config(text="Copying…")
        self.after(POLL_MS, self._poll)

    def cancel(self) -> None:
        if self.run and self.run.running:
            self.status.config(text="Cancelling…")
            self.scan_cancel.set()
            self.run.cancel()

    def _poll(self) -> None:
        run = self.run
        if run is None:
            return
        st = run.snapshot()
        now = time.perf_counter()
        self.meter.add(now, st.processed_files, st.copied_bytes)
        fps, bps = self.meter.rates()
        scan = self.scan
        total_known = scan is not None and scan.done and not scan.cancelled

        if total_known and scan.files:
            if str(self.pbar.cget("mode")) != "determinate":
                self.pbar.stop()
                self.pbar.config(mode="determinate")
            frac_f = min(1.0, st.processed_files / scan.files)
            frac_b = min(1.0, st.processed_bytes / scan.bytes) if scan.bytes else frac_f
            frac = (frac_f + frac_b) / 2
            self.pbar["value"] = frac * 1000
            self.l_pct.config(text=f"{frac * 100:.1f}%")
            self.labels["Files"].config(
                text=f"{st.processed_files:,} of {scan.files:,}   "
                     f"({st.copied_files:,} copied, {st.skipped_files:,} unchanged)")
            self.labels["Data"].config(
                text=f"{fmt_bytes(st.processed_bytes)} of {fmt_bytes(scan.bytes)}   "
                     f"({fmt_bytes(st.copied_bytes)} written)")
            eta = (scan.files - st.processed_files) / fps if fps > 0 else None
            self.labels["Time"].config(
                text=f"{fmt_duration(run.elapsed)} elapsed,  about {fmt_duration(eta)} left")
        else:
            counting = f"   (counting source: {scan.files:,} files so far)" if scan and not scan.done else ""
            self.l_pct.config(text="")
            self.labels["Files"].config(
                text=f"{st.processed_files:,}   ({st.copied_files:,} copied, "
                     f"{st.skipped_files:,} unchanged){counting}")
            self.labels["Data"].config(text=f"{fmt_bytes(st.copied_bytes)} written")
            self.labels["Time"].config(text=f"{fmt_duration(run.elapsed)} elapsed")

        self.labels["Speed"].config(text=f"{fps:,.0f} files/s   {fmt_bytes(bps)}/s")
        self.labels["Errors"].config(text=f"{len(st.errors):,}")
        if st.current:
            self.l_current.config(text=st.current)
        for code, what, msg in st.errors[self.shown_errors:]:
            self.err_tree.insert("", "end", values=(code, what, msg))
        self.shown_errors = len(st.errors)

        if run.exit_code is None:
            self.after(POLL_MS, self._poll)
        else:
            self._finish(run, st)

    def _finish(self, run: RobocopyRun, st) -> None:
        self.pbar.stop()
        self.pbar.config(mode="determinate")
        self.scan_cancel.set()
        self._set_running(False)
        code = run.exit_code
        ok = code is not None and 0 <= code < 8
        if ok:
            self.pbar["value"] = 1000
            self.l_pct.config(text="100%")
        self.l_current.config(text="")
        files = st.summary.get("files")
        detail = (f"{files[1]:,} copied, {files[2]:,} unchanged, {files[4]:,} failed"
                  if files and len(files) >= 5 else
                  f"{st.copied_files:,} copied, {len(st.errors):,} errors")
        text = f"{describe_exit_code(code)}  {detail}.  Took {fmt_duration(run.elapsed)}."
        self.status.config(text=text)
        if code == -1:
            return
        (messagebox.showinfo if ok else messagebox.showwarning)(APP_NAME, text)

    def _on_close(self) -> None:
        if self.run and self.run.running:
            if not messagebox.askyesno(APP_NAME, "A copy is still running. Cancel it and quit?"):
                return
            self.cancel()
        self.root.destroy()


def main() -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    root.title(APP_NAME)
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)
    root.minsize(760, 640)
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
