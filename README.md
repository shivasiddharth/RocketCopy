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

## Running it

Requirements: Windows 10/11 and Python 3.10+ (standard library only, no packages).

```powershell
python -m paracopy
```

or double-click `ParaCopy.pyw`.

## Using it

1. Pick a **Source** and **Destination** folder. The *contents* of Source are
   copied into Destination.
2. Pick a mode:
   - **Copy**: replace destination files that differ from the source.
   - **Update**: like Copy, but never replace a destination file that is newer.
   - **Mirror**: make Destination identical to Source. This **deletes**
     destination files that are not in Source, and asks before starting.
3. Set **Threads**: 16–64 for SSDs, about 8 for hard drives and USB sticks.
4. Optionally exclude folders or files by name (`node_modules; .venv; *.tmp`).
5. Press **Start copy**.

The exact robocopy command is shown before you start, so you can also run it
yourself. Settings are remembered in `%APPDATA%\ParaCopy\settings.json`.

With *Count files first* on, ParaCopy scans the source in parallel with the
copy, then switches the progress bar to a percentage and estimates time left.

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

See [RESULTS.md](RESULTS.md) for the results on the development machine.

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
