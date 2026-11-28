"""RocketCopy-Setup.exe: installs RocketCopy for the current user.

    RocketCopy-Setup.exe                      the install window
    RocketCopy-Setup.exe --quiet [--dir D] [--desktop] [--no-menu]
                                              install without any window
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from . import APP_NAME, __version__, install, winutil


def payload_path(explicit: Optional[str] = None) -> str:
    """The RocketCopy.exe carried inside this setup program."""
    if explicit:
        return explicit
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "payload", install.EXE_NAME)
    # Running from source: use the freshly built program.
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dist",
                        install.EXE_NAME)


class SetupWindow(ttk.Frame):
    def __init__(self, root: tk.Tk, payload: str):
        super().__init__(root, padding=18)
        self.root = root
        self.payload = payload
        self.loc = install.default_locations()
        info = install.installed_info(self.loc)
        if info and info.get("InstallLocation"):
            self.loc.install_dir = info["InstallLocation"]
        self.v_dir = tk.StringVar(value=self.loc.install_dir)
        self.v_menu = tk.BooleanVar(value=True)
        self.v_desktop = tk.BooleanVar(value=bool(info and info.get("DesktopShortcut")))
        self.v_launch = tk.BooleanVar(value=True)
        self.grid(sticky="nsew")
        self.columnconfigure(1, weight=1)

        try:
            img = tk.PhotoImage(file=os.path.join(os.path.dirname(winutil.icon_path()), "app-256.png"))
            self.logo = img.subsample(4)
            ttk.Label(self, image=self.logo).grid(row=0, column=0, rowspan=2, sticky="nw", padx=(0, 14))
        except tk.TclError:
            pass
        ttk.Label(self, text=f"{APP_NAME} {__version__}", style="Big.TLabel").grid(row=0, column=1, sticky="w")
        if info:
            note = (f"Version {info.get('DisplayVersion', '?')} is installed; this will update it. "
                    "Your settings are kept.")
        else:
            note = ("Fast file and folder copies. Installs for your account only; "
                    "no administrator rights needed.")
        ttk.Label(self, text=note, wraplength=420, justify="left").grid(row=1, column=1, sticky="nw")

        body = ttk.Frame(self)
        body.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(16, 0))
        body.columnconfigure(0, weight=1)
        ttk.Label(body, text="Install folder").grid(row=0, column=0, sticky="w")
        ttk.Entry(body, textvariable=self.v_dir).grid(row=1, column=0, sticky="ew")
        ttk.Button(body, text="Browse…", command=self._browse).grid(row=1, column=1, padx=(8, 0))
        ttk.Checkbutton(body, variable=self.v_menu,
                        text=f"Add “Paste with {APP_NAME}” and other entries to "
                             "Explorer’s right-click menu").grid(row=2, column=0, columnspan=2,
                                                                     sticky="w", pady=(12, 0))
        ttk.Checkbutton(body, variable=self.v_desktop, text="Create a desktop shortcut").grid(
            row=3, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(body, variable=self.v_launch, text=f"Start {APP_NAME} when done").grid(
            row=4, column=0, columnspan=2, sticky="w")

        self.status = ttk.Label(self, text="", style="Hint.TLabel", wraplength=480, justify="left")
        self.status.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        btns = ttk.Frame(self)
        btns.grid(row=4, column=0, columnspan=2, sticky="e", pady=(12, 0))
        self.b_cancel = ttk.Button(btns, text="Cancel", command=root.destroy)
        self.b_cancel.pack(side="right")
        self.b_install = ttk.Button(btns, text="Update" if info else "Install",
                                    style="Accent.TButton", command=self._install)
        self.b_install.pack(side="right", padx=(0, 8))
        self.b_install.focus_set()
        root.bind("<Return>", lambda e: self._install())

    def _browse(self) -> None:
        path = filedialog.askdirectory(initialdir=os.path.dirname(self.v_dir.get()) or None)
        if path:
            self.v_dir.set(install.normalize_install_dir(path))

    def _install(self) -> None:
        if str(self.b_install.cget("state")) == "disabled":
            return
        self.loc.install_dir = install.normalize_install_dir(self.v_dir.get())
        self.v_dir.set(self.loc.install_dir)
        self.b_install.config(state="disabled")
        self.status.config(text="Installing…")
        self.update_idletasks()
        try:
            exe = install.install(self.payload, self.loc, desktop=self.v_desktop.get(),
                                  context_menu=self.v_menu.get())
        except Exception as e:
            self.b_install.config(state="normal")
            self.status.config(text="")
            messagebox.showerror(f"{APP_NAME} Setup", f"Could not install:\n\n{e}")
            return
        menu = (f"\n\nIn Explorer, copy (Ctrl+C) or cut (Ctrl+X) files, then right-click a folder "
                f"or an empty spot inside one and choose “Paste with {APP_NAME}”. "
                "On Windows 11 it is under “Show more options”."
                if self.v_menu.get() else "")
        messagebox.showinfo(f"{APP_NAME} Setup",
                            f"{APP_NAME} is installed and is in the Start menu.{menu}\n\n"
                            "To remove it: Settings → Apps → Installed apps → "
                            f"{APP_NAME} → Uninstall.")
        if self.v_launch.get():
            subprocess.Popen([exe], close_fds=True, cwd=os.path.dirname(exe))
        self.root.destroy()


def main(argv: Optional[list[str]] = None) -> None:
    ap = argparse.ArgumentParser(prog=f"{APP_NAME}-Setup")
    ap.add_argument("--quiet", action="store_true", help="install without any window")
    ap.add_argument("--dir", help="install folder")
    ap.add_argument("--desktop", action="store_true", help="also create a desktop shortcut")
    ap.add_argument("--no-menu", action="store_true", help="leave Explorer's menu alone")
    ap.add_argument("--payload", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    payload = payload_path(args.payload)

    if sys.platform != "win32":
        print(f"{APP_NAME} needs Windows.", file=sys.stderr)
        sys.exit(1)
    if args.quiet:
        loc = install.default_locations(install.normalize_install_dir(args.dir) if args.dir else None)
        try:
            print(install.install(payload, loc, desktop=args.desktop, context_menu=not args.no_menu))
        except Exception as e:
            print(f"Could not install: {e}", file=sys.stderr)
            sys.exit(1)
        return

    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    root.title(f"{APP_NAME} Setup")
    root.resizable(False, False)
    try:
        root.iconbitmap(default=winutil.icon_path())
    except tk.TclError:
        pass
    root.after(30, lambda: winutil.set_window_icon(root))
    from .gui import apply_theme
    apply_theme(root, "system")
    if not os.path.exists(payload):
        messagebox.showerror(f"{APP_NAME} Setup", f"The program to install is missing:\n{payload}")
        root.destroy()
        return
    SetupWindow(root, payload)
    root.mainloop()


if __name__ == "__main__":
    main()
