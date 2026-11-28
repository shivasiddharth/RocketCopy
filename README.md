![RocketCopy: fast file and folder copies for Windows](docs/banner.png)

# RocketCopy

A small Windows desktop app for copying large folders fast. It drives
**robocopy** (built into Windows) with many parallel threads, and shows live
progress, speed, time left and any errors.

It was built after copying a 185 GB folder of 10.4 million small files: Explorer
estimated about a day; multithreaded robocopy finished in about 1 h 37 min.

## Why it is faster than Explorer

When a folder holds many small files, copy time is dominated by per-file
overhead (create the file, write it, set timestamps and attributes, close it),
not by the data itself. Explorer copies **one file at a time**, so every one
of those waits adds up. RocketCopy runs robocopy with `/MT:<threads>`, which keeps
many files in flight at once so the disk is never idle waiting for the next one.
It also skips files that are already identical in the destination, so a re-run
only copies what changed.

For a few very large files the disk's raw speed is the limit, and the gap
between the two is small.

## Benchmark results

Time taken by Windows Explorer → time taken by RocketCopy, on the development
machine (Windows 11, 32 GB RAM). Each time is the median of 3 runs, and every
copy was checked afterwards.

| What was copied | Size | **D: → D:**<br>within one NVMe | **D: → C:**<br>NVMe to NVMe | **D: → G:**<br>NVMe to USB-C NVMe |
|:---|---:|:---:|:---:|:---:|
| 20,000 tiny files | 88 MB | 57.0 s → **4.59 s**<br>12× faster | 1 min 04 s → **8.15 s**<br>7.8× faster | 1 min 09 s → **11.5 s**<br>6.0× faster |
| Source-code tree, 8,000 files | 124 MB | 44.8 s → **2.13 s**<br>21× faster | 54.3 s → **3.39 s**<br>16× faster | 1 min 00 s → **6.90 s**<br>8.7× faster |
| Deep tree, 25 levels, 1,000 files | 2.4 MB | 4.05 s → **0.28 s**<br>14× faster | 4.68 s → **0.49 s**<br>9.6× faster | 5.01 s → **0.54 s**<br>9.3× faster |
| 250 photos | 1.5 GB | 1.66 s → **0.34 s**<br>4.9× faster | 1.83 s → **0.34 s**<br>5.4× faster | 3.97 s → **1.56 s**<br>2.5× faster |
| 2 large files | 2 GB | 1.21 s → 9.51 s<br>inconclusive ¹ | 1.01 s → **0.64 s**<br>1.6× faster | 3.49 s → **2.17 s**<br>1.6× faster |
| Re-copy, nothing changed ² | 124 MB | 37.6 s → **0.29 s**<br>129× faster | 45.7 s → **0.31 s**<br>149× faster | 51.3 s → **0.30 s**<br>170× faster |

| Drive | What it is |
|:---|:---|
| **D:** | Crucial P3 NVMe SSD: the source for every test |
| **C:** | WD SN560 NVMe SSD (the system drive) |
| **G:** | external NVMe SSD on USB-C (Realtek RTL9210 enclosure) |

¹ Within one drive, the SSD flushing its write cache slowed about one run in
four for every engine, so this row's medians are not a fair comparison. Every
engine's fastest run was 0.8–1.0 s.
² Copying the 8,000-file tree onto an identical copy: RocketCopy skips files
that are already the same; Explorer rewrites every one.

All four engines (including plain robocopy) and how the test works:
[RESULTS.md](RESULTS.md).

## Features

- **Fast**: many files copied at once (robocopy `/MT`). 20,000 small files
  took about a minute with Explorer and 5–12 s with RocketCopy; see
  [Benchmark results](#benchmark-results).
- **Automatic thread count**: detects whether each folder is on an NVMe SSD,
  SATA SSD, hard drive, USB drive or network share, and picks threads to suit
  (8 for USB and hard drives, 16 for internal SSDs, 32 for network shares).
- **Accurate progress**: percentage, files and bytes done, speed, time left and
  the expected finish time, even with many threads.
- **Preview before copying**: lists the files that would be copied and, in
  Mirror mode, every file and folder that would be deleted. Also checks free
  space on the destination and gives a rough time. Nothing is changed.
- **Pause and resume** a running copy.
- **Check the copy afterwards**: every source file is in the destination with
  the same size, optionally with the same contents (compared by hash).
- **Retry failed** files only, without re-running the whole copy.
- **Keeps the PC awake** while copying.
- **Tray icon and notification**: while a copy runs, the icon in the
  notification area shows its progress when you point at it ("Copying 2.1 GB
  of 4.6 GB (120 MB/s), 45%"). When it finishes, a Windows notification says
  how it went, with a sound and a flash of the taskbar button.
- **Paste with RocketCopy**: copy (Ctrl+C) or cut (Ctrl+X) files and folders
  in Explorer as usual, then right-click a folder and choose *Paste with
  RocketCopy*. Cut + paste moves them.
- **Explorer right-click menu**: also *Copy with RocketCopy…* on a folder.
- **Dark theme**, light theme, or follow Windows.
- **Installer** for your account only (no administrator rights), with
  Uninstall in Settings → Apps. Or the **single .exe**, which runs without
  installing. No Python is needed for either.

## Installing

Download `RocketCopy-Setup-<version>.exe` from the project's [**Releases** page](https://github.com/shivasiddharth/RocketCopy/releases)
on GitHub, or [build it from the source](#building-the-exe-and-the-installer).
Run it. It installs for your account only, so there is no administrator prompt:

- the program in `%LOCALAPPDATA%\Programs\RocketCopy`
- a Start menu shortcut (and, if you tick it, one on the desktop)
- the Explorer right-click entries (tick box, on by default)
- an entry in **Settings → Apps → Installed apps**

To remove it: Settings → Apps → Installed apps → RocketCopy → **Uninstall**.
That removes the program, its shortcuts and every right-click entry. Your
settings in `%APPDATA%\RocketCopy` are kept.

Running the setup again updates an existing installation. For scripted
installs: `RocketCopy-Setup-<version>.exe --quiet [--dir D:\Apps] [--desktop] [--no-menu]`.

## Paste with RocketCopy

1. In Explorer, select files and folders and copy them (**Ctrl+C**) or cut
   them (**Ctrl+X**), as usual.
2. Right-click the target folder, or an empty spot inside it, and choose
   **Paste with RocketCopy**. On Windows 11 it is under *Show more options*.

A small window shows progress, speed and time left, with Pause and Cancel.

- Each copied folder goes inside the target with its name; files go straight in.
- A file already in the target is replaced only if it differs; identical files
  are skipped, so pasting the same thing twice is quick.
- **Cut** moves: each file is deleted from its old place only after it has been
  copied. On the same drive, a move into a free name is an instant rename, as
  in Explorer.
- Items are skipped (and listed) if they are already in the target folder, or
  if a folder would be pasted into itself.
- A normal **Ctrl+V** still works exactly as before: RocketCopy reads the same
  clipboard Explorer uses and changes nothing on it.

## Running from source

You need the project's files on your PC first. The installer and the single
.exe don't need any of this.

### 1. Get Python

Windows 10/11 and Python 3.10 or newer. RocketCopy uses only Python's standard
library, so there are no packages to install.

Install Python from [python.org](https://www.python.org/downloads/windows/) and
tick **Add python.exe to PATH** in the installer. Check it in a new terminal:

```powershell
python --version
```

### 2. Get the source

Either way gives you a `RocketCopy` folder:

- **Download:** on the project's GitHub page, choose **Code → Download ZIP**,
  then right-click the ZIP and choose **Extract All**.
- **Clone with git** (keeps it easy to update with `git pull`):

  ```powershell
  git clone https://github.com/shivasiddharth/RocketCopy.git
  ```

Then open a terminal in that folder. All the commands below run from there:

```powershell
cd RocketCopy
```

### 3. Run it

```powershell
python -m rocketcopy
```

or double-click `RocketCopy.pyw`. Folders can be passed in:
`python -m rocketcopy --source D:\Photos --dest G:\Backup\Photos`.

To install it as a command instead (from the same folder):

```powershell
pip install .
```

That adds a `rocketcopy` command that opens the app (remove it with
`pip uninstall rocketcopy`). RocketCopy is Windows-only, since robocopy is part
of Windows: pip installs it anywhere, but on other systems the app says so and
closes.

### Building the .exe and the installer

From the project folder (see steps 1 and 2 above), with internet access for
the first build:

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

This installs PyInstaller into `build\venv` (your normal Python is left alone)
and writes to `dist\`:

- `RocketCopy.exe`: the app, a single file that runs without installing
- `RocketCopy-Setup-<version>.exe`: the installer, which carries `RocketCopy.exe`

**Icons and images.** The design is `art\icon-sheet.png`. `tools\make_icon.py`
(needs Pillow and NumPy) cuts the icons out of it and writes:

| File | Used for |
|---|---|
| `rocketcopy\assets\app.ico` | the .exe, window title bar, taskbar, tray, notifications, desktop and Start menu shortcuts. Sizes 16–96 px are the free-standing rocket; 128 and 256 px are the blue tile with the name. |
| `rocketcopy\assets\app-256.png` | the setup window |
| `docs\banner.png` | the header at the top of this README |
| `docs\social-preview.png` | GitHub's social preview (upload it under the repository's Settings → General → Social preview) |

Run it after changing the design, then rebuild the .exe.

## Using it

1. Pick a **Source** and **Destination** folder. The *contents* of Source are
   copied into Destination.
2. Pick a mode:
   - **Copy**: replace destination files that differ from the source.
   - **Update**: like Copy, but never replace a destination file that is newer.
   - **Mirror**: make Destination identical to Source. This **deletes**
     destination files that are not in Source, and offers a preview first.
3. Leave **Threads** on *Automatic*, or set it yourself.
4. Optionally exclude folders or files by name (`node_modules; .venv; *.tmp`).
5. Press **Preview…** to see what will happen, or **Start copy**.

The exact robocopy command is shown before you start (Tools → Copy robocopy
command puts it on the clipboard). Settings are remembered in
`%APPDATA%\RocketCopy\settings.json`.

With *Count files first* on, RocketCopy counts the source while it copies, then
switches the progress bar to a percentage and estimates time left. Time left is
the longer of "files left at the current file rate" and "bytes left at the
current byte rate", so it stays sensible for both tiny and huge files.

**Explorer menu without installing.** If you use the single .exe or run from
source, Tools → *Show in Explorer's right-click menu* adds the same entries
(Paste with RocketCopy and the others) for your account; untick to remove them.
Add them from the location you will keep RocketCopy in, since the entries
point at that path. The installer does this for you.

## Running the benchmark

`bench/run_bench.py` compares four engines on generated data:

| Engine | What it is |
|---|---|
| `explorer` | Windows' built-in Shell copy engine (`SHFileOperationW`, the engine behind Explorer's copy dialog), with its progress dialog hidden |
| `robocopy` | robocopy with its defaults (single thread) |
| `rocketcopy-8` | RocketCopy with 8 threads |
| `rocketcopy-32` | RocketCopy with 32 threads |

Scenarios: 20,000 tiny files; an 8,000-file source-code-like tree; 250 photos;
2 × 1 GB files; a 25-level deep tree; and a re-copy onto an identical
destination. Each copy is verified afterwards (same file count and total
bytes), each measurement is the median of several runs, and the engine order is
rotated every run.

```powershell
python -m bench.run_bench --src-root D:\RocketCopyBench\src --dst D:\RocketCopyBench\dst --dst G:\RocketCopyBench\dst --runs 3
```

Add `--scale 0.05` for a quick run. Results go to `results/<date>/summary.md`
(times per engine and route, and time saved against Explorer), plus `runs.csv`
with every individual run. Generated data is deleted afterwards unless you pass
`--keep-data`.

**Caveats.** Source data is freshly generated, so reads mostly come from the
Windows file cache for every engine; times measure how long the copy takes to
return, as a user would see it. Explorer is measured without its progress
window, so real Explorer copies are, if anything, slightly slower than shown.

See [RESULTS.md](RESULTS.md) for the results on the development machine
(also under Help → Benchmark results in the app).

## Tests

From the project folder:

```powershell
python -m unittest discover -s tests -t .
```

## Notes on robocopy output

With `/MT`, robocopy's console output interleaves and drops lines from
different threads. RocketCopy therefore reads robocopy's Unicode log
(`/UNILOG`) as it is written, and counts the status-and-size entries in it
rather than whole lines, since even the log can split one entry across lines.
The final totals come from robocopy's own summary.
