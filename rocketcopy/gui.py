"""RocketCopy desktop GUI (tkinter, standard library only)."""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk
from typing import Optional, Union

from . import APP_NAME, __version__, winutil
from .tray import TrayIcon
from .drives import estimate_seconds, free_space, recommended_threads
from .engine import (CopyOptions, RetryJob, RobocopyRun, build_args, describe_exit_code,
                     failed_paths, format_command, retry_options)
from .progress import (RateMeter, eta_seconds, fmt_bytes, fmt_duration, plural, progress_fraction,
                       split_patterns)
from .scan import ScanResult, scan_tree
from .verify import VerifyResult, verify_trees

SETTINGS_PATH = os.path.join(
    os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME, "settings.json"
)
POLL_MS = 200
RESULTS_URL = "RESULTS.md"

MODE_LABELS = {
    "copy": "Copy: replace destination files that differ",
    "update": "Update: never replace a newer destination file",
    "mirror": "Mirror: make destination identical (deletes extra files!)",
}

Job = Union[RobocopyRun, RetryJob]


# ------------------------------------------------------------------ theme ---

PALETTES = {
    "dark": dict(bg="#202020", fg="#e8e8e8", field="#2c2c2c", border="#3c3c3c", button="#333333",
                 active="#404040", select="#2f6fbf", hint="#9c9c9c", danger="#ff7b72",
                 good="#56d364", bar="#3d8ee6"),
    "light": dict(bg="#f3f3f3", fg="#1b1b1b", field="#ffffff", border="#c8c8c8", button="#e9e9e9",
                  active="#dcdcdc", select="#2f6fbf", hint="#6b6b6b", danger="#c62828",
                  good="#1e7d32", bar="#2f7fd8"),
}


def apply_theme(root: tk.Tk, choice: str) -> dict:
    """Apply 'light', 'dark' or 'system'. Returns the palette used."""
    name = choice if choice in PALETTES else ("dark" if winutil.system_uses_dark_mode() else "light")
    p = PALETTES[name]
    style = ttk.Style(root)
    style.theme_use("clam")  # the one built-in theme whose colours can all be changed
    style.configure(".", background=p["bg"], foreground=p["fg"], fieldbackground=p["field"],
                    bordercolor=p["border"], lightcolor=p["bg"], darkcolor=p["bg"],
                    troughcolor=p["field"], selectbackground=p["select"],
                    selectforeground="#ffffff", insertcolor=p["fg"], arrowcolor=p["fg"],
                    focuscolor=p["select"])
    style.map(".", background=[("disabled", p["bg"])], foreground=[("disabled", p["hint"])])
    style.configure("TButton", background=p["button"], padding=(10, 4))
    style.map("TButton", background=[("disabled", p["bg"]), ("pressed", p["active"]),
                                     ("active", p["active"])])
    style.configure("Accent.TButton", background=p["select"], foreground="#ffffff")
    style.map("Accent.TButton", background=[("disabled", p["bg"]), ("active", "#3c82d8")],
              foreground=[("disabled", p["hint"])])
    for w in ("TEntry", "TSpinbox"):
        style.configure(w, fieldbackground=p["field"], foreground=p["fg"], padding=3)
        style.map(w, fieldbackground=[("readonly", p["bg"]), ("disabled", p["bg"])],
                  foreground=[("disabled", p["hint"])])
    for w in ("TCheckbutton", "TRadiobutton"):
        style.configure(w, indicatorbackground=p["field"], indicatorforeground=p["fg"])
        style.map(w, background=[("active", p["bg"])],
                  indicatorbackground=[("selected", p["select"]), ("disabled", p["bg"])],
                  indicatorforeground=[("selected", "#ffffff")])
    style.configure("Treeview", background=p["field"], fieldbackground=p["field"], foreground=p["fg"],
                    rowheight=22)
    style.configure("Treeview.Heading", background=p["button"], foreground=p["fg"], relief="flat")
    style.map("Treeview.Heading", background=[("active", p["active"])])
    style.configure("TNotebook", background=p["bg"], bordercolor=p["border"])
    style.configure("TNotebook.Tab", background=p["button"], foreground=p["fg"], padding=(10, 3))
    style.map("TNotebook.Tab", background=[("selected", p["field"])])
    style.configure("Horizontal.TProgressbar", background=p["bar"], troughcolor=p["field"],
                    bordercolor=p["border"], thickness=16)
    style.configure("TLabelframe", bordercolor=p["border"])
    style.configure("TLabelframe.Label", foreground=p["fg"], font=("Segoe UI", 9, "bold"))
    style.configure("Hint.TLabel", foreground=p["hint"])
    style.configure("Danger.TLabel", foreground=p["danger"])
    style.configure("Good.TLabel", foreground=p["good"])
    style.configure("Big.TLabel", font=("Segoe UI", 11, "bold"))
    root.configure(background=p["bg"])
    for opt, key in (("background", "bg"), ("foreground", "fg"), ("activeBackground", "select"),
                     ("activeForeground", "fg"), ("selectColor", "fg")):
        root.option_add(f"*Menu.{opt}", p[key])
    root.option_add("*TCombobox*Listbox.background", p["field"])
    _recolor_menus(root, p)
    # The native window frame exists only once Tk has shown the window.
    root.after(30, lambda: winutil.set_dark_title_bar(root, name == "dark"))
    return p


def _recolor_menus(widget: tk.Misc, p: dict) -> None:
    for child in widget.winfo_children():
        if isinstance(child, tk.Menu):
            child.configure(background=p["bg"], foreground=p["fg"], activebackground=p["select"],
                            activeforeground="#ffffff", selectcolor=p["fg"])
        _recolor_menus(child, p)


def _make_tree(parent, columns: tuple, widths: tuple, height: int = 6) -> ttk.Treeview:
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, columns=columns, show="headings", height=height)
    for c, w in zip(columns, widths):
        tree.heading(c, text=c.capitalize())
        tree.column(c, width=w, stretch=(w > 150), anchor="e" if c == "size" else "w")
    sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    tree.frame = frame  # type: ignore[attr-defined]
    return tree


# ---------------------------------------------------------- preview dialog ---

class PreviewDialog(tk.Toplevel):
    """Runs robocopy with /L (list only) and shows what a copy would do:
    files to copy, files and folders to delete, free space, and a rough time."""

    SHOW_ROWS = 5000

    def __init__(self, app: "App", opts: CopyOptions):
        super().__init__(app.root)
        self.app = app
        self.opts = opts
        self.title(f"Preview – {APP_NAME}")
        self.configure(background=app.palette["bg"])
        self.transient(app.root)
        self.geometry("900x620")
        self.minsize(640, 420)
        self.after(30, lambda: winutil.set_dark_title_bar(self, app.palette is PALETTES["dark"]))

        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        self.l_head = ttk.Label(body, text="Comparing source and destination… nothing is copied yet.",
                                style="Big.TLabel")
        self.l_head.pack(anchor="w")
        self.l_lines = ttk.Frame(body)
        self.l_lines.pack(fill="x", pady=(8, 8))
        self.pbar = ttk.Progressbar(body, mode="indeterminate")
        self.pbar.pack(fill="x")
        self.pbar.start(15)

        self.nb = ttk.Notebook(body)
        self.nb.pack(fill="both", expand=True, pady=(10, 0))
        self.t_copy = _make_tree(self.nb, ("action", "size", "path"), (90, 100, 600), 12)
        self.t_del = _make_tree(self.nb, ("type", "size", "path"), (70, 100, 600), 12)
        self.nb.add(self.t_copy.frame, text="To copy")
        if opts.mode == "mirror":
            self.nb.add(self.t_del.frame, text="To delete")

        btns = ttk.Frame(body)
        btns.pack(fill="x", pady=(10, 0))
        self.b_start = ttk.Button(btns, text="Start copy", style="Accent.TButton",
                                  command=self._start, state="disabled")
        self.b_start.pack(side="right")
        ttk.Button(btns, text="Close", command=self._close).pack(side="right", padx=8)
        self.protocol("WM_DELETE_WINDOW", self._close)

        self.run = RobocopyRun(dataclasses.replace(opts, dry_run=True, log_file=None))
        self.run.start()
        self.after(POLL_MS, self._poll)

    def _line(self, text: str, style: str = "TLabel") -> None:
        ttk.Label(self.l_lines, text=text, style=style).pack(anchor="w")

    def _poll(self) -> None:
        if not self.winfo_exists():
            return
        st = self.run.snapshot()
        if self.run.exit_code is None:
            self.l_head.config(text=f"Comparing… {st.processed_files:,} files looked at")
            self.after(POLL_MS, self._poll)
            return
        self.pbar.stop()
        self.pbar.pack_forget()
        code = self.run.exit_code
        if code >= 16 or code < 0:
            self.l_head.config(text="Could not compare the folders.", style="Danger.TLabel")
            for c, what, msg in st.errors[:5]:
                self._line(f"Error {c}: {what} – {msg}", "Danger.TLabel")
            return
        self._show(st)

    def _show(self, st) -> None:
        o = self.opts
        if st.copied_files:
            self.l_head.config(text=f"{plural(st.copied_files, 'file')} ({fmt_bytes(st.copied_bytes)}) "
                                    "will be copied.")
        else:
            self.l_head.config(text="Nothing needs copying: the destination is already up to date.")
        self._line(f"{plural(st.skipped_files, 'file')} already match and will be skipped.")
        if o.mode == "mirror":
            if st.extra_files or st.extra_dirs:
                self._line(f"{plural(st.extra_files, 'file')} ({fmt_bytes(st.extra_bytes)}) and "
                           f"{plural(st.extra_dirs, 'folder')} exist only in the destination and will be "
                           "DELETED.", "Danger.TLabel")
            else:
                self._line("Nothing will be deleted.")
        elif st.extra_files:
            self._line(f"{plural(st.extra_files, 'file')} exist only in the destination; they will be "
                       "left alone.", "Hint.TLabel")

        free = free_space(o.dest)
        need = st.copied_bytes - (st.extra_bytes if o.mode == "mirror" else 0)
        drive = os.path.splitdrive(os.path.abspath(o.dest))[0] or o.dest
        if free is not None:
            if need > free:
                self._line(f"Not enough space on drive {drive}: needs about {fmt_bytes(need)}, "
                           f"only {fmt_bytes(free)} free.", "Danger.TLabel")
            else:
                self._line(f"Drive {drive} has {fmt_bytes(free)} free, which is enough.", "Good.TLabel")
        secs = (estimate_seconds(st.copied_files, st.copied_bytes, o.source, o.dest)
                + st.skipped_files * 0.00005)
        self._line(f"Rough time with {o.threads} threads: {fmt_duration(max(1, secs))}  "
                   "(a guess from the drive types; the real figure appears once copying starts).",
                   "Hint.TLabel")

        for status, size, path in st.copy_list[:self.SHOW_ROWS]:
            self.t_copy.insert("", "end", values=(status, fmt_bytes(size), path))
        self.nb.tab(0, text=f"To copy ({st.copied_files:,})")
        if o.mode == "mirror":
            for path in st.extra_dir_list[:self.SHOW_ROWS]:
                self.t_del.insert("", "end", values=("Folder", "", path))
            for size, path in st.extra_list[:self.SHOW_ROWS]:
                self.t_del.insert("", "end", values=("File", fmt_bytes(size), path))
            self.nb.tab(1, text=f"To delete ({st.extra_files + st.extra_dirs:,})")
        if max(len(st.copy_list), len(st.extra_list)) > self.SHOW_ROWS:
            self._line(f"Lists show the first {self.SHOW_ROWS:,} entries.", "Hint.TLabel")
        if st.copied_files or st.extra_files or st.extra_dirs:
            self.b_start.config(state="normal")

    def _start(self) -> None:
        self.destroy()
        self.app.start(confirmed=True)

    def _close(self) -> None:
        if self.run.running:
            self.run.cancel()
        self.destroy()


# -------------------------------------------------------------------- app ---

class App(ttk.Frame):
    def __init__(self, root: tk.Tk, initial: Optional[dict] = None):
        super().__init__(root, padding=12)
        self.root = root
        self.job: Optional[Job] = None
        self.phase = "idle"            # idle | copy | retry | verify
        self.copy_opts: Optional[CopyOptions] = None
        self.copy_text = ""
        self.copy_ok = True
        self.last_errors: list = []
        self.scan: Optional[ScanResult] = None
        self.scan_cancel = threading.Event()
        self.verify: Optional[VerifyResult] = None
        self.verify_cancel = threading.Event()
        self.verify_started = 0.0
        self.meter = RateMeter()
        self.shown_errors = 0
        self.awake = False
        self.tray: Optional[TrayIcon] = None
        self._tray_at = 0.0
        self._tray_off: Optional[str] = None
        self._detect_token = 0
        self._detect_result: Optional[tuple] = None
        self._detect_after: Optional[str] = None

        s = self._load_settings()
        s.update({k: v for k, v in (initial or {}).items() if v})
        self.v_src = tk.StringVar(value=s.get("source", ""))
        self.v_dst = tk.StringVar(value=s.get("dest", ""))
        self.v_mode = tk.StringVar(value=s.get("mode", "copy"))
        self.v_threads = tk.IntVar(value=s.get("threads", 16))
        self.v_auto = tk.BooleanVar(value=s.get("auto_threads", True))
        self.v_retries = tk.IntVar(value=s.get("retries", 1))
        self.v_unbuffered = tk.BooleanVar(value=s.get("unbuffered", False))
        self.v_prescan = tk.BooleanVar(value=s.get("prescan", True))
        self.v_verify = tk.BooleanVar(value=s.get("verify", True))
        self.v_hash = tk.BooleanVar(value=s.get("verify_contents", False))
        self.v_awake = tk.BooleanVar(value=s.get("keep_awake", True))
        self.v_notify = tk.BooleanVar(value=s.get("notify", True))
        self.v_theme = tk.StringVar(value=s.get("theme", "system"))
        self.v_xd = tk.StringVar(value=s.get("exclude_dirs", ""))
        self.v_xf = tk.StringVar(value=s.get("exclude_files", ""))
        self.v_menu = tk.BooleanVar(value=winutil.context_menu_installed())
        self.v_cmd = tk.StringVar()
        self.v_drives = tk.StringVar()

        self.palette = apply_theme(root, self.v_theme.get())
        self._build_menu()
        self._build()
        for v in (self.v_src, self.v_dst, self.v_mode, self.v_threads, self.v_retries,
                  self.v_unbuffered, self.v_xd, self.v_xf):
            v.trace_add("write", lambda *_: self._update_preview())
        for v in (self.v_src, self.v_dst):
            v.trace_add("write", lambda *_: self._schedule_detect())
        self.v_auto.trace_add("write", lambda *_: self._auto_changed())
        self._auto_changed()
        self._update_preview()
        self._schedule_detect()
        root.protocol("WM_DELETE_WINDOW", self._on_close)

    # -- layout ----------------------------------------------------------
    def _build_menu(self) -> None:
        bar = tk.Menu(self.root)
        m_file = tk.Menu(bar, tearoff=False)
        m_file.add_command(label="Preview…", accelerator="Ctrl+P", command=self.preview)
        m_file.add_command(label="Start copy", accelerator="Ctrl+Enter", command=self.start)
        m_file.add_separator()
        m_file.add_command(label="Exit", command=self._on_close)
        bar.add_cascade(label="File", menu=m_file)

        m_view = tk.Menu(bar, tearoff=False)
        for value, label in (("system", "Match Windows"), ("light", "Light"), ("dark", "Dark")):
            m_view.add_radiobutton(label=label, value=value, variable=self.v_theme,
                                   command=self._theme_changed)
        bar.add_cascade(label="Theme", menu=m_view)

        m_tools = tk.Menu(bar, tearoff=False)
        m_tools.add_checkbutton(label="Show in Explorer's right-click menu", variable=self.v_menu,
                                command=self._toggle_context_menu)
        m_tools.add_command(label="Copy robocopy command", command=self._copy_command)
        bar.add_cascade(label="Tools", menu=m_tools)

        m_help = tk.Menu(bar, tearoff=False)
        m_help.add_command(label="Benchmark results", command=self._open_results)
        m_help.add_command(label=f"About {APP_NAME}", command=self._about)
        bar.add_cascade(label="Help", menu=m_help)
        self.root.config(menu=bar)
        self.root.bind("<Control-p>", lambda e: self.preview())
        self.root.bind("<Control-Return>", lambda e: self.start())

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
                  style="Hint.TLabel").grid(row=2, column=1, sticky="w")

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
        self.sp_threads = ttk.Spinbox(tf, from_=1, to=128, width=5, textvariable=self.v_threads)
        self.sp_threads.pack(side="left")
        ttk.Checkbutton(tf, text="Automatic", variable=self.v_auto).pack(side="left", padx=(8, 0))
        ttk.Label(tf, text="      Retries").pack(side="left")
        ttk.Spinbox(tf, from_=0, to=10, width=4, textvariable=self.v_retries).pack(side="left", padx=4)
        row += 1
        ttk.Label(opts, textvariable=self.v_drives, style="Hint.TLabel").grid(
            row=row, column=1, columnspan=3, sticky="w")

        row += 1
        ttk.Label(opts, text="Exclude folders").grid(row=row, column=0, sticky="w", pady=2, padx=(0, 8))
        ttk.Entry(opts, textvariable=self.v_xd).grid(row=row, column=1, columnspan=3, sticky="ew", pady=2)
        row += 1
        ttk.Label(opts, text="Exclude files").grid(row=row, column=0, sticky="w", pady=2)
        ttk.Entry(opts, textvariable=self.v_xf).grid(row=row, column=1, columnspan=3, sticky="ew", pady=2)
        row += 1
        ttk.Label(opts, text="Separate with ;   e.g.  node_modules; .venv; *.tmp",
                  style="Hint.TLabel").grid(row=row, column=1, sticky="w")

        checks = (
            (("Count files first, to show % and time left", self.v_prescan),
             ("Unbuffered I/O (faster for very large files)", self.v_unbuffered)),
            (("Check the copy afterwards (file count and sizes)", self.v_verify),
             ("…and compare contents (reads everything twice)", self.v_hash)),
            (("Keep the PC awake while copying", self.v_awake),
             ("Notify me when finished (sound and notification)", self.v_notify)),
        )
        for pair in checks:
            row += 1
            for col, (text, var) in enumerate(pair):
                ttk.Checkbutton(opts, text=text, variable=var).grid(
                    row=row, column=col * 2, columnspan=2, sticky="w", pady=(4 if col == 0 else 0, 0))

        row += 1
        ttk.Label(opts, text="Command").grid(row=row, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(opts, textvariable=self.v_cmd, state="readonly").grid(
            row=row, column=1, columnspan=3, sticky="ew", pady=(8, 0))

        btns = ttk.Frame(self)
        btns.grid(row=2, column=0, sticky="ew", pady=10)
        self.b_preview = ttk.Button(btns, text="Preview…", command=self.preview)
        self.b_preview.pack(side="left")
        self.b_start = ttk.Button(btns, text="Start copy", style="Accent.TButton", command=self.start)
        self.b_start.pack(side="left", padx=(8, 0))
        self.b_pause = ttk.Button(btns, text="Pause", command=self.toggle_pause, state="disabled")
        self.b_pause.pack(side="left", padx=(8, 0))
        self.b_cancel = ttk.Button(btns, text="Cancel", command=self.cancel, state="disabled")
        self.b_cancel.pack(side="left", padx=(8, 0))
        self.b_retry = ttk.Button(btns, text="Retry failed", command=self.retry_failed, state="disabled")
        self.b_retry.pack(side="left", padx=(8, 0))
        ttk.Button(btns, text="Open destination", command=self._open_dest).pack(side="right")

        prog = ttk.LabelFrame(self, text="Progress", padding=8)
        prog.grid(row=3, column=0, sticky="nsew")
        prog.columnconfigure(1, weight=1)
        self.rowconfigure(3, weight=1)
        self.pbar = ttk.Progressbar(prog, mode="determinate", maximum=1000)
        self.pbar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.l_pct = ttk.Label(prog, text="", width=8, anchor="e")
        self.l_pct.grid(row=0, column=2, padx=(8, 0))

        self.labels: dict[str, ttk.Label] = {}
        for i, key in enumerate(("Files", "Data", "Speed", "Time", "Problems")):
            ttk.Label(prog, text=key).grid(row=i + 1, column=0, sticky="w", padx=(0, 12))
            lab = ttk.Label(prog, text="–")
            lab.grid(row=i + 1, column=1, columnspan=2, sticky="w")
            self.labels[key] = lab
        self.l_current = ttk.Label(prog, text="", style="Hint.TLabel")
        self.l_current.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(4, 4))

        self.err_tree = _make_tree(prog, ("problem", "file", "message"), (110, 420, 260), 5)
        self.err_tree.frame.grid(row=7, column=0, columnspan=3, sticky="nsew")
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

    def _valid_options(self) -> Optional[CopyOptions]:
        try:
            opts = self._copy_options()
            opts.validate()
            return opts
        except (ValueError, tk.TclError) as e:
            messagebox.showerror(APP_NAME, str(e))
            return None

    def _update_preview(self) -> None:
        try:
            self.v_cmd.set(format_command(build_args(self._copy_options())))
        except (tk.TclError, ValueError):
            pass  # half-typed number in a spinbox

    def _busy(self) -> bool:
        return self.phase != "idle"

    def _set_buttons(self) -> None:
        busy = self._busy()
        copying = self.phase in ("copy", "retry")
        self.b_start.config(state="disabled" if busy else "normal")
        self.b_preview.config(state="disabled" if busy else "normal")
        self.b_cancel.config(state="normal" if busy else "disabled")
        self.b_pause.config(state="normal" if copying else "disabled")
        if not copying:
            self.b_pause.config(text="Pause")
        can_retry = not busy and self.copy_opts is not None and bool(failed_paths(self.last_errors))
        self.b_retry.config(state="normal" if can_retry else "disabled")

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
            "threads": self.v_threads.get(), "auto_threads": self.v_auto.get(),
            "retries": self.v_retries.get(), "unbuffered": self.v_unbuffered.get(),
            "prescan": self.v_prescan.get(), "verify": self.v_verify.get(),
            "verify_contents": self.v_hash.get(), "keep_awake": self.v_awake.get(),
            "notify": self.v_notify.get(), "theme": self.v_theme.get(),
            "exclude_dirs": self.v_xd.get(), "exclude_files": self.v_xf.get(),
        }
        try:
            os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError:
            pass

    # -- automatic thread count -------------------------------------------
    def _auto_changed(self) -> None:
        self.sp_threads.config(state="disabled" if self.v_auto.get() else "normal")
        self._schedule_detect()

    def _schedule_detect(self) -> None:
        if self._detect_after:
            self.after_cancel(self._detect_after)
        self._detect_after = self.after(400, self._detect)

    def _detect(self) -> None:
        """Look up the drive types in a thread (a sleeping network drive can
        take seconds to answer) and apply the result on the GUI thread."""
        self._detect_after = None
        src, dst = self.v_src.get().strip().strip('"'), self.v_dst.get().strip().strip('"')
        if not src or not dst:
            self.v_drives.set("Pick both folders to choose threads automatically."
                              if self.v_auto.get() else "")
            return
        self._detect_token += 1
        token = self._detect_token
        self._detect_result = None

        def work():
            try:
                self._detect_result = (token, *recommended_threads(src, dst))
            except Exception as e:  # never let a drive query break the GUI
                self._detect_result = (token, None, f"Could not detect drive types ({e})")

        threading.Thread(target=work, daemon=True).start()
        self.after(100, self._apply_detect)

    def _apply_detect(self) -> None:
        res = self._detect_result
        if res is None:
            self.after(100, self._apply_detect)
            return
        token, threads, route = res
        if token != self._detect_token:
            return
        if threads and self.v_auto.get():
            self.v_threads.set(threads)
            self.v_drives.set(f"{route}:  {threads} threads")
        else:
            self.v_drives.set(route)

    # -- menu actions ------------------------------------------------------
    def _theme_changed(self) -> None:
        self.palette = apply_theme(self.root, self.v_theme.get())
        self._save_settings()

    def _toggle_context_menu(self) -> None:
        try:
            if self.v_menu.get():
                winutil.install_context_menu()
                messagebox.showinfo(APP_NAME, "Added to Explorer's right-click menu:\n\n"
                                    f"• Paste with {APP_NAME}: copy (Ctrl+C) or cut (Ctrl+X) files "
                                    "in Explorer, then right-click a folder or inside one\n"
                                    f"• Copy with {APP_NAME}…: right-click a folder to copy it\n\n"
                                    "On Windows 11 these are under 'Show more options'.")
            else:
                winutil.uninstall_context_menu()
        except OSError as e:
            messagebox.showerror(APP_NAME, f"Could not change the right-click menu:\n{e}")
        self.v_menu.set(winutil.context_menu_installed())

    def _copy_command(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.v_cmd.get())
        self.status.config(text="Robocopy command copied to the clipboard.")

    def _open_results(self) -> None:
        local = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), RESULTS_URL)
        if os.path.exists(local):
            os.startfile(local)
        else:
            messagebox.showinfo(APP_NAME, "RESULTS.md is not next to the program. It is in the "
                                "project's repository.")

    def _about(self) -> None:
        messagebox.showinfo(APP_NAME, f"{APP_NAME} {__version__}\n\nFast multithreaded folder copies, "
                            "using Windows' own robocopy as the engine.\n\n"
                            f"Settings: {SETTINGS_PATH}")

    # -- actions ---------------------------------------------------------
    def preview(self) -> None:
        if self._busy():
            return
        opts = self._valid_options()
        if opts is None:
            return
        self._save_settings()
        try:
            PreviewDialog(self, opts)
        except (OSError, ValueError) as e:
            messagebox.showerror(APP_NAME, f"Could not start robocopy:\n{e}")

    def start(self, confirmed: bool = False) -> None:
        if self._busy():
            return
        opts = self._valid_options()
        if opts is None:
            return
        if (not confirmed and opts.mode == "mirror" and os.path.isdir(opts.dest)
                and any(os.scandir(opts.dest))):
            answer = messagebox.askyesnocancel(
                APP_NAME,
                f"Mirror mode will DELETE every file in\n\n{opts.dest}\n\n"
                "that is not in the source folder.\n\n"
                "Yes: start now.   No: show me first (Preview).   Cancel: do nothing.",
                icon="warning", default="no")
            if answer is None:
                return
            if answer is False:
                self.preview()
                return
        self._save_settings()
        self.copy_opts = opts
        self.last_errors = []
        self._clear_progress()

        try:
            job = RobocopyRun(opts)
            job.start()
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
        self._begin(job, "copy", "Copying…")

    def retry_failed(self) -> None:
        if self._busy() or self.copy_opts is None:
            return
        jobs = retry_options(self.copy_opts, self.last_errors)
        if not jobs:
            messagebox.showinfo(APP_NAME, "There are no failed files to retry.")
            return
        self._clear_progress()
        job = RetryJob(jobs)
        job.start()
        n = len(failed_paths(self.last_errors))
        self.last_errors = []
        self._begin(job, "retry", f"Retrying {n:,} failed item(s)…")

    def _clear_progress(self) -> None:
        for item in self.err_tree.get_children():
            self.err_tree.delete(item)
        self.shown_errors = 0
        self.meter = RateMeter()
        self.scan = None
        self.scan_cancel = threading.Event()
        self.verify = None
        self.verify_cancel = threading.Event()
        for lab in self.labels.values():
            lab.config(text="–")
        self.l_pct.config(text="")

    def _begin(self, job: Job, phase: str, text: str) -> None:
        self.job = job
        self.phase = phase
        if self.v_awake.get() and not self.awake:
            self.awake = winutil.keep_awake(True)
        self.pbar.config(mode="indeterminate")
        self.pbar.start(15)
        self._set_buttons()
        self.status.config(text=text)
        self.after(POLL_MS, self._poll)

    def toggle_pause(self) -> None:
        job = self.job
        if job is None or self.phase not in ("copy", "retry"):
            return
        if job.paused:
            if job.resume():
                self.meter.reset()
                self.b_pause.config(text="Pause")
                self.status.config(text="Copying…")
        elif job.pause():
            self.b_pause.config(text="Resume")
            self.status.config(text="Paused. Files being copied stay open until you resume or cancel.")
        else:
            self.status.config(text="Could not pause right now; try again in a moment.")

    def cancel(self) -> None:
        if self.phase == "verify":
            self.verify_cancel.set()
            self.status.config(text="Stopping the check…")
        elif self.job and self.job.running:
            self.status.config(text="Cancelling…")
            self.scan_cancel.set()
            self.job.cancel()

    # -- polling -----------------------------------------------------------
    def _poll(self) -> None:
        if self.phase == "verify":
            self._poll_verify()
            return
        job = self.job
        if job is None:
            return
        st = job.snapshot()
        if not job.paused:
            self.meter.add(job.elapsed, st.processed_files, st.processed_bytes, st.copied_bytes)
        rates = self.meter.rates() or [0.0, 0.0, 0.0]
        fps, pbps, cbps = (rates + [0.0, 0.0, 0.0])[:3]
        scan = self.scan
        total_known = scan is not None and scan.done and not scan.cancelled

        if total_known and scan.files:
            if str(self.pbar.cget("mode")) != "determinate":
                self.pbar.stop()
                self.pbar.config(mode="determinate")
            frac = progress_fraction(st.processed_files, st.processed_bytes, scan.files, scan.bytes)
            self.pbar["value"] = frac * 1000
            self.l_pct.config(text=f"{frac * 100:.1f}%")
            self.labels["Files"].config(
                text=f"{st.processed_files:,} of {scan.files:,}   "
                     f"({st.copied_files:,} copied, {st.skipped_files:,} unchanged)")
            self.labels["Data"].config(
                text=f"{fmt_bytes(st.processed_bytes)} of {fmt_bytes(scan.bytes)}   "
                     f"({fmt_bytes(st.copied_bytes)} written)")
            eta = eta_seconds(st.processed_files, st.processed_bytes, scan.files, scan.bytes, fps, pbps)
            finish = (time.strftime("  (done around %H:%M)", time.localtime(time.time() + eta))
                      if eta and eta > 60 else "")
            self.labels["Time"].config(
                text=f"{fmt_duration(job.elapsed)} elapsed,  about {fmt_duration(eta)} left{finish}")
        else:
            counting = f"   (counting source: {scan.files:,} files so far)" if scan and not scan.done else ""
            self.l_pct.config(text="")
            self.labels["Files"].config(
                text=f"{st.processed_files:,}   ({st.copied_files:,} copied, "
                     f"{st.skipped_files:,} unchanged){counting}")
            self.labels["Data"].config(text=f"{fmt_bytes(st.copied_bytes)} written")
            self.labels["Time"].config(text=f"{fmt_duration(job.elapsed)} elapsed")

        if job.paused:
            self.labels["Speed"].config(text="paused")
            self._tray_progress("Paused")
        else:
            self.labels["Speed"].config(text=f"{fps:,.0f} files/s   {fmt_bytes(cbps)}/s written")
            verb = "Retrying" if self.phase == "retry" else "Copying"
            if total_known and scan.files:
                self._tray_progress(f"{verb} {fmt_bytes(st.processed_bytes)} of {fmt_bytes(scan.bytes)} "
                                    f"({fmt_bytes(cbps)}/s), {frac * 100:.0f}%")
            else:
                self._tray_progress(f"{verb} {fmt_bytes(st.copied_bytes)} ({fmt_bytes(cbps)}/s)…")
        self.labels["Problems"].config(text=f"{len(st.errors):,} errors")
        if st.current:
            self.l_current.config(text=st.current)
        for code, what, msg in st.errors[self.shown_errors:]:
            self.err_tree.insert("", "end", values=(f"Error {code}", what, msg))
        self.shown_errors = len(st.errors)

        if job.exit_code is None:
            self.after(POLL_MS, self._poll)
        else:
            self._copy_finished(job, st)

    def _copy_finished(self, job: Job, st) -> None:
        self.pbar.stop()
        self.pbar.config(mode="determinate")
        self.scan_cancel.set()
        self.l_current.config(text="")
        self.last_errors = st.errors
        code = job.exit_code
        if code == -1:
            self.status.config(text=f"Cancelled after {fmt_duration(job.elapsed)}.")
            self._end_session()
            self._tray_remove()
            return
        ok = code is not None and 0 <= code < 8
        if ok:
            self.pbar["value"] = 1000
            self.l_pct.config(text="100%")
        files = st.summary.get("files")
        detail = (f"{files[1]:,} copied, {files[2]:,} unchanged, {files[4]:,} failed"
                  if files and len(files) >= 5 else
                  f"{st.copied_files:,} copied, {len(st.errors):,} errors")
        what = "Retry" if self.phase == "retry" else "Copy"
        self.copy_text = f"{what}: {describe_exit_code(code)}  {detail}.  Took {fmt_duration(job.elapsed)}."
        self.copy_ok = ok
        self.status.config(text=self.copy_text)
        if self.phase == "copy" and self.v_verify.get() and code is not None and code < 16:
            self._start_verify()
            return
        self._report(self.copy_text, ok)

    # -- verification ------------------------------------------------------
    def _start_verify(self) -> None:
        opts = self.copy_opts
        assert opts is not None
        self.phase = "verify"
        self._set_buttons()
        self.verify = VerifyResult()
        self.verify_cancel = threading.Event()
        self.verify_started = time.perf_counter()
        threading.Thread(
            target=verify_trees,
            args=(opts.source, opts.dest),
            kwargs=dict(mode=opts.mode, exclude_dirs=opts.exclude_dirs, exclude_files=opts.exclude_files,
                        compare_contents=self.v_hash.get(), result=self.verify, cancel=self.verify_cancel),
            daemon=True,
        ).start()
        self.pbar["value"] = 0
        self.l_pct.config(text="")
        self.status.config(text="Checking the copy…")
        self.after(POLL_MS, self._poll)

    def _poll_verify(self) -> None:
        v = self.verify
        assert v is not None
        total = self.scan.files if self.scan and self.scan.done and not self.scan.cancelled else 0
        if total:
            frac = min(1.0, (v.checked_files + v.problem_count) / total)
            self.pbar["value"] = frac * 1000
            self.l_pct.config(text=f"{frac * 100:.1f}%")
        hashed = f", contents of {fmt_bytes(v.hashed_bytes)} compared" if self.v_hash.get() else ""
        self.labels["Time"].config(
            text=f"checking for {fmt_duration(time.perf_counter() - self.verify_started)}")
        self.status.config(text=f"Checking the copy: {v.checked_files:,} files matched{hashed}…")
        self._tray_progress(f"Checking the copy: {v.checked_files:,} files matched")
        self.labels["Problems"].config(
            text=f"{len(self.last_errors):,} copy errors, {v.problem_count:,} check problems")
        if not v.done:
            self.after(POLL_MS, self._poll)
            return
        for kind, rel in v.problems():
            self.err_tree.insert("", "end", values=(kind, rel, ""))
        took = fmt_duration(time.perf_counter() - self.verify_started)
        if v.cancelled:
            check = "Check stopped before the end."
        elif v.ok:
            check = (f"Check passed: all {v.checked_files:,} files are in the destination with the same "
                     f"{'contents' if self.v_hash.get() else 'size'} ({took}).")
        else:
            check = f"Check found {v.problem_count:,} problem(s); they are listed below ({took})."
        if v.newer_in_dest:
            check += f" {v.newer_in_dest:,} newer destination file(s) were kept, as Update mode does."
        self._report(f"{self.copy_text}\n\n{check}", self.copy_ok and (v.ok or v.cancelled))

    # -- finishing -----------------------------------------------------------
    def _end_session(self) -> None:
        self.phase = "idle"
        self.job = None
        if self.awake:
            winutil.keep_awake(False)
            self.awake = False
        self._set_buttons()

    def _report(self, text: str, ok: bool) -> None:
        self._end_session()
        self.status.config(text=text.replace("\n\n", "  "))
        if self.v_notify.get():
            winutil.play_sound(ok)
            winutil.flash_taskbar(self.root)
            self._tray_done("Copy finished" if ok else "Copy finished with problems",
                            text.replace("\n\n", "\n"), ok)
        else:
            self._tray_remove()
        if failed_paths(self.last_errors):
            text += "\n\nUse 'Retry failed' to copy just the files that failed."
        (messagebox.showinfo if ok else messagebox.showwarning)(APP_NAME, text)

    def _on_close(self) -> None:
        if self._busy():
            if not messagebox.askyesno(APP_NAME, "A copy is still running. Cancel it and quit?"):
                return
            self.verify_cancel.set()
            self.scan_cancel.set()
            if self.job:
                self.job.cancel()
        if self.awake:
            winutil.keep_awake(False)
        self._tray_remove()
        self._save_settings()
        self.root.destroy()

    # -- notification-area icon --------------------------------------------
    def _tray_progress(self, tip: str) -> None:
        """Show progress in the tray icon's tooltip (at most once a second)."""
        if self._tray_off:
            self.after_cancel(self._tray_off)
            self._tray_off = None
        now = time.monotonic()
        if self.tray and self.tray.visible and now - self._tray_at < 1.0:
            return
        self._tray_at = now
        if self.tray is None:
            self.tray = TrayIcon(self.root)
        self.tray.show(tip)

    def _tray_done(self, title: str, text: str, ok: bool) -> None:
        """Say how it went in a notification; the icon leaves 30 s later."""
        if self.tray is None:
            self.tray = TrayIcon(self.root)
        self.tray.notify(title, text, warning=not ok)
        self._tray_off = self.after(30_000, self._tray_remove)

    def _tray_remove(self) -> None:
        self._tray_off = None
        if self.tray:
            self.tray.remove()


def clean_cli_path(p: Optional[str]) -> Optional[str]:
    """Explorer passes a drive root as "D:\\" in quotes, which Windows turns
    into D:" (backslash-quote is an escaped quote). Undo that."""
    if not p:
        return None
    p = p.strip().strip('"')
    if len(p) == 2 and p[1] == ":":
        p += "\\"
    return os.path.normpath(p)


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog=APP_NAME.lower(), description=f"{APP_NAME}: fast folder copies.")
    ap.add_argument("--source", help="folder to copy from")
    ap.add_argument("--dest", help="folder to copy into")
    ap.add_argument("--mode", choices=("copy", "update", "mirror"))
    ap.add_argument("--paste", metavar="FOLDER",
                    help="paste the files copied or cut in Explorer into FOLDER")
    ap.add_argument("--items", nargs="+", metavar="PATH",
                    help="with --paste: paste these instead of the clipboard")
    ap.add_argument("--move", action="store_true", help="with --items: move instead of copy")
    ap.add_argument("--uninstall", action="store_true", help=f"remove {APP_NAME} from this PC")
    ap.add_argument("--quiet", action="store_true", help="with --uninstall: ask nothing")
    return ap.parse_args(argv)


NOT_WINDOWS = (f"{APP_NAME} needs Windows: it copies with robocopy, which is part of Windows "
               "and is not available on this system.")


def main(argv: Optional[list[str]] = None) -> None:
    args = parse_args(argv)
    if sys.platform != "win32":
        print(NOT_WINDOWS, file=sys.stderr)
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(APP_NAME, NOT_WINDOWS)
            root.destroy()
        except tk.TclError:  # no display
            pass
        sys.exit(1)
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        # Own taskbar identity, so the taskbar shows this app rather than Python.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)
    except (AttributeError, OSError):
        pass
    if args.uninstall:
        _uninstall(quiet=args.quiet)
        return
    winutil.migrate_from_old_name(SETTINGS_PATH)
    root = tk.Tk()
    root.title(APP_NAME)
    try:
        root.iconbitmap(default=winutil.icon_path())  # also used by dialogs
    except tk.TclError:
        pass
    # Then replace the main window's icons with sharp, exact-size ones once
    # the native window exists.
    root.after(30, lambda: winutil.set_window_icon(root))
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)
    if args.paste:
        from .pastewin import run_paste
        if run_paste(root, clean_cli_path(args.paste), args.items, args.move, SETTINGS_PATH,
                     apply_theme):
            root.mainloop()
        else:
            root.destroy()
        return
    root.minsize(820, 760)
    initial = {"source": clean_cli_path(args.source), "dest": clean_cli_path(args.dest),
               "mode": args.mode}
    App(root, initial)
    root.mainloop()


def _uninstall(quiet: bool) -> None:
    from . import install
    settings_dir = os.path.dirname(SETTINGS_PATH)
    if not quiet:
        root = tk.Tk()
        root.withdraw()
        ok = messagebox.askyesno(
            f"Uninstall {APP_NAME}",
            f"Remove {APP_NAME} from this PC?\n\nThis removes the program, its Start menu shortcut "
            f"and its Explorer right-click entries (Paste with {APP_NAME} and the others).\n\n"
            f"Your settings are kept in {settings_dir}.", icon="question")
        if not ok:
            root.destroy()
            return
    try:
        install.uninstall(settings_dir=settings_dir)
    except Exception as e:
        if not quiet:
            messagebox.showerror(f"Uninstall {APP_NAME}", f"Could not remove everything:\n{e}")
            root.destroy()
        sys.exit(1)
    if not quiet:
        messagebox.showinfo(f"Uninstall {APP_NAME}", f"{APP_NAME} has been removed.")
        root.destroy()


if __name__ == "__main__":
    main()
