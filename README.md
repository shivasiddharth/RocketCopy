# ParaCopy

A small Windows desktop app for copying large folders fast. It drives
**robocopy** (built into Windows) with many parallel threads, and shows live
progress, speed, time left and any errors.

It was built after copying a 185 GB folder of 10.4 million small files: Explorer
estimated about a day; multithreaded robocopy finished in about 1 h 37 min.

## Why it is faster than Explorer

When a folder holds many small files, copy time is dominated by per-file
overhead (create the file, write it, set timestamps and attributes, close it),
not by the data itself. Explorer copies **one file at a time**, so every one
of those waits adds up. ParaCopy runs robocopy with `/MT:<threads>`, which keeps
many files in flight at once so the disk is never idle waiting for the next one.
It also skips files that are already identical in the destination, so a re-run
only copies what changed.

For a few very large files the disk's raw speed is the limit, and the gap
between the two is small.

## Features

- **Fast**: many files copied at once (robocopy `/MT`). 6–21× faster than
  Explorer for folders of small files; see [RESULTS.md](RESULTS.md).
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
- **Keeps the PC awake** while copying, and plays a sound and flashes the
  taskbar button when finished.
- **Explorer right-click menu** (optional): right-click a folder to copy from
  it, or inside a folder to copy into it.
- **Dark theme**, light theme, or follow Windows.
- **Single .exe**, no installer and no Python needed on the PC that runs it.

## Running it

Requirements: Windows 10/11 and Python 3.10+ (standard library only, no packages).

```powershell
python -m paracopy
```

or double-click `ParaCopy.pyw`. Folders can be passed in:
`python -m paracopy --source D:\Photos --dest G:\Backup\Photos`.

To install it as a command instead (from this folder):

```powershell
pip install .
```

That adds a `paracopy` command that opens the app. The install name is
`paracopy-win`, because the name `paracopy` on PyPI belongs to an unrelated
project (copying one folder to many USB or SD cards), so remove it with
`pip uninstall paracopy-win`.

### Building the .exe

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

This installs PyInstaller into `build\venv` (your normal Python is left alone)
and writes `dist\ParaCopy.exe`, a single file you can copy to any Windows PC.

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
`%APPDATA%\ParaCopy\settings.json`.

With *Count files first* on, ParaCopy counts the source while it copies, then
switches the progress bar to a percentage and estimates time left. Time left is
the longer of "files left at the current file rate" and "bytes left at the
current byte rate", so it stays sensible for both tiny and huge files.

**Explorer menu.** Tools → *Show in Explorer's right-click menu* adds two
entries for your user account only (no administrator rights; untick to remove).
On Windows 11 they are under *Show more options*. Add them from the location
you will keep ParaCopy in, since the entries point at that path.

## Benchmark

`bench/run_bench.py` compares four engines on generated data:

| Engine | What it is |
|---|---|
| `explorer` | Windows' built-in Shell copy engine (`SHFileOperationW`, the engine behind Explorer's copy dialog), with its progress dialog hidden |
| `robocopy` | robocopy with its defaults (single thread) |
| `paracopy-8` | ParaCopy with 8 threads |
| `paracopy-32` | ParaCopy with 32 threads |

Scenarios: 20,000 tiny files; an 8,000-file source-code-like tree; 250 photos;
2 × 1 GB files; a 25-level deep tree; and a re-copy onto an identical
destination. Each copy is verified afterwards (same file count and total
bytes), each measurement is the median of several runs, and the engine order is
rotated every run.

```powershell
python -m bench.run_bench --src-root D:\ParaCopyBench\src --dst D:\ParaCopyBench\dst --dst G:\ParaCopyBench\dst --runs 3
```

Add `--scale 0.05` for a quick run. Results go to `results/<date>/summary.md`
(plus `runs.csv` with every individual run). Generated data is deleted afterwards
unless you pass `--keep-data`.

**Caveats.** Source data is freshly generated, so reads mostly come from the
Windows file cache for every engine; times measure how long the copy takes to
return, as a user would see it. Explorer is measured without its progress
window, so real Explorer copies are, if anything, slightly slower than shown.

See [RESULTS.md](RESULTS.md) for the results on the development machine
(also under Help → Benchmark results in the app).

## Tests

```powershell
python -m unittest discover -s tests -t .
```

## Notes on robocopy output

With `/MT`, robocopy's console output interleaves and drops lines from
different threads. ParaCopy therefore reads robocopy's Unicode log
(`/UNILOG`) as it is written, and counts the status-and-size entries in it
rather than whole lines, since even the log can split one entry across lines.
The final totals come from robocopy's own summary.
