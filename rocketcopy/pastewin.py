"""The small progress window shown by "Paste with RocketCopy"."""
from __future__ import annotations

import json
import os
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Optional

from . import APP_NAME, winutil
from .drives import recommended_threads
from .engine import CopyOptions, RetryJob, describe_exit_code
from .paste import describe_items, do_renames, first_existing, plan_paste, read_clipboard
from .progress import RateMeter, eta_seconds, fmt_bytes, fmt_duration, plural, progress_fraction
from .scan import ScanResult, scan_tree
from .tray import TrayIcon

POLL_MS = 200


def _load_settings(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


class PasteWindow(ttk.Frame):
    def __init__(self, root: tk.Tk, dest: str, items: list[str], move: bool, settings: dict):
        super().__init__(root, padding=14)
        self.root = root
        self.dest = dest
        self.items = items
        self.move = move
        self.settings = settings
        self.job: Optional[RetryJob] = None
        self.jobs: list[CopyOptions] = []
        self.total = ScanResult()
        self.cancel_scan = threading.Event()
        self.meter = RateMeter()
        self.awake = False
        self.shown_errors = 0
        self.finished = False
        self.instant: list = []
        self.skipped: list = []
        self._prep: Optional[tuple] = None
        self._tray_icon: Optional[TrayIcon] = None  # made once the window exists
        self._tray_at = 0.0
        self._tray_off: Optional[str] = None

        verb = "Moving" if move else "Copying"
        dest_name = os.path.basename(dest.rstrip("\\/")) or dest
        root.title(f"{verb} {describe_items(items)} – {APP_NAME}")
        self._build(f"{verb} {describe_items(items)} to “{dest_name}”")
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.status.config(text="Preparing…")
        threading.Thread(target=self._prepare, daemon=True).start()
        self.after(50, self._wait_prepared)

    # -- layout ------------------------------------------------------------
    def _build(self, title: str) -> None:
        self.grid(sticky="nsew")
        self.columnconfigure(1, weight=1)
        ttk.Label(self, text=title, style="Big.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        src = os.path.dirname(self.items[0].rstrip("\\/")) or self.items[0]
        ttk.Label(self, text=f"From  {src}\nTo      {self.dest}", style="Hint.TLabel").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(2, 10))
        self.pbar = ttk.Progressbar(self, mode="indeterminate", maximum=1000)
        self.pbar.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.pbar.start(15)
        self.l_pct = ttk.Label(self, text="", width=7, anchor="e")
        self.l_pct.grid(row=2, column=2, padx=(8, 0))
        self.labels = {}
        for i, key in enumerate(("Files", "Data", "Speed", "Time")):
            ttk.Label(self, text=key).grid(row=3 + i, column=0, sticky="w", padx=(0, 14), pady=(4 if i == 0 else 0, 0))
            lab = ttk.Label(self, text="–")
            lab.grid(row=3 + i, column=1, columnspan=2, sticky="w", pady=(4 if i == 0 else 0, 0))
            self.labels[key] = lab
        self.l_current = ttk.Label(self, text="", style="Hint.TLabel", width=70)
        self.l_current.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        self.status = ttk.Label(self, text="", wraplength=520, justify="left")
        self.status.grid(row=8, column=0, columnspan=3, sticky="ew", pady=(8, 0))

        self.err_frame = ttk.Frame(self)
        self.err_frame.columnconfigure(0, weight=1)
        self.err_list = tk.Listbox(self.err_frame, height=5, activestyle="none", borderwidth=0,
                                   highlightthickness=1)
        self.err_list.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(self.err_frame, orient="vertical", command=self.err_list.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.err_list.config(yscrollcommand=sb.set)

        btns = ttk.Frame(self)
        btns.grid(row=10, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        self.b_close = ttk.Button(btns, text="Close", command=self._on_close)
        self.b_close.pack(side="right")
        self.b_cancel = ttk.Button(btns, text="Cancel", command=self.cancel)
        self.b_cancel.pack(side="right", padx=(0, 8))
        self.b_pause = ttk.Button(btns, text="Pause", command=self.toggle_pause, state="disabled")
        self.b_pause.pack(side="right", padx=(0, 8))
        self.b_open = ttk.Button(btns, text="Open folder", command=self._open_dest)
        self.b_open.pack(side="left")
        self.b_retry = ttk.Button(btns, text="Retry failed", command=self.retry)

    def _show_errors(self) -> None:
        if not self.err_frame.winfo_ismapped():
            p = self.root.tk.call("ttk::style", "lookup", ".", "-fieldbackground")
            fg = self.root.tk.call("ttk::style", "lookup", ".", "-foreground")
            self.err_list.config(background=p, foreground=fg)
            self.err_frame.grid(row=9, column=0, columnspan=3, sticky="nsew", pady=(8, 0))
            self.rowconfigure(9, weight=1)

    def _add_error(self, text: str) -> None:
        self._show_errors()
        self.err_list.insert("end", text)

    # -- preparation (off the GUI thread: drive queries and renames can be slow) --
    def _prepare(self) -> None:
        try:
            src = first_existing(self.items) or self.dest
            try:
                threads, _route = recommended_threads(src, self.dest)
            except Exception:
                threads = 16
            plan = plan_paste(self.items, self.dest, self.move, threads=threads,
                              retries=int(self.settings.get("retries", 1)))
            os.makedirs(self.dest, exist_ok=True)
            done, failed = do_renames(plan)
            self._prep = (plan, done, failed, None)
        except Exception as e:  # report anything unexpected in the window
            self._prep = (None, [], [], e)

    def _wait_prepared(self) -> None:
        if self._prep is None:
            self.after(50, self._wait_prepared)
            return
        plan, done, failed, error = self._prep
        if error is not None:
            self._finish(f"Could not start: {error}", ok=False)
            return
        self.instant, self.skipped, self.jobs = done, plan.skipped, plan.jobs
        for path, reason in plan.skipped:
            self._add_error(f"Skipped  {path}  ({reason})")
        if not plan.jobs:
            self._finish(self._summary(None, None), ok=not plan.skipped)
            return
        if self.settings.get("keep_awake", True):
            self.awake = winutil.keep_awake(True)
        threading.Thread(target=self._count, args=(plan.folders, plan.files), daemon=True).start()
        self._run(plan.jobs, "Moving…" if self.move else "Copying…")

    def _count(self, folders: list[str], files: list[str]) -> None:
        """Total files and bytes, for the percentage and time left."""
        total = ScanResult()
        for f in files:
            try:
                total.bytes += os.path.getsize(f)
                total.files += 1
            except OSError:
                pass
        for folder in folders:
            part = scan_tree(folder, cancel=self.cancel_scan)
            total.files += part.files
            total.bytes += part.bytes
            if part.cancelled:
                total.cancelled = True
                break
        total.done = True
        self.total = total

    # -- running -------------------------------------------------------------
    def _run(self, jobs: list[CopyOptions], text: str) -> None:
        self.meter = RateMeter()
        self.job = RetryJob(jobs)
        self.job.start()
        self.b_pause.config(state="normal", text="Pause")
        self.b_cancel.config(state="normal")
        self.b_retry.pack_forget()
        self.status.config(text=text)
        self.after(POLL_MS, self._poll)

    def toggle_pause(self) -> None:
        job = self.job
        if not job or job.exit_code is not None:
            return
        if job.paused:
            if job.resume():
                self.meter.reset()
                self.b_pause.config(text="Pause")
                self.status.config(text="Moving…" if self.move else "Copying…")
        elif job.pause():
            self.b_pause.config(text="Resume")
            self.status.config(text="Paused.")

    def cancel(self) -> None:
        if self.job and self.job.running:
            self.cancel_scan.set()
            self.job.cancel()
            self.status.config(text="Cancelling…")

    def _poll(self) -> None:
        job = self.job
        if job is None:
            return
        st = job.snapshot()
        if not job.paused:
            self.meter.add(job.elapsed, st.processed_files, st.processed_bytes, st.copied_bytes)
        fps, pbps, cbps = ((self.meter.rates() or []) + [0.0, 0.0, 0.0])[:3]
        t = self.total
        if t.done and not t.cancelled and t.files:
            if str(self.pbar.cget("mode")) != "determinate":
                self.pbar.stop()
                self.pbar.config(mode="determinate")
            frac = progress_fraction(st.processed_files, st.processed_bytes, t.files, t.bytes)
            self.pbar["value"] = frac * 1000
            self.l_pct.config(text=f"{frac * 100:.0f}%")
            self.labels["Files"].config(text=f"{st.processed_files:,} of {t.files:,}")
            self.labels["Data"].config(text=f"{fmt_bytes(st.processed_bytes)} of {fmt_bytes(t.bytes)}")
            eta = eta_seconds(st.processed_files, st.processed_bytes, t.files, t.bytes, fps, pbps)
            self.labels["Time"].config(text=f"{fmt_duration(job.elapsed)} elapsed,  "
                                            f"about {fmt_duration(eta)} left")
        else:
            self.labels["Files"].config(text=f"{st.processed_files:,}")
            self.labels["Data"].config(text=fmt_bytes(st.processed_bytes))
            self.labels["Time"].config(text=f"{fmt_duration(job.elapsed)} elapsed")
        self.labels["Speed"].config(text="paused" if job.paused else
                                    f"{fmt_bytes(cbps)}/s   ({fps:,.0f} files/s)")
        verb = "Moving" if self.move else "Copying"
        if job.paused:
            self._tray_progress("Paused")
        elif t.done and not t.cancelled and t.files:
            self._tray_progress(f"{verb} {fmt_bytes(st.processed_bytes)} of {fmt_bytes(t.bytes)} "
                                f"({fmt_bytes(cbps)}/s), {frac * 100:.0f}%")
        else:
            self._tray_progress(f"{verb} {fmt_bytes(st.processed_bytes)} ({fmt_bytes(cbps)}/s)…")
        if st.current:
            self.l_current.config(text=st.current)
        for code, what, msg in st.errors[self.shown_errors:]:
            self._add_error(f"Error {code}  {what}  {msg}")
        self.shown_errors = len(st.errors)
        if job.exit_code is None:
            self.after(POLL_MS, self._poll)
            return
        code = job.exit_code
        if code == -1:
            self._finish(f"Cancelled after {fmt_duration(job.elapsed)}. "
                         "Files already copied are kept.", ok=False)
            return
        ok = 0 <= code < 8
        # Final figures: the average speed over the whole paste, and how long it took.
        secs = max(job.elapsed, 0.001)
        self.labels["Speed"].config(text=f"{fmt_bytes(st.copied_bytes / secs)}/s on average")
        self.labels["Time"].config(text=f"took {fmt_duration(job.elapsed)}")
        self.labels["Files"].config(text=f"{st.processed_files:,}")
        self.labels["Data"].config(text=fmt_bytes(st.processed_bytes))
        if ok:
            self._stop_bar()
            self.pbar["value"] = 1000
            self.l_pct.config(text="100%")
        self._finish(self._summary(st, code), ok=ok and not self.skipped, errors=len(st.errors))

    def _summary(self, st, code) -> str:
        parts = []
        if st is None and not self.instant and not self.skipped:
            parts.append("nothing to do")
        if st is not None:
            verb = "moved" if self.move else "copied"
            parts.append(f"{plural(st.copied_files, 'file')} {verb} ({fmt_bytes(st.copied_bytes)})")
            if st.skipped_files:
                parts.append(f"{st.skipped_files:,} already there and identical")
            if st.errors:
                parts.append(f"{len(st.errors):,} failed")
        if self.instant:
            parts.append(f"{len(self.instant):,} {'item' if len(self.instant) == 1 else 'items'} "
                         "moved instantly (same drive)")
        if self.skipped:
            parts.append(f"{len(self.skipped):,} skipped")
        head = "Done" if code is None or code < 8 else describe_exit_code(code)
        return f"{head}: " + ", ".join(parts) + "."

    def _stop_bar(self) -> None:
        """End the moving 'busy' animation. (Only then: stop() also empties a
        normal bar, which would hide a finished 100%.)"""
        if str(self.pbar.cget("mode")) != "determinate":
            self.pbar.stop()
            self.pbar.config(mode="determinate")

    def _finish(self, text: str, ok: bool, errors: int = 0) -> None:
        self.finished = True
        self._stop_bar()
        self.cancel_scan.set()
        self.l_current.config(text="")
        self.status.config(text=text, style="TLabel" if ok else "Danger.TLabel")
        self.b_pause.config(state="disabled")
        self.b_cancel.config(state="disabled")
        if errors and self.job:
            self.b_retry.pack(side="left", padx=(8, 0))
        if self.awake:
            winutil.keep_awake(False)
            self.awake = False
        if self.settings.get("notify", True):
            winutil.play_sound(ok)
            winutil.flash_taskbar(self.root)
            verb = "Move" if self.move else "Paste"
            self.tray.notify(f"{verb} finished" if ok else f"{verb} finished with problems",
                             f"Into “{os.path.basename(self.dest.rstrip(chr(92) + '/')) or self.dest}”. "
                             + text, warning=not ok)
            self._tray_off = self.after(30_000, self.tray.remove)
        else:
            self.tray.remove()

    @property
    def tray(self) -> TrayIcon:
        if self._tray_icon is None:
            self._tray_icon = TrayIcon(self.root)
        return self._tray_icon

    def _tray_progress(self, tip: str) -> None:
        """Progress in the tray icon's tooltip, at most once a second."""
        now = time.monotonic()
        if self.tray.visible and now - self._tray_at < 1.0:
            return
        self._tray_at = now
        self.tray.show(tip)

    def retry(self) -> None:
        """Run the jobs again: robocopy skips what is already there, so only
        what failed is copied. (After a move, only failed sources remain.)"""
        jobs = [j for j in self.jobs if os.path.isdir(j.source)]
        if not jobs:
            return
        self.err_list.delete(0, "end")
        self.shown_errors = 0
        self.status.config(style="TLabel")
        self._run(jobs, "Retrying…")

    def _open_dest(self) -> None:
        if os.path.isdir(self.dest):
            os.startfile(self.dest)

    def _on_close(self) -> None:
        if self.job and self.job.running:
            if not messagebox.askyesno(APP_NAME, "The paste is still running. Cancel it and close?"):
                return
            self.cancel_scan.set()
            self.job.cancel()
        if self.awake:
            winutil.keep_awake(False)
        if self._tray_icon:
            self._tray_icon.remove()
        self.root.destroy()


def run_paste(root: tk.Tk, dest: str, items: Optional[list[str]], move: bool,
              settings_path: str, apply_theme) -> bool:
    """Set up the paste window in root. Returns False (after telling the user)
    when there is nothing to paste."""
    settings = _load_settings(settings_path)
    apply_theme(root, settings.get("theme", "system"))
    if items is None:
        try:
            items, move = read_clipboard()
        except OSError as e:
            messagebox.showerror(APP_NAME, str(e))
            return False
    if not items:
        messagebox.showinfo(APP_NAME, "There is nothing to paste.\n\nCopy (Ctrl+C) or cut (Ctrl+X) "
                            f"files or folders in Explorer first, then choose Paste with {APP_NAME}.")
        return False
    if not os.path.isdir(dest):
        messagebox.showerror(APP_NAME, f"The destination folder does not exist:\n{dest}")
        return False
    root.resizable(True, True)
    root.minsize(560, 0)
    PasteWindow(root, dest, items, move, settings)
    return True
