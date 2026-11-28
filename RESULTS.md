# Benchmark results

Measured on 27 November 2026 on the development machine (Windows 11, Intel CPU,
32 GB RAM) with `bench/run_bench.py --runs 3` at full scale: 216 timed
copies, all verified (same file count and total bytes as the source). Times are
the median of 3 runs. Raw data: [`results/20261127-201111/`](results/20261127-201111/).

## The drives

Every test copied **from D:** to one of three places:

| Route | From | To | What it tests |
|---|---|---|---|
| **D: → D:** | Crucial P3 NVMe SSD | the same SSD | copying within one NVMe drive |
| **D: → C:** | Crucial P3 NVMe SSD | WD SN560 NVMe SSD (system drive) | one internal NVMe to another |
| **D: → G:** | Crucial P3 NVMe SSD | external NVMe SSD on USB-C (Realtek RTL9210 enclosure) | internal NVMe to an external USB-C drive |

## Time taken: Explorer → RocketCopy

How long the copy took with Windows Explorer's copy engine, and with RocketCopy
(its faster setting, 8 or 32 threads).

| What was copied | D: → D: (same NVMe) | D: → C: (NVMe to NVMe) | D: → G: (to USB-C NVMe) |
|---|---|---|---|
| 20,000 tiny files (88 MB) | 57.0 s → **4.59 s** | 1 min 04 s → **8.15 s** | 1 min 09 s → **11.5 s** |
| 8,000-file source-code tree (124 MB) | 44.8 s → **2.13 s** | 54.3 s → **3.39 s** | 1 min 00 s → **6.90 s** |
| 1,000 files in a 25-level deep tree (2 MB) | 4.05 s → **0.28 s** | 4.68 s → **0.49 s** | 5.01 s → **0.54 s** |
| 250 photos (1.5 GB) | 1.66 s → **0.34 s** | 1.83 s → **0.34 s** | 3.97 s → **1.56 s** |
| 2 large files (2 GB) | 1.21 s → 9.51 s * | 1.01 s → **0.64 s** | 3.49 s → **2.17 s** |
| Re-copy onto an identical copy (8,000 files) | 37.6 s → **0.29 s** | 45.7 s → **0.31 s** | 51.3 s → **0.30 s** |

\* Not a real slowdown: see [Large files within one drive](#large-files-within-one-drive).

**On a real job:** the 185 GB folder of 10.4 million small files that started
this project was estimated by Explorer at about a day. Multithreaded robocopy,
the engine RocketCopy drives, copied it in **1 h 37 min**.

## All times, per route

**Explorer** = Windows' built-in Shell copy engine (what Explorer's copy
dialog uses). **robocopy** = robocopy's defaults (1 thread).
**RocketCopy 8 / 32** = RocketCopy with 8 or 32 threads. The fastest
RocketCopy time is in bold.

### D: → D: (within the same NVMe)

| What was copied | Explorer | robocopy | RocketCopy 8 | RocketCopy 32 | RocketCopy vs Explorer |
|---|---|---|---|---|---|
| 20,000 tiny files | 57.0 s | 11.6 s | **4.59 s** | 4.60 s | 52.5 s saved (12.4× faster) |
| 8,000-file source tree | 44.8 s | 4.68 s | **2.13 s** | 2.17 s | 42.7 s saved (21.0× faster) |
| Deep tree | 4.05 s | 0.49 s | **0.28 s** | 0.33 s | 3.77 s saved (14.3× faster) |
| 250 photos | 1.66 s | 0.89 s | **0.34 s** | 0.47 s | 1.32 s saved (4.9× faster) |
| 2 large files * | 1.21 s | 1.03 s | 9.51 s | 10.6 s | inconclusive * |
| Re-copy, nothing changed | 37.6 s | 0.42 s | 0.33 s | **0.29 s** | 37.3 s saved (129× faster) |

### D: → C: (NVMe to another NVMe)

| What was copied | Explorer | robocopy | RocketCopy 8 | RocketCopy 32 | RocketCopy vs Explorer |
|---|---|---|---|---|---|
| 20,000 tiny files | 1 min 04 s | 17.7 s | 9.22 s | **8.15 s** | 55.8 s saved (7.8× faster) |
| 8,000-file source tree | 54.3 s | 8.81 s | 3.65 s | **3.39 s** | 50.9 s saved (16.0× faster) |
| Deep tree | 4.68 s | 0.70 s | **0.49 s** | 0.50 s | 4.19 s saved (9.6× faster) |
| 250 photos | 1.83 s | 0.99 s | **0.34 s** | 0.47 s | 1.49 s saved (5.4× faster) |
| 2 large files | 1.01 s | 0.89 s | **0.64 s** | 0.64 s | 0.37 s saved (1.6× faster) |
| Re-copy, nothing changed | 45.7 s | 0.52 s | 0.33 s | **0.31 s** | 45.4 s saved (149× faster) |

### D: → G: (internal NVMe to external USB-C NVMe)

| What was copied | Explorer | robocopy | RocketCopy 8 | RocketCopy 32 | RocketCopy vs Explorer |
|---|---|---|---|---|---|
| 20,000 tiny files | 1 min 09 s | 27.0 s | **11.5 s** | 11.6 s | 57.3 s saved (6.0× faster) |
| 8,000-file source tree | 1 min 00 s | 15.5 s | 7.26 s | **6.90 s** | 53.2 s saved (8.7× faster) |
| Deep tree | 5.01 s | 1.20 s | 0.54 s | **0.54 s** | 4.47 s saved (9.3× faster) |
| 250 photos | 3.97 s | 2.94 s | 1.61 s | **1.56 s** | 2.41 s saved (2.5× faster) |
| 2 large files | 3.49 s | 3.48 s | **2.17 s** | 2.21 s | 1.32 s saved (1.6× faster) |
| Re-copy, nothing changed | 51.3 s | 0.47 s | 0.31 s | **0.30 s** | 51.0 s saved (170× faster) |

## What the numbers say

- **Many small files is where the time goes, and where RocketCopy saves it.**
  Explorer's engine spends about 3 ms per file; RocketCopy spends 0.2–0.6 ms.
  20,000 small files: about a minute with Explorer, 5–12 seconds with
  RocketCopy. At 10 million files, that is the difference between about a day
  and about 1.5 hours.
- **Re-copying is almost free.** RocketCopy skips files that are already
  identical; Explorer rewrites every one. Re-running a copy to pick up changes
  took 0.3 s instead of 38–51 s.
- **The USB-C drive is the slowest destination,** as expected, but the gain
  there is still 6–9× for small files: 1 min 09 s → 11.5 s.
- **8 threads is usually enough.** 32 threads was only slightly faster from
  NVMe to NVMe and no faster to the USB-C drive. RocketCopy's *Automatic*
  setting uses 8 for USB and hard drives and 16 for internal SSDs.
- **Large files gain little**, because the drive's own speed is the limit:
  2 GB took 0.64 s instead of 1.01 s to the other NVMe, and 2.17 s instead of
  3.49 s to the USB-C drive.

### Large files within one drive

The D: → D: large-file times are inconclusive. Roughly one run in four took
about 10 s instead of about 1 s, while the SSD flushed its write cache, and
this hit every engine: Explorer (run 1), RocketCopy 32 (runs 1 and 2),
RocketCopy 8 (runs 2 and 3) and robocopy (run 3). With 3 runs, the median
depends on which engine happened to land on a flush. Every engine's fastest run
was 0.8–1.0 s.

## Caveats

- The source data was freshly written, so reads mostly come from the Windows
  file cache for every engine.
- Times run until the copy call returns. Windows may still be writing cached
  data to disk afterwards, which is why 2 GB can appear to copy in 0.64 s.
- Explorer was measured without its progress window, so real Explorer copies
  are likely a little slower than shown.
